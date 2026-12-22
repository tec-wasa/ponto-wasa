"""Modal do dia no Tratamento: a gestão informa as marcações que devem valer e o sistema grava só a diferença."""
from datetime import date

from app.models import Adjustment, Company, User
from app.services.mirror import month_days
from tests.test_bank_panel import iso, punches
from tests.test_pendencias_painel import _last_month_weekday

REASON = "Esqueceu de bater o retorno"
SEQ = ["entrada", "inicio_intervalo", "fim_intervalo", "saida"]


def _save(client, headers, uid, day, times, kinds, reason=REASON):
    return client.post("/treatment/day", headers=headers, json={
        "user_id": uid, "date": str(day), "reason": reason, "marks": [{"kind": k, "at": iso(day, t)} for t, k in zip(times, kinds, strict=True)]})


def _day(client, headers, uid, day):
    return next(x for x in client.get(f"/treatment?month={day:%Y-%m}&user_id={uid}", headers=headers).json()["days"] if x["date"] == str(day))


def _valid(d):
    return [m["at"] for m in d["marks"] if not m.get("voided")]


def test_save_day(client, world, db):
    hr, ana = world["hr"], world["ids"]["emp"]
    user = db.get(User, ana)
    user.admitted_at = date(2026, 1, 5)
    db.commit()
    d = _last_month_weekday()
    # bateu entrada, intervalo duas vezes (13:43 duplicado) e o retorno marcado como intervalo
    punches(db, ana, d, [("08:07", "entrada"), ("13:00", "inicio_intervalo"), ("13:43", "inicio_intervalo"), ("19:14", "inicio_intervalo")])
    day = _day(client, hr, ana, d)
    assert [p["time"] for p in day["planned"]] == ["08:00", "12:00", "13:00", "17:00"]

    r = _save(client, hr, ana, d, ["08:07", "13:00", "13:43", "19:14"], SEQ)
    assert r.status_code == 200, r.text
    assert r.json() == {"included": 2, "voided": 2, "undone": 0}  # 13:43 e 19:14 trocam de tipo; 08:07 e 13:00 ficam
    company = db.get(Company, user.company_id)
    res = next(x for x in month_days(db, user, company, d.year, d.month) if x.date == d)
    assert (res.status, res.worked) == ("ok", 10 * 60 + 24)

    # mudar o retorno de uma inclusão: desfaz a inclusão e inclui o novo horário
    r = _save(client, hr, ana, d, ["08:07", "13:00", "14:00", "19:14"], SEQ)
    assert r.json() == {"included": 1, "voided": 0, "undone": 1}
    # salvar igual não grava nada
    assert _save(client, hr, ana, d, ["08:07", "13:00", "14:00", "19:14"], SEQ).json() == {"included": 0, "voided": 0, "undone": 0}
    # apagar o intervalo: o original de 13:00 é desconsiderado, a inclusão das 14:00 é desfeita
    assert _save(client, hr, ana, d, ["08:07", "19:14"], ["entrada", "saida"]).json() == {"included": 0, "voided": 1, "undone": 1}
    assert len(_valid(_day(client, hr, ana, d))) == 2
    hist = [e["text"] for e in _day(client, hr, ana, d)["history"]]
    assert "Desconsiderou o intervalo das 13:00" in hist and any(t.startswith("Desfez a inclusão") for t in hist)
    notes = {e["note"] for e in _day(client, hr, ana, d)["history"]}
    assert REASON in notes


def test_save_day_rules(client, world, db):
    hr, ana = world["hr"], world["ids"]["emp"]
    d = _last_month_weekday()
    assert _save(client, hr, ana, d, ["08:00", "07:00"], ["entrada", "saida"]).status_code == 422  # fora de ordem
    assert _save(client, hr, ana, d, ["08:00", "12:00"], ["entrada", "entrada"]).status_code == 422  # sequência errada
    assert _save(client, hr, ana, d, ["08:00"], ["entrada"], reason="x").status_code == 422
    other = client.post("/treatment/day", headers=hr, json={"user_id": ana, "date": str(d), "reason": REASON,
                                                            "marks": [{"kind": "entrada", "at": iso(date.today(), "08:00")}]})
    assert other.status_code == 422  # outro dia
    assert _save(client, hr, ana, d, ["08:00"], ["entrada"]).status_code == 200  # dia em aberto (só a entrada) é aceito
    # permissões
    assert _save(client, world["emp"], ana, d, ["08:00"], ["entrada"]).status_code == 403
    assert _save(client, world["mgr"], world["ids"]["other"], d, ["08:00"], ["entrada"]).status_code == 403
    assert _save(client, world["adminB"], ana, d, ["08:00"], ["entrada"]).status_code == 404
    # pedido pendente no dia bloqueia
    assert client.post("/adjustments", headers=world["emp"], json={"kind": "incluir", "requested_at": iso(d, "17:00"),
                                                                   "punch_kind": "saida", "reason": "Esqueci de bater"}).status_code == 201
    r = _save(client, hr, ana, d, ["08:00", "17:00"], ["entrada", "saida"])
    assert r.status_code == 409 and "pendente" in r.json()["detail"]
    db.query(Adjustment).filter(Adjustment.status == "pending").delete()
    db.commit()
    assert client.post(f"/closings/{d:%Y-%m}", headers=hr).status_code == 200
    assert _save(client, hr, ana, d, ["08:00", "17:00"], ["entrada", "saida"]).status_code == 409


def test_second_entry_and_exit_in_the_day(client, world, db):
    """Quem voltou a trabalhar depois da saída: o RH inclui a segunda entrada e a segunda saída no modal do dia."""
    hr, ana = world["hr"], world["ids"]["emp"]
    user = db.get(User, ana)
    user.admitted_at = date(2026, 1, 5)
    db.commit()
    d = _last_month_weekday()
    punches(db, ana, d, [("08:00", "entrada"), ("12:00", "inicio_intervalo"), ("13:00", "fim_intervalo"), ("17:00", "saida")])
    six = ["entrada", "inicio_intervalo", "fim_intervalo", "saida", "entrada", "saida"]
    r = _save(client, hr, ana, d, ["08:00", "12:00", "13:00", "17:00", "19:00", "21:00"], six)
    assert r.status_code == 200, r.text
    assert r.json() == {"included": 2, "voided": 0, "undone": 0}
    day = _day(client, hr, ana, d)
    assert len(_valid(day)) == 6
    assert day["worked"] == 8 * 60 + 2 * 60  # 4h + 4h + 2h
    # só a segunda entrada, em aberto, também vale; mas sem saída antes dela, ou três pares, não
    assert _save(client, hr, ana, d, ["08:00", "12:00", "13:00", "17:00", "19:00"], six[:5]).status_code == 200
    assert _save(client, hr, ana, d, ["08:00", "17:00", "18:00", "19:00"], ["entrada", "saida", "saida", "entrada"]).status_code == 422
    assert _save(client, hr, ana, d, ["08:00", "12:00", "13:00", "17:00", "18:00", "19:00", "20:00", "21:00"],
                 [*six[:4], "entrada", "saida", "entrada", "saida"]).status_code == 422
