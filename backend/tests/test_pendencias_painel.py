"""Painel do mês: o que falta para fechar (ajustes e ausências do mês, dias sem saída, inconsistências, assinaturas)."""
from datetime import date, datetime, timedelta

from app.models import User


def _last_month_weekday() -> date:
    d = date.today().replace(day=1) - timedelta(days=1)  # último dia do mês passado
    while d.weekday() > 4:
        d -= timedelta(days=1)
    return d


def test_closing_checklist(client, world, db):
    hr, emp = world["hr"], world["emp"]
    ana = world["ids"]["emp"]
    user = db.get(User, ana)
    user.admitted_at = date(2026, 1, 5)
    db.commit()
    d = _last_month_weekday()
    month = f"{d:%Y-%m}"

    # pendências do mês passado (contam) e de hoje (não contam para o mês passado)
    assert client.post("/absences", headers=emp, json={"kind": "abono", "start_date": str(d), "end_date": str(d),
                                                       "reason": "Consulta"}).status_code == 201
    when = datetime(d.year, d.month, d.day, 11)  # 08:00 local
    assert client.post("/adjustments", headers=emp, json={"kind": "incluir", "requested_at": when.isoformat(),
                                                           "punch_kind": "entrada", "reason": "Esqueci de bater"}).status_code == 201
    assert client.post("/adjustments", headers=emp, json={"kind": "incluir", "requested_at": datetime.utcnow().isoformat(),
                                                           "punch_kind": "entrada", "reason": "Esqueci de bater"}).status_code == 201

    c = client.get(f"/dashboard/month?month={month}", headers=hr).json()["closing"]
    assert c["blocking"] == {"adjustments": 1, "absences": 1}
    assert c["attention"]["inconsistencies"] > 0  # faltas da Ana (admitida em janeiro, sem marcações)
    assert c["signatures"] == {"requested": 0, "pending": 0, "disagreed": 0, "signed": 0}

    # marcar uma inconsistência como resolvida tira ela da conta
    item = next(i for i in client.get(f"/inconsistencies?start={month}-01&end={d}", headers=hr).json()["items"] if i["user_id"] == ana)
    assert client.post("/inconsistencies/resolve", headers=hr, json={"user_id": ana, "date": item["date"], "kind": item["kind"],
                                                                     "note": "Combinado"}).status_code == 201
    after = client.get(f"/dashboard/month?month={month}", headers=hr).json()["closing"]
    assert after["attention"]["inconsistencies"] == c["attention"]["inconsistencies"] - 1

    # gestor: só a equipe (a Ana é da equipe do Gil); colaborador não vê o painel
    assert client.get(f"/dashboard/month?month={month}", headers=world["mgr"]).json()["closing"]["blocking"]["absences"] == 1
    assert client.get(f"/dashboard/month?month={month}", headers=world["other"]).status_code == 403
