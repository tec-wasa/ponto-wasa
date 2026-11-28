"""Assinatura eletrônica da folha de ponto pelo colaborador, no aplicativo.

Fluxo:
1. A gestão (fechamento) pede a assinatura de um mês FECHADO, para todos ou para algumas pessoas. A folha de ponto de
   cada uma é gerada naquele momento e guardada, com o SHA-256: é exatamente esse documento que a pessoa vê e assina.
2. A pessoa abre o documento e assina, confirmando a senha (ou na sessão do Google, que já autenticou), ou discorda,
   escrevendo o motivo. A gestão corrige o ponto e pede de novo.
3. Ao assinar, o PDF recebe uma última página de comprovante (nome, CPF, data e hora, IP, aparelho, forma de
   autenticação e o hash do documento) e, se houver certificado ICP-Brasil configurado, o selo da empresa (PAdES).

É uma assinatura eletrônica simples (Lei 14.063/2020, art. 4º, I): vale entre empregador e empregado, com a evidência
guardada. Reabrir o mês cancela os pedidos ainda sem resposta (a folha pode mudar); os assinados ficam como estão.
"""
import hashlib
import io
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fpdf import FPDF
from pypdf import PdfReader, PdfWriter
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..models import Closing, Company, MirrorSignature, Punch, User, utcnow
from . import folha, pdfsign, signing
from .layout import latin1_safe
from .pdf import _fmt_cpf

STATUS_LABEL = {"pending": "Aguardando", "signed": "Assinada", "disagreed": "Em desacordo", "cancelled": "Cancelada"}
CURRENT = ("pending", "signed", "disagreed")  # pedido em vigor (só um por pessoa e mês)
METHOD_LABEL = {"senha": "senha pessoal confirmada no momento da assinatura", "google": "sessão autenticada pelo Google"}


class SignatureError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.message, self.status = message, status


def month_range(month: str) -> tuple[date, date]:
    y, m = int(month[:4]), int(month[5:])
    return date(y, m, 1), date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)


def is_closed(db: Session, company_id: int, month: str) -> bool:
    return db.execute(select(Closing.id).where(Closing.company_id == company_id, Closing.month == month,
                                               Closing.status == "closed")).first() is not None


def people(db: Session, actor: User, month: str) -> list[User]:
    """Quem tem folha no mês, no escopo de quem pede: ativos e quem saiu mas marcou ponto no mês; admitidos até o fim dele."""
    first, last = month_range(month)
    lo, hi = datetime(first.year, first.month, 1), datetime(last.year, last.month, last.day) + timedelta(days=1)
    punched = set(db.execute(select(Punch.user_id).where(Punch.company_id == actor.company_id, Punch.occurred_at >= lo,
                                                         Punch.occurred_at < hi)).scalars())
    q = select(User).where(perm.scope_condition(actor, include_self=True), User.tracks_time.is_(True), User.role != "auditor")
    return [u for u in db.execute(q.order_by(User.name)).scalars()
            if (u.active or u.id in punched) and (u.admitted_at or first) <= last]


def current(db: Session, user_ids: list[int], month: str) -> dict[int, MirrorSignature]:
    if not user_ids:
        return {}
    rows = db.execute(select(MirrorSignature).where(MirrorSignature.user_id.in_(user_ids), MirrorSignature.month == month,
                                                    MirrorSignature.status.in_(CURRENT))).scalars()
    return {s.user_id: s for s in rows}


def request(db: Session, company: Company, actor: User, month: str, user_ids: list[int] | None) -> dict:
    """Cria os pedidos que faltam. Quem já tem pedido aguardando ou assinado fica como está; em desacordo ganha um novo."""
    if not is_closed(db, company.id, month):
        raise SignatureError("Feche o mês antes de pedir as assinaturas: a folha não pode mudar depois de enviada", 409)
    candidates = people(db, actor, month)
    if user_ids is not None:
        wanted = set(user_ids)
        candidates = [u for u in candidates if u.id in wanted]
        if len(candidates) != len(wanted):
            raise SignatureError("Pessoa fora do seu escopo ou sem folha neste mês", 404)
    existing = current(db, [u.id for u in candidates], month)
    y, m = int(month[:4]), int(month[5:])
    created, skipped = [], 0
    for u in candidates:
        old = existing.get(u.id)
        if old and old.status in ("pending", "signed"):
            skipped += 1
            continue
        if old:  # em desacordo: o novo pedido substitui
            old.status, old.cancelled_by, old.cancelled_at, old.cancel_note = "cancelled", actor.id, utcnow(), "Novo pedido após a discordância"
        doc = folha.folha_pdf(folha.build_folha(db, company, u, y, m))
        sig = MirrorSignature(company_id=company.id, user_id=u.id, month=month, status="pending", document=doc,
                              document_sha256=hashlib.sha256(doc).hexdigest(), requested_by=actor.id, requested_at=utcnow())
        db.add(sig)
        created.append(sig)
    db.flush()
    return {"created": len(created), "skipped": skipped, "ids": [s.id for s in created]}


def cancel_open_on_reopen(db: Session, company_id: int, month: str, actor: User) -> int:
    rows = list(db.execute(select(MirrorSignature).where(MirrorSignature.company_id == company_id, MirrorSignature.month == month,
                                                         MirrorSignature.status.in_(("pending", "disagreed")))).scalars())
    for s in rows:
        s.status, s.cancelled_by, s.cancelled_at, s.cancel_note = "cancelled", actor.id, utcnow(), "Mês reaberto"
    return len(rows)


# --- Comprovante -------------------------------------------------------------------------------------------------------
def _local(dt: datetime, tz: str) -> datetime:
    return dt.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo(tz))


def receipt_pdf(sig: MirrorSignature, user: User, company: Company) -> bytes:
    pdf = FPDF(orientation="P", format="A4")
    pdf.set_title(latin1_safe("Comprovante de assinatura eletrônica"))
    pdf.set_author("Ponto")
    pdf.set_margins(18, 18, 18)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 9, latin1_safe("Comprovante de assinatura eletrônica"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    first, last = month_range(sig.month)
    pdf.multi_cell(0, 5.5, latin1_safe(
        f"Folha de ponto de {first:%d/%m/%Y} a {last:%d/%m/%Y}, nas páginas anteriores deste arquivo. "
        "Assinatura eletrônica simples (Lei 14.063/2020, art. 4º, I), feita pelo próprio colaborador no aplicativo de ponto."),
        new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    at = _local(sig.answered_at, company.timezone)
    rows = [
        ("Empregador", f"{company.name} - {company.cnpj}"),
        ("Colaborador", user.name),
        ("CPF", _fmt_cpf(user.cpf)),
        ("Assinado em", f"{at:%d/%m/%Y %H:%M:%S} ({company.timezone})"),
        ("Autenticação", METHOD_LABEL.get(sig.method or "", sig.method or "")),
        ("Endereço IP", sig.ip or "-"),
        ("Aparelho", (sig.user_agent or "-")[:160]),
        ("Pedido em", f"{_local(sig.requested_at, company.timezone):%d/%m/%Y %H:%M}"),
        ("SHA-256 da folha", sig.document_sha256),
        ("Identificador", f"assinatura {sig.id}"),
    ]
    for label, value in rows:
        pdf.set_font("Helvetica", "B", 9.5)
        pdf.cell(42, 6, latin1_safe(label))
        pdf.set_font("Courier" if label.startswith("SHA") else "Helvetica", "", 8.5 if label.startswith("SHA") else 9.5)
        pdf.multi_cell(0, 6, latin1_safe(value), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(5)
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(0, 5.5, latin1_safe(
        f"Eu, {user.name}, reconheço a exatidão e confirmo a frequência constante desta folha de ponto."), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.set_font("Helvetica", "", 8)
    pdf.multi_cell(0, 4.5, latin1_safe(
        "Para conferir: o SHA-256 das páginas da folha, como foram enviadas para assinatura, está guardado no sistema junto "
        "com este registro. Qualquer alteração na folha muda o hash."), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def signed_pdf(sig: MirrorSignature, user: User, company: Company) -> bytes:
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(sig.document)))
    writer.append(PdfReader(io.BytesIO(receipt_pdf(sig, user, company))))
    writer.add_metadata({"/Title": "Folha de ponto assinada", "/Subject": f"SHA-256 da folha: {sig.document_sha256}"})
    out = io.BytesIO()
    writer.write(out)
    data = out.getvalue()
    if signing.is_configured():
        data = pdfsign.sign_pdf(data, field_name="SeloEmpresa")
    return data


def answer(sig: MirrorSignature, user: User, company: Company, *, agree: bool, method: str, ip: str | None,
           user_agent: str | None, reason: str | None = None) -> None:
    if sig.status != "pending":
        raise SignatureError("Este pedido já foi respondido ou cancelado", 409)
    sig.answered_at, sig.method, sig.ip, sig.user_agent = utcnow(), method, ip, (user_agent or "")[:300] or None
    if agree:
        sig.status = "signed"
        sig.signed_document = signed_pdf(sig, user, company)
    else:
        sig.status, sig.reason = "disagreed", reason


def as_dict(sig: MirrorSignature, tz: str, names: dict[int, str] | None = None) -> dict:
    def iso(dt):
        return _local(dt, tz).isoformat() if dt else None
    return {
        "id": sig.id, "user_id": sig.user_id, "name": (names or {}).get(sig.user_id), "month": sig.month, "status": sig.status,
        "status_label": STATUS_LABEL[sig.status], "requested_at": iso(sig.requested_at), "answered_at": iso(sig.answered_at),
        "method": sig.method, "reason": sig.reason, "sha256": sig.document_sha256, "cancel_note": sig.cancel_note,
    }
