"""Tratamento: o histórico de cada dia (quem incluiu, desconsiderou, desfez, aprovou, justificou ou resolveu, e quando)."""
from datetime import date, timedelta

from app.models import Punch, User
from tests.test_bank_panel import iso, punches
from tests.test_pendencias_painel import _last_month_weekday


def _day(client, headers, uid, d):
    data = client.get(f"/treatment?month={d:%Y-%m}&user_id={uid}", headers=headers).json()
    return next(x for x in data["days"] if x["date"] == d.isoformat())


def test_day_history(client, world, db):
    hr, ana = world["hr"], world["ids"]["emp"]
    user = db.get(User, ana)
    user.admitted_at = date(2026, 1, 5)
    db.commit()
    d = _last_month_weekday()
    punches(db, ana, d, [("08:00", "entrada"), ("17:00", "saida"), ("17:01", "saida")])
    dup = db.query(Punch).filter(Punch.user_id == ana).order_by(Punch.occurred_at.desc()).first()
    assert _day(client, hr, ana, d)["history"] == []

    # a gestão desconsidera a batida duplicada e depois desfaz
    adj = client.post("/adjustments", headers=hr, json={"kind": "desconsiderar", "user_id": ana, "target_punch_id": dup.id,
                                                       "reason": "Batida duplicada"}).json()
    assert client.post(f"/adjustments/{adj['id']}/revoke", headers=hr).status_code == 200
    # a pessoa pede a inclusão do intervalo e o RH aprova
    req = client.post("/adjustments", headers=world["emp"], json={"kind": "incluir", "requested_at": iso(d, "12:00"),
                                                                  "punch_kind": "inicio_intervalo", "reason": "Esqueci de bater"}).json()
    assert client.post(f"/adjustments/{req['id']}/decision", headers=hr, json={"approve": True, "note": "Confirmado com o gestor"}).status_code == 200
    # abono parcial lançado pelo RH
    assert client.post("/absences", headers=hr, json={"kind": "abono", "user_id": ana, "start_date": str(d), "end_date": str(d),
                                                      "minutes": 60, "reason": "Consulta"}).status_code == 201

    h = _day(client, hr, ana, d)["history"]
    assert [e["text"] for e in h] == [
        "Desconsiderou a saída das 17:01",
        "Desfez a desconsideração da saída das 17:01",
        "Pediu a inclusão do intervalo das 12:00",
        "Aprovou o pedido: a inclusão do intervalo das 12:00",
        "Lançou abono de 1h00",
    ]
    assert [e["by"] for e in h] == ["Rita RH", "Rita RH", "Ana Colab", "Rita RH", "Rita RH"]
    assert [e["note"] for e in h] == ["Batida duplicada", None, "Esqueci de bater", "Confirmado com o gestor", None]
    assert all(e["at"] for e in h)
    # o motivo da ausência (pode ser dado de saúde) não aparece
    assert "Consulta" not in str(h)
    # outro dia não mostra nada disso
    other = d - timedelta(days=1) if d.day > 1 else d + timedelta(days=1)
    assert all("17:01" not in e["text"] for e in _day(client, hr, ana, other)["history"])


def test_day_history_inconsistency(client, world, db):
    hr, ana = world["hr"], world["ids"]["emp"]
    user = db.get(User, ana)
    user.admitted_at = date(2026, 1, 5)
    db.commit()
    d = _last_month_weekday()
    month = f"{d:%Y-%m}"
    item = next(i for i in client.get(f"/inconsistencies?start={month}-01&end={d}", headers=hr).json()["items"]
                if i["user_id"] == ana and i["date"] == str(d))
    body = {"user_id": ana, "date": item["date"], "kind": item["kind"]}
    assert client.post("/inconsistencies/resolve", headers=hr, json={**body, "note": "Combinado"}).status_code == 201
    assert client.post("/inconsistencies/reopen", headers=hr, json=body).status_code == 204
    h = _day(client, hr, ana, d)["history"]
    assert [(e["text"], e["note"]) for e in h] == [("Marcou como resolvida: falta", "Combinado"), ("Reabriu a inconsistência: falta", None)]
    # o gestor da Ana também vê
    assert len(_day(client, world["mgr"], ana, d)["history"]) == 2


def test_day_history_import(client, world, db, monkeypatch):
    from tests.test_punch_import import NOW, cpf, send
    monkeypatch.setattr("app.routers.imports._now", lambda: NOW)
    hr, ana = world["hr"], world["ids"]["emp"]
    d = date(2026, 11, 3)
    batch = send(client, hr, f"nome;cpf;data;batida_1;batida_2\nAna;{cpf(db, ana)};03/11/2026;08:00;17:00\n", dry=False).json()["batch"]
    h = _day(client, hr, ana, d)["history"]
    assert [(e["text"], e["by"], e["note"]) for e in h] == [
        ("Incluiu a entrada das 08:00 (importação)", "Rita RH", batch), ("Incluiu a saída das 17:00 (importação)", "Rita RH", batch)]
    assert client.post(f"/imports/punches/{batch}/undo", headers=hr).status_code == 200
    h = _day(client, hr, ana, d)["history"]
    assert [e["text"] for e in h][2:] == ["Desfez a importação da entrada das 08:00", "Desfez a importação da saída das 17:00"]
