"""Assinatura eletrônica da folha de ponto pelo colaborador: pedido em lote, situação, assinatura e discordância."""
import io
import re
import zipfile

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..db import get_db
from ..deps import can_view_user, client_ip, get_current_user, require
from ..models import Company, MirrorSignature, User, utcnow
from ..security import verify_password
from ..services import audit
from ..services import signatures as svc

router = APIRouter(prefix="/signatures", tags=["assinatura da folha"])
MONTH = r"\d{4}-(0[1-9]|1[0-2])"


class RequestIn(BaseModel):
    month: str = Field(pattern=MONTH)
    user_ids: list[int] | None = Field(None, max_length=2000)  # vazio: todos do escopo


class CancelIn(BaseModel):
    note: str = Field(min_length=3, max_length=300)


class SignIn(BaseModel):
    password: str | None = Field(None, max_length=200)


class DisagreeIn(BaseModel):
    reason: str = Field(min_length=5, max_length=1000)


def _month(month: str) -> str:
    if not re.fullmatch(MONTH, month):
        raise HTTPException(422, "Mês deve estar no formato YYYY-MM")
    return month


def _run(fn):
    try:
        return fn()
    except svc.SignatureError as e:
        raise HTTPException(e.status, e.message) from None


def _get(db: Session, sig_id: int, actor: User) -> MirrorSignature:
    sig = db.get(MirrorSignature, sig_id)
    if not sig or sig.company_id != actor.company_id:
        raise HTTPException(404, "Assinatura não encontrada")
    return sig


def _own(db: Session, sig_id: int, actor: User) -> MirrorSignature:
    sig = _get(db, sig_id, actor)
    if sig.user_id != actor.id:
        raise HTTPException(404, "Assinatura não encontrada")
    return sig


@router.get("")
def status(month: str = Query(...), actor: User = Depends(require("team.view")), db: Session = Depends(get_db)):
    """Situação do mês: cada pessoa do escopo com o pedido em vigor (ou sem pedido)."""
    _month(month)
    company = db.get(Company, actor.company_id)
    people = svc.people(db, actor, month)
    cur = svc.current(db, [u.id for u in people], month)
    rows = []
    for u in people:
        s = cur.get(u.id)
        rows.append({"user_id": u.id, "name": u.name, "job_title": u.job_title, "active": u.active,
                     "signature": svc.as_dict(s, company.timezone) if s else None})
    counts = {k: sum(1 for r in rows if (r["signature"] or {}).get("status") == k) for k in svc.CURRENT}
    counts["none"] = sum(1 for r in rows if not r["signature"])
    return {"month": month, "closed": svc.is_closed(db, company.id, month), "can_request": perm.can(actor, "closing.manage"),
            "counts": counts, "rows": rows}


@router.post("/request")
def request_signatures(body: RequestIn, request: Request, actor: User = Depends(require("closing.manage")),
                       db: Session = Depends(get_db)):
    company = db.get(Company, actor.company_id)
    out = _run(lambda: svc.request(db, company, actor, body.month, body.user_ids))
    audit.log(db, actor, "request", "mirror_signature", body.month,
              after={"month": body.month, "created": out["created"], "skipped": out["skipped"], "ids": out["ids"]}, ip=client_ip(request))
    db.commit()
    return out


@router.post("/{sig_id}/cancel")
def cancel(sig_id: int, body: CancelIn, request: Request, actor: User = Depends(require("closing.manage")),
           db: Session = Depends(get_db)):
    sig = _get(db, sig_id, actor)
    if sig.status == "cancelled":
        raise HTTPException(409, "Pedido já cancelado")
    before = sig.status
    sig.status, sig.cancelled_by, sig.cancelled_at, sig.cancel_note = "cancelled", actor.id, utcnow(), body.note.strip()
    audit.log(db, actor, "cancel", "mirror_signature", sig.id, before={"status": before},
              after={"status": "cancelled", "note": sig.cancel_note}, ip=client_ip(request))
    db.commit()
    return {"id": sig.id, "status": sig.status}


@router.get("/mine")
def mine(actor: User = Depends(get_current_user), db: Session = Depends(get_db)):
    company = db.get(Company, actor.company_id)
    rows = db.execute(select(MirrorSignature).where(MirrorSignature.user_id == actor.id, MirrorSignature.status != "cancelled")
                      .order_by(MirrorSignature.month.desc(), MirrorSignature.id.desc())).scalars()
    items = [svc.as_dict(s, company.timezone) for s in rows]
    return {"pending": sum(1 for i in items if i["status"] == "pending"), "items": items}


@router.get("/signed.zip")
def signed_zip(request: Request, month: str = Query(...), actor: User = Depends(require("team.view")), db: Session = Depends(get_db)):
    """As folhas assinadas do mês (do escopo), num ZIP."""
    _month(month)
    people = {u.id: u for u in svc.people(db, actor, month)}
    sigs = [s for s in svc.current(db, list(people), month).values() if s.status == "signed"]
    if not sigs:
        raise HTTPException(404, "Nenhuma folha assinada neste mês")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for s in sigs:
            u = people[s.user_id]
            z.writestr(f"folha-assinada-{u.cpf}-{month}.pdf", s.signed_document)
    audit.log(db, actor, "export", "mirror_signature", "lote", after={"month": month, "count": len(sigs)}, ip=client_ip(request))
    db.commit()
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="folhas-assinadas-{month}.zip"'})


@router.get("/{sig_id}/pdf")
def document(sig_id: int, request: Request, actor: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """A folha pedida (ou a assinada, com o comprovante). A própria pessoa ou quem a acompanha na gestão."""
    sig = _get(db, sig_id, actor)
    owner = db.get(User, sig.user_id)
    if sig.user_id != actor.id and not (perm.can(actor, "team.view") and can_view_user(db, actor, owner)):
        raise HTTPException(404, "Assinatura não encontrada")
    signed = sig.status == "signed" and sig.signed_document
    audit.log(db, actor, "export", "mirror_signature", sig.id, after={"month": sig.month, "signed": bool(signed)}, ip=client_ip(request))
    db.commit()
    name = f"folha{'-assinada' if signed else ''}-{owner.cpf}-{sig.month}.pdf"
    return Response(sig.signed_document if signed else sig.document, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/{sig_id}/sign")
def sign(sig_id: int, body: SignIn, request: Request, actor: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """A pessoa assina a própria folha. Quem entrou com senha confirma a senha; quem entrou com o Google já se autenticou nele."""
    sig = _own(db, sig_id, actor)
    company = db.get(Company, actor.company_id)
    method = "google" if getattr(request.state, "amr", "pwd") == "google" else "senha"
    if method == "senha" and not (body.password and verify_password(body.password, actor.password_hash)):
        audit.log(db, actor, "sign_failed", "mirror_signature", sig.id, after={"reason": "senha incorreta"}, ip=client_ip(request))
        db.commit()
        raise HTTPException(403, "Senha incorreta")
    _run(lambda: svc.answer(sig, actor, company, agree=True, method=method, ip=client_ip(request),
                            user_agent=request.headers.get("user-agent")))
    audit.log(db, actor, "sign", "mirror_signature", sig.id,
              after={"month": sig.month, "method": method, "sha256": sig.document_sha256}, ip=client_ip(request))
    db.commit()
    return svc.as_dict(sig, company.timezone)


@router.post("/{sig_id}/disagree")
def disagree(sig_id: int, body: DisagreeIn, request: Request, actor: User = Depends(get_current_user), db: Session = Depends(get_db)):
    sig = _own(db, sig_id, actor)
    company = db.get(Company, actor.company_id)
    _run(lambda: svc.answer(sig, actor, company, agree=False, method="google" if getattr(request.state, "amr", "pwd") == "google" else "senha",
                            ip=client_ip(request), user_agent=request.headers.get("user-agent"), reason=body.reason.strip()))
    audit.log(db, actor, "disagree", "mirror_signature", sig.id, after={"month": sig.month, "reason": sig.reason}, ip=client_ip(request))
    db.commit()
    return svc.as_dict(sig, company.timezone)
