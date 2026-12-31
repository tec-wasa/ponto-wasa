"""Motor de cálculo do espelho de ponto. Puro: não acessa banco."""
import calendar
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .punching import IN_KINDS

INTERVAL_THRESHOLD = 360  # CLT art. 71: jornada > 6 h exige intervalo mínimo de 1 h
MIN_INTERVAL = 60
EXTRA_LIMIT = 120  # CLT art. 59: no máximo 2 h extras por dia
NIGHT_START, NIGHT_END = 22, 5  # CLT art. 73 (trabalho urbano): 22h às 5h
NIGHT_HOUR_MINUTES = 52.5  # a hora noturna tem 52 min 30 s: cada 52,5 min reais contam como 60
SHIFT_GAP = timedelta(hours=6)  # turno que vira a noite: o par que começa até 6 h depois da saída anterior é do mesmo turno


def night_overlap_minutes(a: datetime, b: datetime) -> int:
    """Minutos reais do intervalo [a, b) (horário local) que caem entre 22h e 5h."""
    total = 0.0
    for offset in (-1, 0, 1):
        day = a.date() + timedelta(days=offset)
        w_start = datetime(day.year, day.month, day.day, NIGHT_START, tzinfo=a.tzinfo)
        w_end = datetime(day.year, day.month, day.day, tzinfo=a.tzinfo) + timedelta(days=1, hours=NIGHT_END)
        lo, hi = max(a, w_start), min(b, w_end)
        if hi > lo:
            total += (hi - lo).total_seconds() / 60
    return int(total)


def extended_night_minutes(day_pairs: list[tuple[datetime, datetime]]) -> int:
    """Prorrogação da jornada noturna (CLT art. 73, § 5º; Súmula 60, II, do TST): quem cumpre todo o período das 22h às 5h
    e continua trabalhando tem as horas depois das 5h também como noturnas. Devolve esses minutos (depois das 5h)."""
    if not day_pairs:
        return 0
    first, last = day_pairs[0][0], day_pairs[-1][1]
    for offset in (-1, 0):
        day = first.date() + timedelta(days=offset)
        w_start = datetime(day.year, day.month, day.day, NIGHT_START, tzinfo=first.tzinfo)
        w_end = datetime(day.year, day.month, day.day, tzinfo=first.tzinfo) + timedelta(days=1, hours=NIGHT_END)
        if first <= w_start and last > w_end:
            return int(sum(max(0.0, (b - max(a, w_end)).total_seconds() / 60) for a, b in day_pairs))
    return 0


def reduced_duration(worked: int, night: int) -> int:
    """Duração da jornada considerando a hora noturna reduzida (Art. 84, VI)."""
    return worked - night + round(night * 60 / NIGHT_HOUR_MINUTES)


@dataclass
class Justification:
    """Ausência justificada aprovada que cobre um dia. `minutes` vazio = dia inteiro."""
    label: str
    minutes: int | None = None
    paid: bool = True  # abona a jornada; sem abono o dia fica justificado, mas as horas continuam devidas
    absenteeism: bool = False  # o motivo conta no índice de absenteísmo
    bank: bool = False  # folga do banco de horas: não é falta, e as horas do dia saem do banco


@dataclass
class ScheduleRule:
    weekdays: tuple[int, ...] = (0, 1, 2, 3, 4)
    daily_minutes: int = 480
    tolerance_minutes: int = 10
    crosses_midnight: bool = False  # padrão: o turno se encerra à meia-noite
    # carga de cada dia da semana quando a jornada tem horário próprio por dia (services/workday.py); vazio = daily_minutes
    daily_by_weekday: dict[int, int] = field(default_factory=dict)
    # Escala cíclica (12x36, 6x1, 5x2 corrido...): (dias de trabalho, dias de folga, primeiro dia de trabalho do ciclo).
    # Com ela, os dias de trabalho seguem o ciclo e não os dias da semana.
    cycle: tuple[int, int, date] | None = None
    holidays_worked: bool = False  # feriado no dia de plantão é dia normal (12x36: CLT art. 59-A, parágrafo único)
    # Súmula 60, II: horas depois das 5h de quem cumpriu todo o período noturno também são noturnas. Na 12x36 a prorrogação
    # é considerada compensada (art. 59-A, parágrafo único), salvo convenção: aí fica desligada por padrão.
    night_extension: bool = True
    # Intervalo pré-assinalado (CLT art. 74, § 2º): por dia da semana, (início "HH:MM", minutos). Quem bate só entrada e
    # saída tem esse intervalo descontado, desde que a jornada do dia o cubra inteiro.
    preassigned_breaks: dict[int, tuple[str, int]] = field(default_factory=dict)
    break_indemnified: bool = False  # escala sem intervalo previsto (12x36 com intervalo indenizado, art. 59-A)

    def daily(self, weekday: int) -> int:
        return self.daily_by_weekday.get(weekday, self.daily_minutes)

    def works(self, d: date) -> bool:
        """Dia de trabalho pela jornada (sem olhar feriado)."""
        if self.cycle:
            work, off, start = self.cycle
            return (d - start).days % (work + off) < work
        return d.weekday() in self.weekdays


@dataclass
class DayResult:
    date: date
    expected: int = 0
    worked: int = 0
    night_minutes: int = 0  # minutos reais trabalhados entre 22h e 5h
    reduced_minutes: int = 0  # duração considerando a hora noturna reduzida
    balance: int = 0
    status: str = "ok"  # ok|folga|feriado|falta|incompleto|hoje|futuro|anterior|justificada
    justification: str | None = None
    holiday: str | None = None  # nome do feriado do dia (jornada prevista zero)
    punches: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Detalhe dos pares do dia (horário local), usado pelas inconsistências: primeira entrada, última saída,
    # soma dos intervalos entre os pares e o maior trecho trabalhado sem parar.
    first_in: datetime | None = None
    last_out: datetime | None = None
    break_minutes: int = 0
    longest_stretch: int = 0
    # Escala cíclica: o dia é de plantão? (usado nas horas extras, no DSR e nas inconsistências de intervalo)
    cyclic: bool = False
    night_extended: int = 0  # minutos depois das 5h contados como noturnos (Súmula 60, II), já somados em night_minutes
    working: bool = False  # dia de trabalho previsto, já considerando feriado
    break_indemnified: bool = False
    unpaid: bool = False  # justificado sem abono (as horas do dia continuam devidas)
    bank_off: bool = False  # folga do banco de horas: dia justificado, com as horas descontadas do banco
    planned: int = 0  # jornada do dia pela escala, antes de qualquer justificativa (base do absenteísmo)
    absent_justified: int = 0  # minutos justificados por motivo que conta no absenteísmo


def compute_month(
    punches: list[tuple[datetime, str]],
    rule: ScheduleRule,
    tz: str,
    year: int,
    month: int,
    today: date,
    start: date | None = None,
    justified: dict[date, Justification] | None = None,
    holidays: dict[date, str] | None = None,
) -> list[DayResult]:
    """`punches`: (occurred_at UTC naive, kind) válidos (sem desconsiderados), qualquer ordem.

    `start`: data de admissão; dias anteriores sem marcações não geram falta nem saldo.
    `justified`: ausências aprovadas por dia. Dia inteiro justificado sem marcações vira "justificada" (sem falta nem
    saldo); com marcações, a jornada esperada é zero (o que foi trabalhado conta como saldo). Justificativa parcial
    (em minutos) reduz a jornada esperada, mas só vale se houve marcações (sem marcações continua sendo falta).
    `holidays`: feriados por dia. Num feriado a jornada prevista é zero: sem marcações vira "feriado"; o que for trabalhado
    entra como saldo positivo (hora extra).
    """
    zone = ZoneInfo(tz)
    local = sorted(
        ((p.replace(tzinfo=ZoneInfo("UTC")).astimezone(zone), k) for p, k in punches),
        key=lambda x: x[0],
    )

    days = {
        date(year, month, d): DayResult(date(year, month, d))
        for d in range(1, calendar.monthrange(year, month)[1] + 1)
    }
    pairs: dict[date, list[tuple[datetime, datetime]]] = {d: [] for d in days}
    open_in: dict[date, bool] = {}

    # Pareia entrada -> saída em sequência; o tempo é atribuído ao dia da entrada
    # (jornadas que viram a meia-noite ficam inteiras no dia em que começaram).
    current_in: datetime | None = None
    prev_out: datetime | None = None
    prev_key: date | None = None

    def shift_key(entry: datetime) -> date:
        # turno que vira a noite com intervalo depois da meia-noite: o par seguinte continua no dia em que o turno começou
        if rule.crosses_midnight and prev_out is not None and prev_key is not None and entry - prev_out <= SHIFT_GAP:
            return prev_key
        return entry.date()

    for when, kind in local:
        if current_in is not None and not rule.crosses_midnight and when.date() != current_in.date():
            open_in[current_in.date()] = True  # jornada que não vira a noite: a entrada ficou sem saída ("saída ausente")
            current_in = None
        if current_in is None:
            if kind in IN_KINDS:
                current_in = when
        else:
            if kind in IN_KINDS:  # entrada repetida: mantém a primeira
                continue
            key = shift_key(current_in)
            pairs.setdefault(key, []).append((current_in, when))
            prev_out, prev_key = when, key
            current_in = None
    if current_in is not None:
        open_in[shift_key(current_in)] = True

    if rule.preassigned_breaks:  # intervalo pré-assinalado: o par único do dia é dividido em volta do intervalo previsto
        for key, plist in pairs.items():
            brk = rule.preassigned_breaks.get(key.weekday())
            if len(plist) != 1 or not brk or brk[1] <= 0:
                continue
            a, b = plist[0]
            h, m = (int(x) for x in brk[0].split(":"))
            bs = datetime(key.year, key.month, key.day, h, m, tzinfo=a.tzinfo)
            if bs < a:  # turno da noite com o intervalo depois da meia-noite
                bs += timedelta(days=1)
            be = bs + timedelta(minutes=brk[1])
            if a < bs and be < b:
                plist[:] = [(a, bs), (be, b)]

    for when, kind in local:
        d = when.date()
        if d in days:
            days[d].punches.append(f"{when:%H:%M} {kind}")

    for d, res in days.items():
        res.holiday = (holidays or {}).get(d)
        working = rule.works(d) and (not res.holiday or rule.holidays_worked)
        res.expected = res.planned = rule.daily(d.weekday()) if working else 0
        res.cyclic, res.working, res.break_indemnified = rule.cycle is not None, working, rule.break_indemnified
        day_pairs = pairs.get(d, [])
        just = (justified or {}).get(d)
        if just and working:
            if just.bank and just.minutes is None:  # folga do banco: justificado, sem falta nem DSR; a jornada sai do banco
                res.justification, res.bank_off = just.label, True
            elif not just.paid:  # justificado sem abono: anota o motivo, mas a jornada continua devida
                res.justification, res.unpaid = just.label, True
                if just.minutes is None and just.absenteeism:  # parcial sem abono já aparece como atraso
                    res.absent_justified = res.planned
            elif just.minutes is None:
                res.justification, res.expected = just.label, 0
                res.absent_justified = res.planned if just.absenteeism else 0
            elif any(when.date() == d for when, _ in local):  # parcial só vale se houve marcações no dia
                res.justification, res.expected = just.label, max(0, res.expected - just.minutes)
                res.absent_justified = res.planned - res.expected if just.absenteeism else 0
        res.worked = sum(int((b - a).total_seconds() // 60) for a, b in day_pairs)
        res.night_minutes = sum(night_overlap_minutes(a, b) for a, b in day_pairs)
        if rule.night_extension:
            res.night_extended = extended_night_minutes(day_pairs)
            res.night_minutes += res.night_extended
        res.reduced_minutes = reduced_duration(res.worked, res.night_minutes)
        if day_pairs:
            res.first_in, res.last_out = day_pairs[0][0], day_pairs[-1][1]
            res.break_minutes = sum(
                int((day_pairs[i + 1][0] - day_pairs[i][1]).total_seconds() // 60) for i in range(len(day_pairs) - 1)
            )
            res.longest_stretch = max(int((b - a).total_seconds() // 60) for a, b in day_pairs)

        if start and d < start and not res.punches:
            res.status, res.expected = "anterior", 0
            continue

        if open_in.get(d):
            res.status = "hoje" if d >= today else "incompleto"
            if res.status == "incompleto":
                res.warnings.append("marcação de saída ausente")
            continue

        if d > today:
            res.status = "futuro"
        elif d == today:
            res.status = "hoje"
        elif res.justification and not res.punches and just.minutes is None:
            res.status = "justificada"
            res.balance = -res.expected  # sem abono, o dia continua devido (com abono, a jornada já é zero)
        elif res.holiday and not res.punches and not working:
            res.status = "feriado"
        elif res.expected == 0 and not res.punches:
            res.status = "folga"
        elif res.expected > 0 and not res.punches:
            res.status = "falta"
            res.balance = -res.expected
        else:
            diff = res.worked - res.expected
            res.balance = 0 if abs(diff) <= rule.tolerance_minutes else diff

        if res.worked > INTERVAL_THRESHOLD:
            gap = sum(
                int((day_pairs[i + 1][0] - day_pairs[i][1]).total_seconds() // 60)
                for i in range(len(day_pairs) - 1)
            )
            if gap < MIN_INTERVAL:
                res.warnings.append("intervalo inferior a 1 h em jornada acima de 6 h")
        if res.balance > EXTRA_LIMIT:
            res.warnings.append("horas extras acima de 2 h no dia")
    return list(days.values())
