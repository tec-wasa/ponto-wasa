"""Ausências justificadas (RF-13): regras de quem pode pedir/registrar/aprovar e como se visualizam."""
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import permissions as perm
from ..models import Absence, Company, User
from . import reasons
from .punching import month_is_closed

# Quem pode pedir, o que pode ser parcial e o que é dado de saúde vêm do cadastro de motivos (services/reasons.py).

MAX_DAYS = 366
EMPLOYEE_LOOKBACK_DAYS = 90  # o colaborador não abre pedido de mais de 90 dias atrás


def months_of(start: date, end: date):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield f"{y:04d}-{m:02d}"
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def touches_closed_month(db: Session, company: Company, start: date, end: date) -> str | None:
    """Primeiro mês fechado que o período atinge, se houver."""
    for month in months_of(start, end):
        if month_is_closed(db, company.id, month):
            return month
    return None


def overlapping(db: Session, user_id: int, start: date, end: date, exclude_id: int | None = None) -> list[Absence]:
    q = select(Absence).where(
        Absence.user_id == user_id, Absence.status.in_(("pending", "approved")),
        Absence.start_date <= end, Absence.end_date >= start,
    )
    if exclude_id:
        q = q.where(Absence.id != exclude_id)
    return list(db.execute(q).scalars())


def validate_period(reason: reasons.Reason | None, start: date, end: date, minutes: int | None) -> str | None:
    if reason is None or not reason.active:
        return "Motivo de ausência inválido ou desativado"
    if end < start:
        return "A data final é anterior à inicial"
    if (end - start).days + 1 > MAX_DAYS:
        return f"O período não pode passar de {MAX_DAYS} dias"
    if minutes is not None:
        if not reason.partial:
            return f"{reason.label} não pode ser lançado só em parte do dia"
        if start != end:
            return "Ausência parcial vale para um único dia"
        if not 1 <= minutes <= 12 * 60:
            return "Informe de 1 minuto a 12 horas"
    return None


def can_view_detail(actor: User, absence: Absence, cat: dict[str, reasons.Reason]) -> bool:
    """Motivo e anexo de dado sensível (LGPD, art. 11): o dono e o RH/admin. Gestor e demais só veem o fato e o período."""
    if not reasons.get(cat, absence.kind).sensitive:
        return True
    return actor.id == absence.user_id or perm.can(actor, "absences.register")


def serialize(actor: User, a: Absence, cat: dict[str, reasons.Reason], owner_name: str | None = None) -> dict:
    detail = can_view_detail(actor, a, cat)
    reason = reasons.get(cat, a.kind)
    return {
        "id": a.id, "user_id": a.user_id, "user_name": owner_name, "kind": a.kind, "kind_label": reason.label, "paid": reason.paid,
        "start_date": a.start_date.isoformat(), "end_date": a.end_date.isoformat(), "minutes": a.minutes,
        "reason": a.reason if detail else None, "attachment_name": a.attachment_name if detail else None,
        "restricted": not detail, "status": a.status, "decided_by": a.decided_by, "decision_note": a.decision_note,
        "created_by": a.created_by, "batch_id": a.batch_id,
    }


def days_between(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)
