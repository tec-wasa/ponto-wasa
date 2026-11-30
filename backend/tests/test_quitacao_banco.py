"""Quitação do banco de horas: pagar o vencido como hora extra (vai para a folha), pagar todo o saldo e perdoar o negativo."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.models import AuditLog, HourBankEntry, User
from app.services import hourbank


def _today() -> date:
    """Hoje no fuso da empresa (o sistema recusa lançamento futuro; perto da meia-noite UTC, date.today() já é amanhã)."""
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date()


def _months_ago(n: int) -> date:
    return hourbank.months_ago(_today(), n)


def _setup(client, world, db):
    admin, hr = world["admin"], world["hr"]
    emp, other = world["ids"]["emp"], world["ids"]["other"]
    assert client.patch("/company", headers=admin, json={"bank_expiry_months": 1}).status_code == 200
    for uid in (emp, other):
        r = client.patch(f"/users/{uid}", headers=admin, json={"hour_bank_enabled": True, "hour_bank_start": str(_months_ago(4))})
        assert r.status_code == 200, r.text
    # Ana: 10 h de crédito há 2 meses (vencidas: prazo de 1 mês) e 2 h de hoje (no prazo)
    for when, minutes in ((_months_ago(2), 600), (_today(), 120)):
        r = client.post("/hour-bank/entries", headers=hr, json={"user_id": emp, "kind": "credito", "minutes": minutes,
                                                                 "entry_date": str(when), "reason": "Horas da implantação"})
        assert r.status_code == 201, r.text
    # Beto: devendo 3 h (lançado direto: a tela não deixa compensar além do saldo)
    db.add(HourBankEntry(company_id=1, user_id=other, entry_date=_months_ago(1), kind="compensacao", minutes=180,
                         reason="Saída antecipada combinada", created_by=world["ids"]["hr"]))
    db.commit()
    return emp, other


def test_pay_expired_hours_then_payroll(client, world, db):
    hr = world["hr"]
    emp, other = _setup(client, world, db)
    base = {"entry_date": str(_today()), "reason": "Quitação do vencido do trimestre"}

    assert client.post("/hour-bank/settlements", headers=world["mgr"], json={**base, "mode": "vencido", "percent": 50}).status_code == 403
    assert client.post("/hour-bank/settlements", headers=hr, json={**base, "mode": "vencido", "percent": 70}).status_code == 422
    assert client.post("/hour-bank/settlements", headers=hr, json={**base, "mode": "vencido"}).status_code == 422

    prev = client.post("/hour-bank/settlements", headers=hr, json={**base, "mode": "vencido", "percent": 50}).json()
    rows = {r["user_id"]: r for r in prev["rows"]}
    assert prev["dry_run"] and prev["count"] == 1 and prev["minutes"] == 600
    assert (rows[emp]["balance"], rows[emp]["minutes"], rows[emp]["after"], rows[emp]["kind"]) == (720, 600, 120, "quitacao")
    assert rows[other]["minutes"] == 0
    assert client.get(f"/hour-bank?user_id={emp}", headers=hr).json()["balance"] == 720  # a prévia não lança nada

    done = client.post("/hour-bank/settlements", headers=hr, json={**base, "mode": "vencido", "percent": 50, "dry_run": False})
    assert done.status_code == 200 and len(done.json()["entries"]) == 1
    s = client.get(f"/hour-bank?user_id={emp}", headers=hr).json()
    assert s["balance"] == 120 and s["at_risk_minutes"] == 0
    st = client.get(f"/hour-bank/statement?user_id={emp}&start={_today()}&end={_today()}", headers=hr).json()
    assert any(line["description"].startswith("pago como hora extra (50%)") for line in st["lines"])

    # vai para a folha como hora extra 50 % no mês do lançamento (quem usa banco não tem outra hora extra paga)
    p = client.get(f"/payroll/preview?month={_today():%Y-%m}", headers=hr).json()
    assert next(r for r in p["rows"] if r["user_id"] == emp)["values"]["he_50"] == 10.0

    # nada mais vencido: lançar de novo é recusado
    again = client.post("/hour-bank/settlements", headers=hr, json={**base, "mode": "vencido", "percent": 50, "dry_run": False})
    assert again.status_code == 409

    # perdoar o saldo negativo do Beto
    neg = client.post("/hour-bank/settlements", headers=hr, json={**base, "mode": "negativo", "dry_run": False, "user_ids": [other]})
    assert neg.status_code == 200 and neg.json()["minutes"] == 180
    assert client.get(f"/hour-bank?user_id={other}", headers=hr).json()["balance"] == 0
    e = db.execute(select(HourBankEntry).where(HourBankEntry.user_id == other, HourBankEntry.kind == "perdao")).scalar_one()
    assert e.paid_percent is None
    assert {a.action for a in db.execute(select(AuditLog).where(AuditLog.entity == "hour_bank")).scalars()} == {"settle"}


def test_pay_all_positive_with_a_limit(client, world, db):
    hr = world["hr"]
    emp, _ = _setup(client, world, db)
    r = client.post("/hour-bank/settlements", headers=hr, json={
        "mode": "positivo", "percent": 100, "max_minutes": 300, "entry_date": str(_today()), "reason": "Rescisão: saldo do banco",
        "user_ids": [emp], "dry_run": False})
    assert r.status_code == 200 and r.json()["minutes"] == 300
    assert client.get(f"/hour-bank?user_id={emp}", headers=hr).json()["balance"] == 720 - 300
    assert hourbank.paid_in_month(db, db.get(User, emp), _today().year, _today().month) == {100: 300}
