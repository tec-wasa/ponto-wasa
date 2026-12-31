"""Cadastro de motivos de ausência: flags (abona, colaborador pede, parcial, dado de saúde, ativo) e o efeito no cálculo."""
from dataclasses import replace
from datetime import date

from app.models import Company, User
from app.services.mirror import month_days
from app.services.payroll import lost_dsr, person_events
from tests.test_pendencias_painel import _last_month_weekday


def _setup(db, uid):
    user = db.get(User, uid)
    user.admitted_at = date(2026, 1, 5)
    db.commit()
    return user


def _absence(client, headers, uid, d, kind, minutes=None):
    return client.post("/absences", headers=headers, json={"kind": kind, "user_id": uid, "start_date": str(d), "end_date": str(d),
                                                           "minutes": minutes, "reason": "Conforme combinado"})


def test_catalog_and_permissions(client, world):
    codes = [r["code"] for r in client.get("/absence-reasons", headers=world["emp"]).json()]
    assert codes == ["atestado_medico", "abono", "ferias", "licenca", "afastamento_inss", "folga_banco"]
    body = {"label": "Day off", "paid": True}
    assert client.post("/absence-reasons", headers=world["mgr"], json=body).status_code == 403
    r = client.post("/absence-reasons", headers=world["hr"], json=body)
    assert r.status_code == 201 and r.json()["code"].startswith("motivo_") and not r.json()["builtin"]
    assert client.post("/absence-reasons", headers=world["hr"], json={"label": "day  OFF"}).status_code == 409
    # outra empresa não vê
    assert "Day off" not in [r["label"] for r in client.get("/absence-reasons", headers=world["adminB"]).json()]


def test_unpaid_reason_keeps_the_hours_due(client, world, db):
    hr, ana = world["hr"], world["ids"]["emp"]
    user = _setup(db, ana)
    code = client.post("/absence-reasons", headers=hr, json={"label": "Falta justificada não abonada", "paid": False,
                                                             "absenteeism": True}).json()["code"]
    paid = client.post("/absence-reasons", headers=hr, json={"label": "Day off"}).json()["code"]
    d = _last_month_weekday()
    other = date(d.year, d.month, d.day - 1) if d.weekday() > 0 else date(d.year, d.month, d.day - 3)
    assert _absence(client, hr, ana, d, code).status_code == 201
    assert _absence(client, hr, ana, other, paid).status_code == 201

    days = {x.date: x for x in month_days(db, user, db.get(Company, user.company_id), d.year, d.month)}
    assert (days[d].status, days[d].justification, days[d].balance, days[d].unpaid) == ("justificada", "Falta justificada não abonada", -480, True)
    assert (days[other].status, days[other].balance) == ("justificada", 0)
    pe = person_events(user, db.get(Company, user.company_id), list(days.values()))
    assert d in pe.falta_dates and other not in pe.falta_dates
    # justificada sem abono não tira o DSR (só a falta sem justificativa tira)
    others_ok = [replace(x, status="ok") if x.status == "falta" else x for x in days.values()]
    assert lost_dsr(others_ok) == [] and person_events(user, db.get(Company, user.company_id), others_ok).falta_dates == [d]
    # não é inconsistência de falta
    month = f"{d:%Y-%m}"
    items = client.get(f"/inconsistencies?start={month}-01&end={d}", headers=hr).json()["items"]
    assert not any(i["user_id"] == ana and i["date"] == str(d) and i["kind"] == "falta" for i in items)
    # a lista mostra o motivo e que não abona
    a = next(x for x in client.get("/absences", headers=hr).json() if x["kind"] == code)
    assert (a["kind_label"], a["paid"]) == ("Falta justificada não abonada", False)


def test_flags_control_who_asks_partial_and_privacy(client, world, db):
    hr, emp, ana = world["hr"], world["emp"], world["ids"]["emp"]
    _setup(db, ana)
    d = _last_month_weekday()
    # só o RH lança motivo sem a flag "colaborador pede"
    code = client.post("/absence-reasons", headers=hr, json={"label": "Atestado de acompanhamento", "sensitive": True}).json()["code"]
    mine = {"kind": code, "start_date": str(d), "end_date": str(d), "reason": "Levei meu filho"}
    assert client.post("/absences", headers=emp, json=mine).status_code == 403
    assert client.patch(f"/absence-reasons/{code}", headers=hr, json={"employee": True, "partial": True}).status_code == 200
    r = client.post("/absences", headers=emp, json={**mine, "minutes": 120})
    assert r.status_code == 201
    # dado de saúde: o gestor vê o fato, não o motivo
    seen = next(x for x in client.get("/absences", headers=world["mgr"]).json() if x["id"] == r.json()["id"])
    assert seen["restricted"] and seen["reason"] is None

    # sem a flag "parcial", não aceita horas
    assert client.patch(f"/absence-reasons/{code}", headers=hr, json={"partial": False}).status_code == 200
    assert _absence(client, hr, ana, d, code, minutes=60).status_code == 422

    # desativado: some das opções novas, mas a ausência antiga continua com o nome
    assert client.patch(f"/absence-reasons/{code}", headers=hr, json={"active": False}).json()["active"] is False
    assert _absence(client, hr, ana, d, code).status_code == 422
    assert next(x for x in client.get("/absences", headers=hr).json() if x["id"] == r.json()["id"])["kind_label"] == "Atestado de acompanhamento"

    # motivo do sistema: renomeia e muda o que a lei deixa; abono pode deixar de ser pedido pelo colaborador
    assert client.patch("/absence-reasons/atestado_medico", headers=hr, json={"sensitive": False}).status_code == 422
    assert client.patch("/absence-reasons/ferias", headers=hr, json={"paid": False}).status_code == 422
    assert client.patch("/absence-reasons/abono", headers=hr, json={"label": "Abono de horas", "employee": False}).json()["label"] == "Abono de horas"
    assert client.post("/absences", headers=emp, json={**mine, "kind": "abono"}).status_code == 403
    assert client.patch("/absence-reasons/licenca", headers=hr, json={"paid": False}).json()["paid"] is False  # licença não remunerada


def test_paid_flag_is_frozen_once_used_in_a_closed_month(client, world, db):
    hr, ana = world["hr"], world["ids"]["emp"]
    _setup(db, ana)
    d = _last_month_weekday()
    code = client.post("/absence-reasons", headers=hr, json={"label": "Day off"}).json()["code"]
    assert _absence(client, hr, ana, d, code).status_code == 201
    assert client.post(f"/closings/{d:%Y-%m}", headers=hr).status_code == 200
    r = client.patch(f"/absence-reasons/{code}", headers=hr, json={"paid": False})
    assert r.status_code == 409 and "mês fechado" in r.json()["detail"]
    assert client.patch(f"/absence-reasons/{code}", headers=hr, json={"label": "Folga de aniversário"}).status_code == 200
