"""Horário de cada dia da semana de uma jornada.

A jornada tem um horário padrão (início, carga diária, início e duração do intervalo) e pode ter horário próprio em
alguns dias da semana (`Schedule.day_plans`), por exemplo segunda a quinta 8h48 e sexta 8h, ou sábado só de manhã.
Os dias de trabalho são os de `Schedule.weekdays`; os outros são folga. Tudo que precisa do horário de um dia (cálculo
do espelho, atraso no painel, folha de ponto, espelho detalhado, AEJ e a sequência das batidas) passa por aqui.
"""
from dataclasses import asdict, dataclass
from datetime import date

from ..models import Schedule

WEEKDAY_SHORT = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
FIELDS = ("start_time", "daily_minutes", "break_start", "break_minutes")
PLAN_DEFAULTS = {"break_start": "12:00", "break_minutes": 0}


@dataclass(frozen=True)
class DayPlan:
    start_time: str = "08:00"
    daily_minutes: int = 480
    break_start: str = "12:00"
    break_minutes: int = 60

    def periods(self) -> list[tuple[int, int]]:
        """Trechos de trabalho em minutos desde 00:00 (o fim pode passar de 24 h em turno que vira a noite)."""
        start = to_min(self.start_time)
        if self.break_minutes > 0:
            first = (to_min(self.break_start) - start) % (24 * 60)
            if 0 < first < self.daily_minutes:
                back = start + first + self.break_minutes
                return [(start, start + first), (back, back + self.daily_minutes - first)]
        return [(start, start + self.daily_minutes)]

    def text(self) -> str:
        """'08:00-12:00 e 13:00-17:00'."""
        return " e ".join(f"{hhmm(a)}-{hhmm(b)}" for a, b in self.periods())


def to_min(value: str) -> int:
    h, m = value.split(":")
    return int(h) * 60 + int(m)


def hhmm(minutes: int) -> str:
    minutes %= 24 * 60
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def weekdays(s: Schedule | None) -> list[int]:
    if not s:
        return []
    return sorted(int(x) for x in s.weekdays.split(",") if x)


def base_plan(s: Schedule) -> DayPlan:
    return DayPlan(s.start_time, s.daily_minutes, s.break_start, s.break_minutes)


def plan(s: Schedule | None, weekday: int) -> DayPlan | None:
    """Horário do dia da semana (0 = segunda); None em dia de folga ou sem jornada."""
    if not s or weekday not in weekdays(s):
        return None
    own = (s.day_plans or {}).get(str(weekday))
    return DayPlan(**{k: own[k] for k in FIELDS}) if own else base_plan(s)


def plan_or_base(s: Schedule | None, weekday: int) -> DayPlan | None:
    """Como `plan`, mas em dia de folga devolve o horário padrão (para quem trabalha na folga)."""
    if not s:
        return None
    return plan(s, weekday) or base_plan(s)


def daily_by_weekday(s: Schedule | None) -> dict[int, int]:
    return {wd: p.daily_minutes for wd in weekdays(s) if (p := plan(s, wd))}


def week_minutes(s: Schedule | None) -> int:
    if cycle_of(s):
        return cycle_week_minutes(s)
    return sum(daily_by_weekday(s).values())


def is_uniform(s: Schedule | None) -> bool:
    return not s or len({plan(s, wd) for wd in weekdays(s)}) <= 1


def groups(s: Schedule | None) -> list[tuple[list[int], DayPlan]]:
    """Dias com o mesmo horário juntos, na ordem da semana: [([0,1,2,3], plano), ([4], plano)]."""
    out: list[tuple[list[int], DayPlan]] = []
    for wd in weekdays(s):
        p = plan(s, wd)
        for days, q in out:
            if q == p:
                days.append(wd)
                break
        else:
            out.append(([wd], p))
    return out


def days_label(days: list[int]) -> str:
    """[0,1,2,3,4] -> 'Seg a Sex'; [0,2,4] -> 'Seg, Qua, Sex'."""
    if len(days) >= 3 and days == list(range(days[0], days[-1] + 1)):
        return f"{WEEKDAY_SHORT[days[0]]} a {WEEKDAY_SHORT[days[-1]]}"
    return ", ".join(WEEKDAY_SHORT[d] for d in days)


def describe(s: Schedule | None) -> str:
    """'Seg a Qui 08:00-12:00 e 13:00-17:48; Sex 08:00-12:00 e 13:00-17:00'."""
    return "; ".join(f"{days_label(days)} {p.text()}" for days, p in groups(s))


def validate(p: dict, crosses_midnight: bool) -> str | None:
    """Mensagem de erro do horário de um dia, ou None."""
    if p["break_minutes"] > 0 and p["daily_minutes"] > 0 and not crosses_midnight and p["break_start"] <= p["start_time"]:
        return "O início do intervalo deve ser posterior ao início da jornada (exceto em turno que vira a meia-noite)"
    if p["break_minutes"] > 0 and p["daily_minutes"] > 0:
        first = (to_min(p["break_start"]) - to_min(p["start_time"])) % (24 * 60)
        if first >= p["daily_minutes"]:
            return "O intervalo começa depois do fim da jornada: confira o início do intervalo e a carga do dia"
    return None


def clean_day_plans(day_plans: dict | None, base: dict, wds: list[int], crosses_midnight: bool) -> dict | None:
    """Normaliza os horários próprios: só dias de trabalho, sem repetir o padrão. Levanta ValueError se inválido."""
    if not day_plans:
        return None
    out = {}
    for key, p in day_plans.items():
        wd = int(key)
        if wd not in wds:
            continue  # dia de folga não tem horário
        p = {**PLAN_DEFAULTS, **{k: p[k] for k in FIELDS if k in p}}  # sem intervalo, break_start pode não vir
        if "start_time" not in p or "daily_minutes" not in p:
            raise ValueError(f"{WEEKDAY_SHORT[wd]}: informe o início e a carga do dia")
        if p == {k: base[k] for k in FIELDS}:
            continue
        err = validate(p, crosses_midnight)
        if err:
            raise ValueError(f"{WEEKDAY_SHORT[wd]}: {err}")
        out[str(wd)] = p
    return out or None


# --- Escala cíclica -------------------------------------------------------------------------------------------------
def cycle_of(s: Schedule | None) -> tuple[int, int, date] | None:
    c = getattr(s, "cycle", None) if s else None
    if not c:
        return None
    return int(c["work"]), int(c["off"]), date.fromisoformat(c["start"])


def cycle_label(s: Schedule | None) -> str | None:
    """'12x36' para plantão de 12 h em dias alternados; senão 'NxM' (dias de trabalho x dias de folga)."""
    c = cycle_of(s)
    if not c:
        return None
    work, off, _ = c
    if work == 1 and off == 1 and s.daily_minutes + s.break_minutes == 12 * 60:
        return "12x36"
    return f"{work}x{off}"


def preassigned_breaks(s: Schedule | None) -> dict[int, tuple[str, int]]:
    """Intervalo pré-assinalado de cada dia da semana: (início, minutos). Vazio quando a jornada não usa."""
    if not s or not getattr(s, "break_preassigned", False):
        return {}
    out = {}
    for wd in range(7):
        p = plan_or_base(s, wd)
        if p.break_minutes > 0:
            out[wd] = (p.break_start, p.break_minutes)
    return out


def night_extension(s: Schedule | None) -> bool:
    """Prorrogação noturna depois das 5h (Súmula 60, II). Na 12x36 ela é considerada compensada (CLT art. 59-A, parágrafo
    único): fica desligada, salvo se a escala pedir (convenção coletiva)."""
    if cycle_label(s) == "12x36":
        return bool(s.cycle.get("night_extension"))
    return True


def holidays_worked(s: Schedule | None) -> bool:
    return bool(cycle_of(s) and s.cycle.get("holidays_worked"))


def cycle_text(s: Schedule) -> str:
    """'escala 12x36: um dia de trabalho e um de folga, a partir de 02/11/2026'."""
    work, off, start = cycle_of(s)

    def n(k: int, what: str) -> str:
        return f"{'um' if k == 1 else k} dia{'s' if k > 1 else ''} de {what}"
    return f"escala {cycle_label(s)}: {n(work, 'trabalho')} e {n(off, 'folga')}, a partir de {start:%d/%m/%Y}"


def describe_cycle(s: Schedule) -> str:
    """'07:00-19:00 (escala 12x36: um dia de trabalho e um de folga, a partir de 02/11/2026)'."""
    return f"{base_plan(s).text()} ({cycle_text(s)})"


def cycle_week_minutes(s: Schedule) -> int:
    """Média semanal da escala: carga x dias de trabalho em 7 dias do ciclo."""
    work, off, _ = cycle_of(s)
    return round(s.daily_minutes * work * 7 / (work + off))


def as_dict(p: DayPlan) -> dict:
    return asdict(p)
