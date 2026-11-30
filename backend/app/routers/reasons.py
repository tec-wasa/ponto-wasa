"""Cadastro de motivos de ausência (Empresa > Motivos de ausência)."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import client_ip, get_current_user, require
from ..models import Absence, AbsenceReason, Company, User
from ..services import absences as absences_svc
from ..services import audit, reasons
from ..services.punching import month_is_closed

router = APIRouter(prefix="/absence-reasons", tags=["ausências"])


class ReasonIn(BaseModel):
    label: str = Field(min_length=2, max_length=60)
    paid: bool = True
    absenteeism: bool = False
    employee: bool = False
    partial: bool = False
    sensitive: bool = False


class ReasonPatch(BaseModel):
    label: str | None = Field(None, min_length=2, max_length=60)
    paid: bool | None = None
    absenteeism: bool | None = None
    employee: bool | None = None
    partial: bool | None = None
    sensitive: bool | None = None
    active: bool | None = None


@router.get("")
def list_reasons(actor: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Todos os motivos da empresa (as telas filtram: o colaborador vê só os ativos que pode pedir)."""
    return [r.as_dict() for r in reasons.catalog(db, actor.company_id).values()]


def _check_label(db: Session, company_id: int, label: str, code: str | None = None) -> str:
    label = " ".join(label.split())
    clash = next((r for r in reasons.catalog(db, company_id).values() if r.label.lower() == label.lower() and r.code != code), None)
    if clash:
        raise HTTPException(409, f"Já existe o motivo “{clash.label}”")
    return label


@router.post("", status_code=201)
def create_reason(body: ReasonIn, request: Request, actor: User = Depends(require("absences.register")), db: Session = Depends(get_db)):
    label = _check_label(db, actor.company_id, body.label)
    row = AbsenceReason(company_id=actor.company_id, code="novo", label=label, active=True,
                        **body.model_dump(exclude={"label"}))
    db.add(row)
    db.flush()
    row.code = f"motivo_{row.id}"  # o código não muda nunca: as ausências apontam para ele
    audit.log(db, actor, "create", "absence_reason", row.code, after={"label": label, **body.model_dump(exclude={"label"})},
              ip=client_ip(request))
    db.commit()
    return reasons.catalog(db, actor.company_id)[row.code].as_dict()


def _used_in_closed_month(db: Session, company: Company, code: str) -> str | None:
    for a in db.execute(select(Absence).where(Absence.company_id == company.id, Absence.kind == code,
                                              Absence.status == "approved")).scalars():
        for month in absences_svc.months_of(a.start_date, a.end_date):
            if month_is_closed(db, company.id, month):
                return month
    return None


@router.patch("/{code}")
def update_reason(code: str, body: ReasonPatch, request: Request, actor: User = Depends(require("absences.register")),
                  db: Session = Depends(get_db)):
    """Renomeia, muda as flags (menos as travadas pela lei nos motivos do sistema) ou desativa/reativa."""
    company = db.get(Company, actor.company_id)
    before = reasons.catalog(db, company.id).get(code)
    if before is None:
        raise HTTPException(404, "Motivo não encontrado")
    locked = reasons.LOCKED.get(code, frozenset())
    changes = body.model_dump(exclude_unset=True, exclude={"label"})
    if refused := sorted(f for f, v in changes.items() if f in locked and v != getattr(before, f)):
        raise HTTPException(422, f"Em {before.label}, a lei não deixa mudar: {', '.join(refused)}")
    if "paid" in changes and changes["paid"] != before.paid and (month := _used_in_closed_month(db, company, code)):
        raise HTTPException(409, f"{before.label} já foi usado no mês fechado {month}: mudar o abono mudaria o cálculo desse mês. "
                                 "Crie outro motivo.")
    label = _check_label(db, company.id, body.label, code) if body.label is not None else None
    row = reasons.row_for(db, company.id, code)
    reasons.apply(row, label, changes)
    db.flush()
    after = reasons.catalog(db, company.id)[code]
    diff = {k: v for k, v in after.as_dict().items() if v != before.as_dict().get(k)}
    if diff:
        audit.log(db, actor, "update", "absence_reason", code, before={k: before.as_dict()[k] for k in diff}, after=diff,
                  ip=client_ip(request))
    db.commit()
    return after.as_dict()
