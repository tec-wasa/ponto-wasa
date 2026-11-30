"""Histórico de alterações de cada dia (Gestão > Tratamento): quem incluiu, desconsiderou, desfez, pediu, aprovou, recusou,
justificou ou resolveu algo naquele dia, e quando.

Tudo sai da trilha de auditoria (append-only), cruzada com os ajustes, ausências e inconsistências da pessoa. Nada novo é
gravado. O motivo de ausência não entra: é dado de saúde e por isso também não vai para a trilha.
"""
from collections.abc import Callable
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Absence, Adjustment, AuditLog, Company, Punch, User
from . import reasons
from .inconsistencies import KINDS

MARK = {"entrada": "a entrada", "inicio_intervalo": "o intervalo", "fim_intervalo": "o retorno do intervalo", "saida": "a saída"}


def _hm(at: datetime, zone: ZoneInfo) -> str:
    return at.replace(tzinfo=ZoneInfo("UTC")).astimezone(zone).strftime("%H:%M")


def _adjustment_text(action: str, adj: Adjustment, mark: str) -> str | None:
    include = adj.kind == "incluir"
    what = f"a inclusão d{mark[0]} {mark[2:]}" if include else f"desconsiderar {mark}"
    if action == "treat":
        return f"Incluiu {mark}" if include else f"Desconsiderou {mark}"
    if action == "create":
        return f"Pediu {what}" if include else f"Pediu para desconsiderar {mark}"
    if action in ("approve", "self_approve"):
        return ("Aprovou o próprio pedido: " if action == "self_approve" else "Aprovou o pedido: ") + what
    if action in ("reject", "self_reject"):
        return f"Recusou o pedido: {what}"
    if action == "revoke":
        return f"Desfez a inclusão d{mark[0]} {mark[2:]}" if include else f"Desfez a desconsideração d{mark[0]} {mark[2:]}"
    return None


def _absence_text(action: str, a: Absence, after: dict | None, label: str) -> str | None:
    label = label.lower()
    if a.minutes:
        label += f" de {a.minutes // 60}h{a.minutes % 60:02d}"
    if a.start_date != a.end_date:
        label += f" ({a.start_date:%d/%m} a {a.end_date:%d/%m})"
    if action == "create":
        batch = " (em lote)" if after and after.get("batch_id") else ""
        return (f"Lançou {label}{batch}" if (after or {}).get("status") == "approved" else f"Pediu {label}")
    if action in ("approve", "self_approve"):
        return f"Aprovou {label}"
    if action in ("reject", "self_reject"):
        return f"Recusou {label}"
    if action == "cancel":
        return f"Cancelou {label}"
    return None


def month_history(db: Session, company: Company, target: User, adjustments: list[Adjustment], punches: dict[int, Punch],
                  first: date, last: date, local_day: Callable[[datetime], str]) -> dict[str, list[dict]]:
    """{dia ISO: [{at, by, text, note}]} do mês [first, last], do mais antigo para o mais recente."""
    zone = ZoneInfo(company.timezone)
    names = {u.id: u.name for u in db.execute(select(User).where(User.company_id == company.id)).scalars()}
    out: dict[str, list[dict]] = {}

    def add(day: str, row: AuditLog | None, text: str, note: str | None = None, at: datetime | None = None, by: int | None = None):
        out.setdefault(day, []).append({"at": row.at if row else at, "by": names.get(row.actor_id if row else by), "text": text,
                                        "note": note or None})

    # ajustes: o dia é o da marcação incluída ou desconsiderada
    adj_day: dict[str, tuple[Adjustment, str, str]] = {}
    for a in adjustments:
        if a.kind == "incluir":
            at, kind = a.requested_at, a.punch_kind
        else:
            p = punches.get(a.target_punch_id)
            at, kind = (p.occurred_at, p.kind) if p else (None, None)
        if at is None:
            continue
        day = local_day(at)
        if first.isoformat() <= day <= last.isoformat():
            adj_day[str(a.id)] = (a, day, f"{MARK.get(kind, 'a marcação')} das {_hm(at, zone)}")
    seen: set[tuple[str, str]] = set()
    if adj_day:
        for row in db.execute(select(AuditLog).where(AuditLog.company_id == company.id, AuditLog.entity == "adjustment",
                                                     AuditLog.entity_id.in_(list(adj_day))).order_by(AuditLog.id)).scalars():
            a, day, mark = adj_day[row.entity_id]
            text = _adjustment_text(row.action, a, mark)
            if not text:
                continue
            seen.add((row.entity_id, "revoke" if row.action == "revoke" else "origin"))
            after = row.after or {}
            note = a.reason if row.action in ("treat", "create") else after.get("note")
            add(day, row, text, note)
    undone = {}  # importação desfeita: também uma linha só, com o lote
    for key, (a, day, mark) in adj_day.items():  # importação: uma linha só na trilha, para o lote inteiro
        if (key, "origin") in seen or not a.decided_at:
            continue
        add(day, None, f"Incluiu {mark} (importação)", a.decision_note, a.decided_at, a.decided_by)
        if a.status == "revoked" and (key, "revoke") not in seen:
            if not undone:
                undone = {(r.after or {}).get("batch"): r for r in db.execute(select(AuditLog).where(
                    AuditLog.company_id == company.id, AuditLog.entity == "adjustment", AuditLog.action == "undo_import")).scalars()}
            row = undone.get(a.decision_note)
            if row:
                add(day, row, f"Desfez a importação d{mark[0]} {mark[2:]}")

    # ausências: entram em cada dia do período que cai no mês
    absences = {str(a.id): a for a in db.execute(select(Absence).where(
        Absence.user_id == target.id, Absence.start_date <= last, Absence.end_date >= first)).scalars()}
    if absences:
        cat = reasons.catalog(db, company.id)
        for row in db.execute(select(AuditLog).where(AuditLog.company_id == company.id, AuditLog.entity == "absence",
                                                     AuditLog.entity_id.in_(list(absences))).order_by(AuditLog.id)).scalars():
            a = absences[row.entity_id]
            text = _absence_text(row.action, a, row.after, reasons.get(cat, a.kind).label)
            if not text:
                continue
            note = (row.after or {}).get("note")
            d = max(a.start_date, first)
            while d <= min(a.end_date, last):
                add(d.isoformat(), row, text, note)
                d += timedelta(days=1)

    # inconsistências resolvidas e reabertas (a linha da resolução some ao reabrir; a trilha guarda o dia)
    for row in db.execute(select(AuditLog).where(AuditLog.company_id == company.id, AuditLog.entity == "inconsistency",
                                                 AuditLog.action.in_(("resolve", "reopen"))).order_by(AuditLog.id)).scalars():
        info = (row.after if row.action == "resolve" else row.before) or {}
        day = info.get("date") or ""
        if info.get("user_id") != target.id or not (first.isoformat() <= day <= last.isoformat()):
            continue
        label = KINDS.get(info.get("kind"), (info.get("kind"), ""))[0]
        if row.action == "resolve":
            add(day, row, f"Marcou como resolvida: {label.lower()}", info.get("note"))
        else:
            add(day, row, f"Reabriu a inconsistência: {label.lower()}")

    for events in out.values():
        events.sort(key=lambda e: e["at"])
    return out
