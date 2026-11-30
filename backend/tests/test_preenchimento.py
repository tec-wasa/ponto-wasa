"""Preenchimento automático pelo horário da escala (Gestão > Tratamento)."""
from datetime import date, timedelta

from app.models import Adjustment, Company, Schedule, User
from app.services.autofill import planned_marks
from app.services.mirror import month_days
from tests.test_bank_panel import iso, punches
from tests.test_pendencias_painel import _last_month_weekday

REASON = "Trabalho externo no cliente"


def _prev_weekday(d: date) -> date:
    d -= timedelta(days=1)
    while d.weekday() > 4:
        d -= timedelta(days=1)
    return d


def _fill(client, headers, uid, dates, dry=True):
    return client.post("/treatment/fill", headers=headers, json={"user_id": uid, "dates": [str(x) for x in dates], "reason": REASON,
                                                                 "dry_run": dry})


def test_planned_marks():
    base = dict(start_time="08:00", daily_minutes=480, break_start="12:00", break_minutes=60, weekdays="0,1,2,3,4",
                day_plans=None, cycle=None, crosses_midnight=False, break_preassigned=False)
    mon = date(2026, 8, 3)
    assert planned_marks(Schedule(**base), mon) == [(480, "entrada"), (720, "inicio_intervalo"), (780, "fim_intervalo"), (1020, "saida")]
    assert planned_marks(Schedule(**{**base, "break_preassigned": True}), mon) == [(480, "entrada"), (1020, "saida")]
    assert planned_marks(Schedule(**{**base, "break_minutes": 0, "daily_minutes": 360}), mon) == [(480, "entrada"), (840, "saida")]
    night = Schedule(**{**base, "start_time": "22:00", "break_start": "02:00", "crosses_midnight": True})
    assert planned_marks(night, mon) == [(1320, "entrada"), (1560, "inicio_intervalo"), (1620, "fim_intervalo"), (1860, "saida")]


def test_fill_days(client, world, db):
    hr, ana = world["hr"], world["ids"]["emp"]
    user = db.get(User, ana)
    user.admitted_at = date(2026, 1, 5)
    db.commit()
    d1 = _last_month_weekday()
    d2 = _prev_weekday(d1)
    d3 = _prev_weekday(d2)
    d4 = _prev_weekday(d3)
    sat = next(d1 - timedelta(days=i) for i in range(1, 8) if (d1 - timedelta(days=i)).weekday() == 5)
    punches(db, ana, d2, [("08:10", "entrada")])  # esqueceu o resto
    punches(db, ana, d3, [("13:30", "entrada")])  # chegou à tarde: não bate com a escala
    assert client.post("/adjustments", headers=world["emp"], json={"kind": "incluir", "requested_at": iso(d4, "08:00"),
                                                                   "punch_kind": "entrada", "reason": "Esqueci de bater"}).status_code == 201
    today = date.today()

    r = _fill(client, hr, ana, [d1, d2, d3, d4, sat, today])
    assert r.status_code == 200, r.text
    days = {x["date"]: x for x in r.json()["days"]}
    assert [m["time"] for m in days[str(d1)]["marks"]] == ["08:00", "12:00", "13:00", "17:00"]
    assert [(m["kind"], m["time"]) for m in days[str(d2)]["marks"]] == [("inicio_intervalo", "12:00"), ("fim_intervalo", "13:00"), ("saida", "17:00")]
    assert "complete à mão" in days[str(d3)]["skipped"]
    assert "pedido pendente" in days[str(d4)]["skipped"]
    assert days[str(sat)]["skipped"] == "Não é dia de trabalho pela escala"
    assert days[str(today)]["skipped"] == "Só dias que já passaram"
    assert db.query(Adjustment).filter(Adjustment.status == "approved").count() == 0  # conferência não grava

    r = _fill(client, hr, ana, [d1, d2], dry=False)
    assert r.json()["created"] == 7
    company = db.get(Company, user.company_id)
    by_day = {x.date: x for x in month_days(db, user, company, d1.year, d1.month)}
    assert (by_day[d1].status, by_day[d1].worked) == ("ok", 480)
    assert (by_day[d2].status, by_day[d2].worked) == ("ok", 470)  # a entrada das 08:10 ficou
    hist = next(x for x in client.get(f"/treatment?month={d1:%Y-%m}&user_id={ana}", headers=hr).json()["days"] if x["date"] == str(d1))["history"]
    assert [(e["text"], e["note"], e["by"]) for e in hist][0] == ("Incluiu a entrada das 08:00", REASON, "Rita RH")

    # de novo: já está completo
    assert _fill(client, hr, ana, [d1]).json()["days"][0]["skipped"] == "O dia já está completo"
    # mês fechado não aceita
    client.post(f"/adjustments/{db.query(Adjustment).filter(Adjustment.status == 'pending').one().id}/decision", headers=hr,
                json={"approve": False, "note": "Já preenchido"})
    assert client.post(f"/closings/{d1:%Y-%m}", headers=hr).status_code == 200
    assert _fill(client, hr, ana, [d3]).json()["days"][0]["skipped"] == "Mês fechado"


def test_permissions(client, world):
    ana, beto = world["ids"]["emp"], world["ids"]["other"]
    d = _last_month_weekday()
    assert _fill(client, world["emp"], ana, [d]).status_code == 403
    assert _fill(client, world["mgr"], ana, [d]).status_code == 200  # gestor da Ana
    assert _fill(client, world["mgr"], beto, [d]).status_code == 403  # fora da equipe
    assert _fill(client, world["adminB"], ana, [d]).status_code == 404  # outra empresa
    assert client.post("/treatment/fill", headers=world["hr"], json={"user_id": ana, "dates": [str(d)], "reason": "x"}).status_code == 422
