"""Preenchimento automático pelo horário da escala (Gestão > Tratamento).

Completa um dia com as marcações previstas na jornada daquele dia (entrada, intervalo, retorno e saída), como inclusões
aprovadas com o motivo informado. Serve para trabalho externo, viagem, falha no aparelho. Regras:

- só dias de trabalho previstos (com escala cíclica e feriados já considerados) e já passados;
- dia justificado o dia todo não é preenchido; dia com pedido pendente também não (decida o pedido primeiro);
- o que a pessoa bateu fica: entram só as marcações que faltam, no horário da escala, e o resultado tem de formar a
  sequência da jornada (senão o dia é pulado e precisa ser completado à mão);
- intervalo pré-assinalado: só entrada e saída.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from ..models import Schedule
from . import workday
from .punching import KIND_LABEL
from .timecalc import DayResult

DAY = 24 * 60


@dataclass
class Planned:
    kind: str
    at: datetime  # UTC, sem fuso

    def as_dict(self, zone: ZoneInfo) -> dict:
        local = self.at.replace(tzinfo=ZoneInfo("UTC")).astimezone(zone)
        return {"kind": self.kind, "label": KIND_LABEL[self.kind], "time": f"{local:%H:%M}", "at": self.at.isoformat()}


def planned_marks(sched: Schedule, day: date) -> list[tuple[int, str]]:
    """(minutos desde 00:00 do dia, tipo) das marcações previstas; o fim pode passar de 24 h em turno noturno."""
    p = workday.plan_or_base(sched, day.weekday())
    periods = p.periods()
    if sched.break_preassigned or len(periods) == 1:
        return [(periods[0][0], "entrada"), (periods[-1][1], "saida")]
    (a, b), (c, d) = periods
    return [(a, "entrada"), (b, "inicio_intervalo"), (c, "fim_intervalo"), (d, "saida")]


def plan_day(sched: Schedule | None, d: DayResult, zone: ZoneInfo, now: datetime, pending_days: set[date]) -> tuple[list[Planned], str | None]:
    """Marcações a incluir no dia, ou o motivo de pular."""
    if sched is None:
        return [], "Sem jornada cadastrada"
    if d.status in ("futuro", "hoje", "anterior") or d.date >= now.replace(tzinfo=ZoneInfo("UTC")).astimezone(zone).date():
        return [], "Só dias que já passaram"
    if not d.working:
        return [], "Não é dia de trabalho pela escala"
    if d.status == "justificada":
        return [], "Dia justificado"
    if d.date in pending_days:
        return [], "Há pedido pendente neste dia: decida em Aprovações"
    plan = planned_marks(sched, d.date)
    start = plan[0][0]
    present: list[tuple[int, str]] = []
    for p in d.punches:
        hhmm, kind = p.split(" ")[:2]
        minute = workday.to_min(hhmm)
        if minute < start - 6 * 60 and (sched.crosses_midnight or plan[-1][0] > DAY):
            minute += DAY  # batida depois da meia-noite, no turno da noite anterior
        present.append((minute, kind))
    kinds = [k for _, k in present]
    if len(kinds) != len(set(kinds)):
        return [], "O dia tem mais de uma jornada: complete à mão"
    missing = [(m, k) for m, k in plan if k not in kinds]
    if not missing:
        return [], "O dia já está completo"
    merged = sorted(present + missing)
    if [k for _, k in merged] != [k for _, k in plan]:
        return [], "As batidas do dia não batem com o horário da escala: complete à mão"
    base = datetime(d.date.year, d.date.month, d.date.day, tzinfo=zone)
    out = []
    for minute, kind in missing:
        at = (base + timedelta(minutes=minute)).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
        if at > now:
            return [], "O horário da escala ainda não passou"
        out.append(Planned(kind, at))
    return out, None
