"""Escala cíclica (12x36): dias pelo ciclo, feriado compensado, plantão noturno, horas extras, DSR e intervalo indenizado."""
from dataclasses import replace
from datetime import date, datetime, timedelta

from app.models import Company, Schedule, User
from app.services import overtime, payroll, workday
from app.services.espelho import contract_text
from app.services.folha import build_folha
from app.services.inconsistencies import detect
from app.services.timecalc import ScheduleRule, compute_month

TZ = "America/Sao_Paulo"
TODAY = date(2026, 9, 30)
START = date(2026, 8, 3)  # segunda, primeiro plantão
RULE = ScheduleRule(weekdays=tuple(range(7)), daily_minutes=720, cycle=(1, 1, START), holidays_worked=True, break_indemnified=True)


def utc(d: date, h: int, m: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day) + timedelta(hours=h + 3, minutes=m)


def test_days_follow_the_cycle():
    assert [RULE.works(START + timedelta(days=i)) for i in range(-2, 5)] == [True, False, True, False, True, False, True]
    days = {d.date: d for d in compute_month([], RULE, TZ, 2026, 8, TODAY)}
    assert days[date(2026, 8, 9)].expected == 720 and days[date(2026, 8, 9)].status == "falta"  # domingo de plantão
    assert days[date(2026, 8, 4)].expected == 0 and days[date(2026, 8, 4)].status == "folga"  # terça de folga


def test_holiday_on_a_shift_is_a_normal_day_when_compensated():
    holidays = {date(2026, 8, 5): "Feriado teste"}  # quarta de plantão
    on = {d.date: d for d in compute_month([], RULE, TZ, 2026, 8, TODAY, holidays=holidays)}
    assert (on[date(2026, 8, 5)].expected, on[date(2026, 8, 5)].status) == (720, "falta")
    off_rule = ScheduleRule(weekdays=tuple(range(7)), daily_minutes=720, cycle=(1, 1, START))
    off = {d.date: d for d in compute_month([], off_rule, TZ, 2026, 8, TODAY, holidays=holidays)}
    assert (off[date(2026, 8, 5)].expected, off[date(2026, 8, 5)].status) == (0, "feriado")


def test_night_shift_overtime_dsr_and_indemnified_break():
    # 12x36: a prorrogação noturna é considerada compensada (CLT art. 59-A, parágrafo único), então fica desligada
    rule = ScheduleRule(weekdays=tuple(range(7)), daily_minutes=720, crosses_midnight=True, cycle=(1, 1, START),
                        holidays_worked=True, break_indemnified=True, night_extension=False)
    sun, mon = date(2026, 8, 9), date(2026, 8, 10)  # domingo de plantão; segunda de folga
    punches = [(utc(sun, 19), "entrada"), (utc(mon, 8), "saida"),  # 13 h: 1 h extra
               (utc(mon, 19), "entrada"), (utc(mon, 23), "saida")]  # 4 h na folga
    days = {d.date: d for d in compute_month(punches, rule, TZ, 2026, 8, TODAY)}
    assert (days[sun].worked, days[sun].balance, days[sun].night_minutes) == (780, 60, 420)
    # com a convenção exigindo a prorrogação: das 5h às 8h também é noturno (Súmula 60, II)
    ext = {d.date: d for d in compute_month(punches, replace(rule, night_extension=True), TZ, 2026, 8, TODAY)}
    assert (ext[sun].night_extended, ext[sun].night_minutes) == (180, 600)
    assert overtime.day_type(days[sun]) == "util"  # domingo de plantão é dia normal da escala
    assert overtime.day_type(days[mon]) == "domingo"  # folga trabalhada é descanso
    ot = overtime.compute(list(days.values()), overtime.DEFAULT_RULE)
    assert ot.by_type == {"util": 60, "domingo": 240}
    assert payroll.lost_dsr(list(days.values())) == []  # o descanso já está na escala
    kinds = {f.kind for f in detect(list(days.values()), date(2026, 8, 1), date(2026, 8, 31), TODAY) if f.day in (sun, mon)}
    assert "sem_intervalo" not in kinds and "intervalo" not in kinds


def test_api_create_and_back_to_weekly(client, world, db):
    hr = world["hr"]
    body = {"name": "Plantão 12x36 A", "daily_minutes": 720, "break_minutes": 0, "start_time": "07:00", "break_start": "12:00",
            "cycle": {"work": 1, "off": 1, "start": "2026-08-03"}}
    r = client.post("/schedules", headers=hr, json=body)
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["cycle_label"] == "12x36" and s["weekdays"] == "0,1,2,3,4,5,6" and s["week_minutes"] == 42 * 60
    assert s["cycle"] == {"work": 1, "off": 1, "start": "2026-08-03", "holidays_worked": True, "night_extension": False}

    sched = db.get(Schedule, s["id"])
    assert workday.describe_cycle(sched) == "07:00-19:00 (escala 12x36: um dia de trabalho e um dia de folga, a partir de 03/08/2026)"
    assert contract_text(sched)["weekdays"] == "escala 12x36: um dia de trabalho e um dia de folga, a partir de 03/08/2026"

    emp = world["ids"]["emp"]
    assert client.patch(f"/users/{emp}", headers=world["admin"], json={"schedule_id": s["id"]}).status_code == 200
    db.expire_all()
    user = db.get(User, emp)
    user.admitted_at = date(2026, 1, 5)
    db.commit()
    f = build_folha(db, db.get(Company, user.company_id), user, 2026, 8)
    assert f["schedule"] == [("Escala 12x36", ["07:00 às 19:00"], "12:00")]
    assert next(r for r in f["rows"] if r["date"] == date(2026, 8, 4))["expected"] == 0  # folga
    assert next(r for r in f["rows"] if r["date"] == date(2026, 8, 5))["expected"] == 720

    # 6x1 com outro início; e de volta à jornada semanal (exige os dias)
    r = client.patch(f"/schedules/{s['id']}", headers=hr, json={"cycle": {"work": 6, "off": 1, "start": "2026-08-01"}, "daily_minutes": 440})
    assert r.status_code == 200 and r.json()["cycle_label"] == "6x1"
    assert client.patch(f"/schedules/{s['id']}", headers=hr, json={"cycle": None}).status_code == 422
    r = client.patch(f"/schedules/{s['id']}", headers=hr, json={"cycle": None, "weekdays": [0, 1, 2, 3, 4], "daily_minutes": 480})
    assert r.status_code == 200 and r.json()["cycle"] is None and r.json()["weekdays"] == "0,1,2,3,4"
    assert client.post("/schedules", headers=hr, json={**body, "cycle": {"work": 0, "off": 1, "start": "2026-08-03"}}).status_code == 422


def test_night_extension_follows_the_schedule(client, world, db):
    """Súmula 60 vale por padrão; na 12x36 fica desligada (art. 59-A), salvo se a escala pedir; em 6x1 vale."""
    body = {"name": "Noite 12x36", "daily_minutes": 720, "break_minutes": 0, "start_time": "19:00", "break_start": "00:00",
            "crosses_midnight": True, "cycle": {"work": 1, "off": 1, "start": "2026-08-03"}}
    sid = client.post("/schedules", headers=world["hr"], json=body).json()["id"]
    assert workday.night_extension(db.get(Schedule, sid)) is False
    client.patch(f"/schedules/{sid}", headers=world["hr"], json={"cycle": {**body["cycle"], "night_extension": True}})
    db.expire_all()
    assert workday.night_extension(db.get(Schedule, sid)) is True
    client.patch(f"/schedules/{sid}", headers=world["hr"], json={"cycle": {"work": 6, "off": 1, "start": "2026-08-03"}, "daily_minutes": 440})
    db.expire_all()
    assert workday.night_extension(db.get(Schedule, sid)) is True  # 6x1 não é o regime do art. 59-A
