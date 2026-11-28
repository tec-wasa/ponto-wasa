"""Jornada com horário por dia da semana: sexta mais curta, sábado só de manhã, e o reflexo no cálculo, na folha e no AEJ."""
from datetime import date

from app.models import Company, Schedule, User
from app.services import workday
from app.services.aej import contract_code, contract_entries
from app.services.espelho import contract_text
from app.services.folha import plan_periods
from app.services.mirror import month_days
from app.services.punching import has_break, next_kind
from app.services.timecalc import ScheduleRule, compute_month
from tests.test_bank_panel import punches
from tests.test_pdf import local_utc

# Seg a Qui 8h (08:00-12:00 e 13:00-17:00), sexta 7h (08:00-12:00 e 13:00-16:00), sábado 4h sem intervalo: 43 h por semana
BODY = {
    "name": "Comercial 43 h", "weekdays": [0, 1, 2, 3, 4, 5], "daily_minutes": 480, "break_minutes": 60,
    "start_time": "08:00", "break_start": "12:00",
    "day_plans": {"4": {"start_time": "08:00", "daily_minutes": 420, "break_start": "12:00", "break_minutes": 60},
                  "5": {"start_time": "08:00", "daily_minutes": 240, "break_minutes": 0}},
}


def _sched(**kw) -> Schedule:
    s = Schedule(id=7, name="x", weekdays="0,1,2,3,4,5", daily_minutes=480, break_minutes=60, tolerance_minutes=10,
                 start_time="08:00", break_start="12:00", crosses_midnight=False,
                 day_plans={"4": {"start_time": "08:00", "daily_minutes": 420, "break_start": "12:00", "break_minutes": 60},
                            "5": {"start_time": "08:00", "daily_minutes": 240, "break_start": "12:00", "break_minutes": 0}})
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_plans_description_and_week_total():
    s = _sched()
    assert workday.plan(s, 0).text() == "08:00-12:00 e 13:00-17:00"
    assert workday.plan(s, 4).text() == "08:00-12:00 e 13:00-16:00"
    assert workday.plan(s, 5).text() == "08:00-12:00"
    assert workday.plan(s, 6) is None and workday.plan_or_base(s, 6) == workday.base_plan(s)
    assert workday.week_minutes(s) == 43 * 60
    assert workday.describe(s) == "Seg a Qui 08:00-12:00 e 13:00-17:00; Sex 08:00-12:00 e 13:00-16:00; Sáb 08:00-12:00"
    assert not workday.is_uniform(s) and workday.is_uniform(_sched(day_plans=None))
    assert plan_periods(workday.plan(s, 5)) == ["08:00 às 12:00"]
    c = contract_text(s)
    assert c["week_minutes"] == 2580 and c["weekdays"] == "Seg a Sáb" and c["text"].startswith("Seg a Qui")


def test_expected_minutes_follow_the_weekday():
    rule = ScheduleRule(weekdays=(0, 1, 2, 3, 4, 5), daily_minutes=480, daily_by_weekday=workday.daily_by_weekday(_sched()))
    days = {d.date: d for d in compute_month([], rule, "America/Sao_Paulo", 2026, 8, date(2026, 9, 30))}
    assert days[date(2026, 8, 3)].expected == 480  # segunda
    assert days[date(2026, 8, 7)].expected == 420  # sexta
    assert days[date(2026, 8, 8)].expected == 240  # sábado
    assert days[date(2026, 8, 9)].expected == 0 and days[date(2026, 8, 9)].status == "folga"  # domingo


def test_aej_has_one_contract_per_distinct_day():
    s = _sched()
    rows = contract_entries(s)
    assert rows[0] == ["H7", "480", "0800", "1200", "1300", "1700"]
    assert ["H7D4", "420", "0800", "1200", "1300", "1600"] in rows and ["H7D5", "240", "0800", "1200", "", ""] in rows
    assert len(rows) == 3
    assert (contract_code(s, 0), contract_code(s, 4), contract_code(s, 5), contract_code(s, 6)) == ("H7", "H7D4", "H7D5", "H7")


def test_api_validation_and_the_mirror(client, world, db):
    hr = world["hr"]
    bad = {**BODY, "day_plans": {"4": {"start_time": "13:00", "daily_minutes": 480, "break_start": "12:00", "break_minutes": 60}}}
    r = client.post("/schedules", headers=hr, json=bad)
    assert r.status_code == 422 and r.json()["detail"].startswith("Sex:")

    # o dia igual ao padrão e o dia de folga não viram horário próprio
    same = {"start_time": "08:00", "daily_minutes": 480, "break_start": "12:00", "break_minutes": 60}
    r = client.post("/schedules", headers=hr, json={**BODY, "day_plans": {**BODY["day_plans"], "0": same, "6": same}})
    assert r.status_code == 201, r.text
    out = r.json()
    assert set(out["day_plans"]) == {"4", "5"} and out["week_minutes"] == 2580
    sched_id = out["id"]

    emp = world["ids"]["emp"]
    assert client.patch(f"/users/{emp}", headers=world["admin"], json={"schedule_id": sched_id}).status_code == 200
    db.expire_all()
    user = db.get(User, emp)
    user.admitted_at = date(2026, 1, 5)  # admitida antes de agosto: os dias sem marcação contam
    db.commit()
    company = db.get(Company, user.company_id)
    sat, fri = date(2026, 8, 8), date(2026, 8, 7)
    punches(db, emp, sat, [("08:00", "entrada")])
    assert not has_break(db, user, local_utc(sat, "09:00"))  # sábado sem intervalo: depois da entrada vem a saída
    assert next_kind(db, user, local_utc(sat, "09:00")) == "saida"
    assert has_break(db, user, local_utc(fri, "09:00"))
    punches(db, emp, sat, [("12:00", "saida")])
    days = {d.date: d for d in month_days(db, user, company, 2026, 8)}
    assert (days[sat].expected, days[sat].balance, days[sat].status) == (240, 0, "ok")
    assert days[fri].expected == 420 and days[date(2026, 8, 3)].expected == 480

    # sem horário próprio, sexta volta ao padrão
    r = client.patch(f"/schedules/{sched_id}", headers=hr, json={"day_plans": {}})
    assert r.status_code == 200 and r.json()["day_plans"] is None and r.json()["week_minutes"] == 6 * 480

    # tirar o sábado dos dias de trabalho descarta o horário próprio dele
    client.patch(f"/schedules/{sched_id}", headers=hr, json={"day_plans": BODY["day_plans"]})
    r = client.patch(f"/schedules/{sched_id}", headers=hr, json={"weekdays": [0, 1, 2, 3, 4]})
    assert set(r.json()["day_plans"]) == {"4"} and r.json()["week_minutes"] == 4 * 480 + 420
