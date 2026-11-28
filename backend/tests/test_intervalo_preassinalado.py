"""Intervalo pré-assinalado (CLT art. 74, § 2º): a pessoa bate só entrada e saída e o intervalo da jornada é descontado."""
from dataclasses import replace
from datetime import date, datetime, timedelta

from app.models import Company, Schedule, User
from app.services.espelho import contract_text
from app.services.inconsistencies import detect
from app.services.mirror import month_days
from app.services.punching import has_break, next_kind
from app.services.timecalc import ScheduleRule, compute_month
from tests.test_bank_panel import punches
from tests.test_pdf import local_utc

TZ = "America/Sao_Paulo"
TODAY = date(2026, 9, 30)
MON = date(2026, 8, 3)
RULE = ScheduleRule(preassigned_breaks={wd: ("12:00", 60) for wd in range(5)})


def utc(d: date, h: int, m: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day) + timedelta(hours=h + 3, minutes=m)


def _day(punch_list, rule=RULE, d=MON):
    return next(x for x in compute_month(punch_list, rule, TZ, 2026, 8, TODAY) if x.date == d)


def test_break_is_deducted_from_a_single_pair():
    d = _day([(utc(MON, 8), "entrada"), (utc(MON, 17), "saida")])
    assert (d.worked, d.break_minutes, d.balance, d.longest_stretch) == (480, 60, 0, 240)
    # sem o pré-assinalado, as mesmas batidas dão 9 h e 1 h a mais
    assert _day([(utc(MON, 8), "entrada"), (utc(MON, 17), "saida")], ScheduleRule()).worked == 540
    # não há inconsistência de intervalo: o intervalo previsto conta
    found = detect([d], MON, MON, TODAY)
    assert not any(f.kind in ("intervalo", "sem_intervalo") for f in found)


def test_no_deduction_when_the_day_does_not_cover_the_break_or_it_was_punched():
    assert _day([(utc(MON, 8), "entrada"), (utc(MON, 11, 30), "saida")]).worked == 210  # saiu antes do intervalo
    four = [(utc(MON, 8), "entrada"), (utc(MON, 12), "saida"), (utc(MON, 12, 30), "entrada"), (utc(MON, 17), "saida")]
    d = _day(four)  # bateu o intervalo mesmo assim: vale o que foi batido
    assert (d.worked, d.break_minutes) == (510, 30)


def test_night_shift_with_the_break_after_midnight():
    rule = replace(RULE, crosses_midnight=True, preassigned_breaks={wd: ("02:00", 60) for wd in range(7)})
    d = _day([(utc(MON, 22), "entrada"), (utc(MON + timedelta(days=1), 7), "saida")], rule)
    assert (d.worked, d.break_minutes) == (480, 60)


def test_schedule_option_punch_sequence_and_mirror(client, world, db):
    hr = world["hr"]
    r = client.post("/schedules", headers=hr, json={"name": "Comercial pré-assinalado", "break_preassigned": True})
    assert r.status_code == 201 and r.json()["break_preassigned"] is True
    sid = r.json()["id"]
    emp = world["ids"]["emp"]
    assert client.patch(f"/users/{emp}", headers=world["admin"], json={"schedule_id": sid}).status_code == 200
    db.expire_all()
    user = db.get(User, emp)
    user.admitted_at = date(2026, 1, 5)
    db.commit()

    assert has_break(db, user) is False
    punches(db, emp, MON, [("08:00", "entrada")])
    assert next_kind(db, user, local_utc(MON, "10:00")) == "saida"  # depois da entrada vem a saída
    punches(db, emp, MON, [("17:00", "saida")])
    d = next(x for x in month_days(db, user, db.get(Company, user.company_id), 2026, 8) if x.date == MON)
    assert (d.worked, d.balance, d.status) == (480, 0, "ok")
    assert contract_text(db.get(Schedule, sid))["text"].endswith("(intervalo pré-assinalado, CLT art. 74, § 2º)")

    # desligar volta a pedir o intervalo
    assert client.patch(f"/schedules/{sid}", headers=hr, json={"break_preassigned": False}).json()["break_preassigned"] is False
    db.expire_all()
    assert has_break(db, db.get(User, emp)) is True
