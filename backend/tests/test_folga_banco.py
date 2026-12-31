"""Folga do banco de horas: o dia fica justificado (sem falta) e as horas da jornada saem do banco, se o saldo cobre."""
from datetime import timedelta

import pytest

from app.config import settings
from tests.test_absences import day_of
from tests.test_bank_panel import AUG, bank, entry  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def test_mode(monkeypatch):
    monkeypatch.setattr(settings, "allow_missing_inpi", True)


def _folga(client, headers, uid, start, end=None, **extra):
    body = {"kind": "folga_banco", "start_date": str(start), "end_date": str(end or start), "reason": "Folga combinada", "user_id": uid, **extra}
    return client.post("/absences", headers=headers, json=body)


def test_bank_day_off_is_not_an_absence_and_comes_out_of_the_bank(client, world, bank):  # noqa: F811
    hr, emp = world["hr"], world["emp"]
    assert entry(client, hr, bank, "credito", 600, AUG[10]).status_code == 201  # saldo: 30 + 600 = 630 min
    assert day_of(client, emp, AUG[6])[0]["status"] == "falta"  # quinta: falta

    r = _folga(client, hr, bank, AUG[6])
    assert r.status_code == 201 and r.json()["status"] == "approved" and r.json()["kind_label"] == "Folga do banco de horas"
    day, totals = day_of(client, emp, AUG[6])
    assert day["status"] == "justificada" and day["justification"] == "Folga do banco de horas"
    assert day["balance"] == -480  # a jornada do dia sai do saldo
    s = client.get("/hour-bank", headers=emp).json()
    assert s["balance"] == 630 - 480
    stmt = client.get("/hour-bank/statement?start=2026-08-01&end=2026-08-31", headers=emp).json()
    assert ("2026-08-06", -480) in [(l["date"], l["minutes"]) for l in stmt["lines"]]
    assert totals["absences"] == day_of(client, emp, AUG[7])[1]["absences"]  # a quinta deixou de contar como falta


def test_bank_day_off_is_not_a_payroll_absence(client, world, bank, db):  # noqa: F811
    from app.models import Company, User
    from app.services.mirror import month_days

    hr = world["hr"]
    assert entry(client, hr, bank, "credito", 600, AUG[10]).status_code == 201
    user = db.get(User, bank)
    company = db.get(Company, user.company_id)
    assert AUG[6] in [d.date for d in month_days(db, user, company, 2026, 8) if d.status == "falta"]
    assert _folga(client, hr, bank, AUG[6]).status_code == 201
    days = month_days(db, user, company, 2026, 8)
    folga = next(d for d in days if d.date == AUG[6])
    assert folga.status == "justificada" and folga.bank_off and not folga.unpaid  # a folha só desconta falta e justificada sem abono


def test_bank_day_off_needs_balance_and_a_bank(client, world, bank):  # noqa: F811
    hr, emp = world["hr"], world["emp"]
    # saldo de 30 min: não cobre 8 h
    r = _folga(client, hr, bank, AUG[6])
    assert r.status_code == 422 and "não cobre" in r.json()["detail"]
    assert day_of(client, emp, AUG[6])[0]["status"] == "falta"
    assert entry(client, hr, bank, "credito", 480 * 2, AUG[10]).status_code == 201  # 30 + 960 = 990: cobre duas folgas
    assert _folga(client, hr, bank, AUG[6]).status_code == 201
    assert _folga(client, hr, bank, AUG[7]).status_code == 201
    # sem o dia de trabalho previsto (fim de semana)
    assert _folga(client, hr, bank, AUG[8], AUG[9]).status_code == 422
    # quem não usa banco
    assert _folga(client, hr, world["ids"]["other"], AUG[6]).status_code == 422
    # não se lança em lote
    batch = client.post("/absences/batch", headers=hr, json={
        "kind": "folga_banco", "start_date": str(AUG[6]), "end_date": str(AUG[6]), "reason": "Ponte", "user_ids": [bank]})
    assert batch.status_code == 422


def test_employee_requests_bank_day_off_and_balance_is_checked_again_on_approval(client, world, bank):  # noqa: F811
    hr, emp = world["hr"], world["emp"]
    assert entry(client, hr, bank, "credito", 480, AUG[10]).status_code == 201  # 30 + 480 = 510: cobre uma folga
    future = AUG[10] + timedelta(days=400)
    while future.weekday() > 4:
        future += timedelta(days=1)
    mine = client.post("/absences", headers=emp, json={
        "kind": "folga_banco", "start_date": str(future), "end_date": str(future), "reason": "Folga do banco"})
    assert mine.status_code == 201 and mine.json()["status"] == "pending"
    # um segundo pedido já não cabe: o primeiro compromete o saldo
    other_day = future + timedelta(days=1)
    while other_day.weekday() > 4:
        other_day += timedelta(days=1)
    second = client.post("/absences", headers=emp, json={
        "kind": "folga_banco", "start_date": str(other_day), "end_date": str(other_day), "reason": "Outra folga"})
    assert second.status_code == 422 and "já descontando" in second.json()["detail"]
    # o RH tira o crédito: ao aprovar, o saldo já não cobre
    assert entry(client, hr, bank, "compensacao", 400, AUG[11], "Folga compensatória de 12/08").status_code == 201
    ok = client.post(f"/absences/{mine.json()['id']}/decision", headers=hr, json={"approve": True, "note": "ok"})
    assert ok.status_code == 409 and "não cobre" in ok.json()["detail"]
