"""Banco de horas.

Saldo = movimento automático diário + créditos - compensações lançados pelo RH.

- **Automático:** o saldo de cada dia já apurado pelo espelho (depois da tolerância legal), a partir da data de
  início do banco do trabalhador. Só entram dias com jornada concluída (`status == "ok"`): dia em andamento,
  incompleto ou futuro não contam. **Faltas de dia inteiro não entram sozinhas**: descontá-las do banco é decisão do
  RH, feita com uma compensação. A folga tirada para abater o banco é lançada como ausência "Folga do banco de horas":
  o dia fica justificado (sem falta) e as horas da jornada saem do banco.
- **Lançamentos do RH** (`hour_bank_entries`): append-only; corrigir é lançar o contrário.
- **Quitação** (CLT art. 59, §§ 2º, 3º e 5º): o saldo positivo não compensado no prazo é pago como hora extra
  (`quitacao`, que sai do banco e vai para a exportação da folha no mês do lançamento); o saldo negativo pode ser
  perdoado pela empresa (`perdao`, que zera o débito sem desconto).
- **Prazo de compensação:** o saldo positivo de mais de `bank_expiry_months` meses ainda não compensado é sinalizado.
  O que sai do banco depois da data de corte (compensação, quitação, dias a menos) consome primeiro as horas mais
  antigas: vencido = saldo na data de corte menos essas saídas, limitado ao saldo atual.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Company, HourBankEntry, User
from .mirror import month_days

SIGN = {"credito": 1, "compensacao": -1, "quitacao": -1, "perdao": 1}


def entry_label(e: HourBankEntry) -> str:
    return {"credito": "crédito: ", "compensacao": "compensação: ", "perdao": "saldo negativo perdoado: ",
            "quitacao": f"pago como hora extra ({e.paid_percent}%): "}[e.kind]


@dataclass
class Movement:
    date: date
    minutes: int  # com sinal: positivo soma, negativo subtrai
    source: str  # "automatico" | "lancamento"
    description: str


def today_local(company: Company) -> date:
    return datetime.now(ZoneInfo(company.timezone)).date()


def bank_start(user: User) -> date | None:
    return user.hour_bank_start if user.hour_bank_enabled else None


def months_ago(d: date, n: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 - n, 12)
    last_day = [31, 29 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m]
    return date(y, m + 1, min(d.day, last_day))


def _month_range(start: date, end: date):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def movements(db: Session, company: Company, user: User, start: date, end: date) -> list[Movement]:
    """Movimentos (automáticos e do RH) no período, em ordem de data."""
    out: list[Movement] = []
    for year, month in _month_range(start, end):
        for day in month_days(db, user, company, year, month):
            if not start <= day.date <= end or day.balance == 0:
                continue
            if day.status == "ok":
                label = "horas extras do dia" if day.balance > 0 else "horas a menos no dia"
                out.append(Movement(day.date, day.balance, "automatico", label))
            elif day.status == "justificada" and day.bank_off:
                out.append(Movement(day.date, day.balance, "automatico", "folga compensada pelo banco"))
    entries = db.execute(
        select(HourBankEntry).where(
            HourBankEntry.user_id == user.id, HourBankEntry.entry_date >= start, HourBankEntry.entry_date <= end
        )
    ).scalars().all()
    for e in entries:
        sign = SIGN[e.kind]
        out.append(Movement(e.entry_date, sign * e.minutes, "lancamento", entry_label(e) + e.reason))
    return sorted(out, key=lambda m: (m.date, m.source))


def _planned_minutes(db: Session, company: Company, user: User, start: date, end: date) -> int:
    """Horas de trabalho previstas (escala, sem feriado nem folga) entre as datas, em minutos."""
    return sum(d.planned for y, m in _month_range(start, end) for d in month_days(db, user, company, y, m)
               if start <= d.date <= end and d.working)


def cover_problem(db: Session, company: Company, user: User, start: date, end: date, exclude_id: int | None = None) -> str | None:
    """A folga do banco só vale se o saldo cobre as horas dos dias (e as de outras folgas ainda por vir). Devolve o motivo
    da recusa, ou `None` se está tudo certo."""
    from ..models import Absence
    from . import reasons

    if not user.hour_bank_enabled:
        return f"{user.name} não usa banco de horas"
    needed = _planned_minutes(db, company, user, start, end)
    if needed <= 0:
        return "O período não tem dia de trabalho previsto na escala"
    today = today_local(company)
    codes = [c for c, r in reasons.catalog(db, company.id).items() if r.bank]
    others = db.execute(select(Absence).where(
        Absence.user_id == user.id, Absence.kind.in_(codes), Absence.status.in_(("pending", "approved")),
        Absence.end_date > today)).scalars().all()
    committed = sum(_planned_minutes(db, company, user, max(a.start_date, today + timedelta(days=1)), a.end_date)
                    for a in others if a.id != exclude_id)
    balance = summary(db, company, user)["balance"]
    fmt = lambda m: f"{abs(m) // 60}h{abs(m) % 60:02d}"  # noqa: E731
    if balance - committed < needed:
        extra = f", já descontando {fmt(committed)} de outras folgas marcadas" if committed else ""
        return f"O saldo do banco de horas ({'-' if balance < 0 else ''}{fmt(balance)}{extra}) não cobre as {fmt(needed)} da folga"
    return None


def summary(db: Session, company: Company, user: User) -> dict:
    if not user.hour_bank_enabled:
        return {"enabled": False, "balance": 0, "alerts": []}
    today = today_local(company)
    start = user.hour_bank_start or today
    moves = movements(db, company, user, start, today)
    balance = sum(m.minutes for m in moves)
    cutoff = months_ago(today, company.bank_expiry_months)
    balance_at_cutoff = sum(m.minutes for m in moves if m.date <= cutoff)
    # o que saiu do banco depois do corte (compensação, quitação, dias a menos) consome primeiro as horas mais antigas
    used_after = -sum(m.minutes for m in moves if m.date > cutoff and m.minutes < 0)
    at_risk = max(0, min(balance_at_cutoff - used_after, balance))

    alerts = []
    if company.bank_max_minutes is not None and balance > company.bank_max_minutes:
        alerts.append({"code": "acima_do_limite", "message": f"Saldo acima do limite de {company.bank_max_minutes // 60}h"})
    if at_risk > 0:
        alerts.append({"code": "prazo_de_compensacao",
                       "message": f"{at_risk // 60}h{at_risk % 60:02d} com mais de {company.bank_expiry_months} meses ainda não compensadas"})
    return {
        "enabled": True, "since": start.isoformat(), "balance": balance,
        "automatic": sum(m.minutes for m in moves if m.source == "automatico"),
        "credits": sum(m.minutes for m in moves if m.source == "lancamento" and m.minutes > 0),
        "compensations": -sum(m.minutes for m in moves if m.source == "lancamento" and m.minutes < 0),
        "limit_minutes": company.bank_max_minutes, "expiry_months": company.bank_expiry_months,
        "at_risk_minutes": at_risk, "alerts": alerts,
    }


# --- Quitação ----------------------------------------------------------------------------------------------------------
SETTLE_MODES = {
    "vencido": "Pagar as horas vencidas (saldo positivo além do prazo de compensação)",
    "positivo": "Pagar todo o saldo positivo",
    "negativo": "Perdoar o saldo negativo",
}


def settlement_plan(db: Session, company: Company, users: list[User], mode: str, max_minutes: int | None = None) -> list[dict]:
    """O que cada pessoa teria quitado: minutos e o tipo de lançamento (quitacao ou perdao)."""
    rows = []
    for u in users:
        s = summary(db, company, u)
        if not s["enabled"]:
            continue
        if mode == "vencido":
            minutes, kind = s["at_risk_minutes"], "quitacao"
        elif mode == "positivo":
            minutes, kind = max(0, s["balance"]), "quitacao"
        else:
            minutes, kind = max(0, -s["balance"]), "perdao"
        if max_minutes is not None:
            minutes = min(minutes, max_minutes)
        rows.append({"user_id": u.id, "name": u.name, "balance": s["balance"], "at_risk": s["at_risk_minutes"],
                     "minutes": minutes, "kind": kind, "after": s["balance"] + SIGN[kind] * minutes})
    return rows


def paid_in_month(db: Session, user: User, year: int, month: int) -> dict[int, int]:
    """Minutos de banco pagos como hora extra no mês (lançamentos de quitação), por percentual."""
    first = date(year, month, 1)
    last = date(year + (month == 12), month % 12 + 1, 1)
    out: dict[int, int] = {}
    for e in db.execute(select(HourBankEntry).where(HourBankEntry.user_id == user.id, HourBankEntry.kind == "quitacao",
                                                    HourBankEntry.entry_date >= first, HourBankEntry.entry_date < last)).scalars():
        out[e.paid_percent or 50] = out.get(e.paid_percent or 50, 0) + e.minutes
    return out


def statement(db: Session, company: Company, user: User, start: date, end: date) -> dict:
    """Extrato com saldo corrente. `opening` é o saldo antes de `start`."""
    if not user.hour_bank_enabled:
        return {"enabled": False, "opening": 0, "lines": [], "closing": 0}
    first = user.hour_bank_start or start
    moves = movements(db, company, user, first, end)
    opening = sum(m.minutes for m in moves if m.date < start)
    running, lines = opening, []
    for m in moves:
        if m.date < start:
            continue
        running += m.minutes
        lines.append({"date": m.date.isoformat(), "minutes": m.minutes, "source": m.source,
                      "description": m.description, "balance": running})
    return {"enabled": True, "opening": opening, "lines": lines, "closing": running}
