"""Lembrete de batida: avisa no celular (Web Push) quem passou do horário da escala sem bater o ponto.

Regras:
- só quem ligou o lembrete num aparelho (inscrição Web Push) e registra ponto;
- só em dia de trabalho previsto (escala cíclica e feriados considerados) e sem ausência no dia;
- para cada marcação prevista (entrada, intervalo, retorno, saída; intervalo pré-assinalado: só entrada e saída), se já
  passaram `DELAY` minutos do horário e a pessoa ainda não tem aquela quantidade de batidas no dia, vai UM aviso;
- se a batida continua faltando, o aviso se repete a cada `REPEAT` minutos, até `MAX_SENDS` avisos no total, e para na hora
  em que a batida é feita;
- depois de `WINDOW` minutos sem aviso possível (servidor fora do ar, por exemplo) aquele lembrete é deixado para lá;
- a contagem fica em `punch_reminders` (uma linha por pessoa, dia e marcação) e a troca é atômica: com mais de um processo
  rodando, cada aviso sai uma vez só.
"""
import asyncio
import logging
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import Company, PunchReminder, PushSubscription, Schedule, User
from . import webpush
from .autofill import planned_marks
from .mirror import month_days
from .punching import KIND_LABEL

DELAY = 10  # minutos depois do horário da escala
WINDOW = 50  # até quando ainda vale avisar (minutos depois do DELAY)
REPEAT = 10  # minutos entre um aviso e o seguinte, enquanto a batida não é feita
MAX_SENDS = 3  # avisos por marcação, contando o primeiro
log = logging.getLogger("ponto.reminders")

LABEL = {"entrada": "a entrada", "inicio_intervalo": "a saída para o intervalo", "fim_intervalo": "o retorno do intervalo",
         "saida": "a saída"}


def due(db: Session, company: Company, user: User, now: datetime) -> tuple[str, str] | None:
    """(tipo, HH:MM) do lembrete que vence agora para a pessoa, ou None. `now` em UTC sem fuso."""
    sched = db.get(Schedule, user.schedule_id) if user.schedule_id else None
    if sched is None:
        return None
    local = now.replace(tzinfo=UTC).astimezone(ZoneInfo(company.timezone))
    today = local.date()
    minute = local.hour * 60 + local.minute
    # primeiro o barato: há alguma marcação prevista cuja janela de aviso está aberta agora? (o turno que vira a noite fica de fora)
    open_now = [(i, at, kind) for i, (at, kind) in enumerate(planned_marks(sched, today))
                if at < 24 * 60 and at + DELAY <= minute < at + DELAY + WINDOW]
    if not open_now:
        return None
    day = next((d for d in month_days(db, user, company, today.year, today.month) if d.date == today), None)
    if day is None or not day.working or day.justification:
        return None
    for i, at, kind in open_now:
        if len(day.punches) <= i:
            return kind, f"{at // 60:02d}:{at % 60:02d}"
    return None


def message(kind: str, hhmm: str, day: str, n: int = 1) -> dict:
    """`n`: qual aviso é (1 = o primeiro). A mesma `tag` faz o novo aviso substituir o anterior e tocar de novo (renotify)."""
    title = "Lembrete de ponto" if n == 1 else f"Lembrete de ponto ({n}º aviso)"
    return {"title": title, "body": f"Passou do horário d{LABEL[kind][0]} {LABEL[kind][2:]} ({hhmm}) e a batida não foi "
            "registrada. Toque para bater o ponto.", "url": "/", "tag": f"ponto-{day}-{kind}", "kind": KIND_LABEL[kind]}


def claim(db: Session, user_id: int, day, kind: str, now: datetime) -> int | None:
    """Reserva o próximo aviso: devolve o número dele (1, 2, 3) ou None se não é hora ou outro processo já o reservou."""
    row = db.execute(select(PunchReminder).where(PunchReminder.user_id == user_id, PunchReminder.day == day,
                                                 PunchReminder.kind == kind)).scalars().first()
    if row is None:
        try:
            with db.begin_nested():
                db.add(PunchReminder(user_id=user_id, day=day, kind=kind, sent_at=now, sends=1))
        except IntegrityError:
            return None  # outro processo avisou primeiro
        return 1
    if row.sends >= MAX_SENDS or now < row.sent_at + timedelta(minutes=REPEAT):
        return None
    # troca atômica: só vence quem ainda vê a contagem antiga
    old = row.sends  # o UPDATE em massa também atualiza o objeto em memória: guarde o valor antes
    res = db.execute(update(PunchReminder).where(PunchReminder.id == row.id, PunchReminder.sends == old)
                     .values(sends=old + 1, sent_at=now))
    return old + 1 if res.rowcount == 1 else None


def deliver(db: Session, subs: list[PushSubscription], msg: dict, now: datetime) -> int:
    """Envia para os aparelhos; apaga inscrições que não existem mais. Devolve quantos receberam."""
    sent = 0
    for s in subs:
        r = webpush.send(s.endpoint, s.p256dh, s.auth, msg, contact=s.origin)
        if r.ok:
            s.last_success_at, s.failures = now, 0
            sent += 1
        elif r.gone or s.failures >= 20:
            db.delete(s)
        else:
            s.failures += 1
    return sent


def run_once(db: Session, now: datetime | None = None) -> list[tuple[int, str]]:
    """Uma rodada: envia os lembretes vencidos. Devolve (user_id, tipo) de cada lembrete enviado."""
    now = now or datetime.now(UTC).replace(tzinfo=None)
    out = []
    by_user: dict[int, list[PushSubscription]] = {}
    for s in db.execute(select(PushSubscription)).scalars():
        by_user.setdefault(s.user_id, []).append(s)
    companies: dict[int, Company] = {}
    for user_id, subs in by_user.items():
        user = db.get(User, user_id)
        if not user or not user.active or not user.tracks_time:
            continue
        company = companies.setdefault(user.company_id, db.get(Company, user.company_id))
        hit = due(db, company, user, now)
        if not hit:
            continue
        kind, hhmm = hit
        day = now.replace(tzinfo=UTC).astimezone(ZoneInfo(company.timezone)).date()
        n = claim(db, user.id, day, kind, now)
        if n is None:
            continue  # ainda não é hora do próximo aviso, ou outro processo já avisou
        deliver(db, subs, message(kind, hhmm, day.isoformat(), n), now)
        out.append((user.id, kind))
    db.execute(delete(PunchReminder).where(PunchReminder.sent_at < now - timedelta(days=7)))
    db.commit()
    return out


async def loop(session_factory, every: int = 60) -> None:
    """Roda a cada minuto enquanto a aplicação estiver no ar."""
    while True:
        try:
            await asyncio.to_thread(_tick, session_factory)
        except Exception:  # nunca derruba a aplicação
            log.warning("Falha na rodada de lembretes", exc_info=True)
        await asyncio.sleep(every)


def _tick(session_factory) -> None:
    with session_factory() as db:
        sent = run_once(db)
        if sent:
            log.info("lembretes enviados: %d", len(sent))
