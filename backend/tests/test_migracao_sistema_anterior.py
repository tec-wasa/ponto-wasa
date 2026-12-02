"""Virada do sistema anterior: limpar o histórico antes de uma data e importar o mês antigo (batidas, ausências e saldo do banco)."""
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.importar_sistema_anterior import BANK_REASON, run
from app.limpar_antes import clean_company
from app.limpar_pessoas import _set_triggers
from app.models import Absence, Adjustment, Closing, Company, HourBankEntry, Punch, User
from app.services.arp import verify_chain
from app.services.hourbank import summary
from app.services.mirror import month_days
from tests.test_bank_panel import iso, punches
from tests.test_pendencias_painel import _last_month_weekday


def _clean(engine, company, cut):
    with engine.connect() as conn:
        tx = conn.begin()
        s = Session(bind=conn)
        _set_triggers(conn, False)
        try:
            counts = clean_company(conn, s, company, cut)
        finally:
            _set_triggers(conn, True)
        tx.commit()
    return counts


def test_clean_before(client, world, db, engine):
    hr, ana = world["hr"], world["ids"]["emp"]
    user = db.get(User, ana)
    company = db.get(Company, user.company_id)
    cut = date.today() - timedelta(days=5)
    old, new = cut - timedelta(days=3), cut + timedelta(days=1)
    punches(db, ana, old, [("08:00", "entrada"), ("17:00", "saida")])
    punches(db, ana, new, [("08:00", "entrada"), ("17:00", "saida")])
    old_punch = db.execute(select(Punch).where(Punch.user_id == ana).order_by(Punch.occurred_at)).scalars().first()
    assert client.post("/adjustments", headers=hr, json={"kind": "desconsiderar", "user_id": ana, "target_punch_id": old_punch.id,
                                                         "reason": "Batida duplicada"}).status_code == 201
    assert client.post("/adjustments", headers=hr, json={"kind": "incluir", "user_id": ana, "requested_at": iso(old, "12:00"),
                                                         "punch_kind": "inicio_intervalo", "reason": "Esqueceu de bater"}).status_code == 201
    user = db.get(User, ana)
    user.hour_bank_enabled, user.hour_bank_start = True, cut - timedelta(days=40)
    prev_month = f"{cut.replace(day=1) - timedelta(days=1):%Y-%m}"
    db.add_all([
        HourBankEntry(company_id=company.id, user_id=ana, entry_date=old, kind="credito", minutes=60, reason="teste", created_by=ana),
        HourBankEntry(company_id=company.id, user_id=ana, entry_date=new, kind="credito", minutes=30, reason="teste", created_by=ana),
        Absence(company_id=company.id, user_id=ana, kind="ferias", start_date=old - timedelta(days=10), end_date=old - timedelta(days=5),
                reason="x", status="approved", created_by=ana),
        Absence(company_id=company.id, user_id=ana, kind="ferias", start_date=cut - timedelta(days=1), end_date=cut + timedelta(days=2),
                reason="x", status="approved", created_by=ana),
        Closing(company_id=company.id, month=prev_month, closed_by=world["ids"]["hr"]),
    ])
    db.commit()

    counts = _clean(engine, company, cut)
    assert counts["marcações"] >= 2
    assert (counts["inclusões e desconsiderações"], counts["ausências apagadas"], counts["ausências encurtadas (começam na data)"],
            counts["lançamentos do banco de horas"], counts["fechamentos"]) == (2, 1, 1, 1, 1)
    db.expire_all()
    zone = ZoneInfo(company.timezone)
    left = db.execute(select(Punch).where(Punch.company_id == company.id)).scalars().all()
    assert all(p.occurred_at.replace(tzinfo=UTC).astimezone(zone).date() >= cut for p in left)
    assert len([p for p in left if p.user_id == ana]) == 2
    assert verify_chain(db, company.id)["ok"]
    assert db.execute(select(Adjustment).where(Adjustment.user_id == ana)).scalars().all() == []
    assert [(a.start_date, a.end_date) for a in db.execute(select(Absence).where(Absence.user_id == ana)).scalars()] == [(cut, cut + timedelta(days=2))]
    assert [e.minutes for e in db.execute(select(HourBankEntry).where(HourBankEntry.user_id == ana)).scalars()] == [30]
    assert db.get(User, ana).hour_bank_start == cut
    assert db.execute(select(Closing).where(Closing.company_id == company.id, Closing.month == prev_month)).first() is None
    # o app continua batendo ponto normalmente: o NSR segue a partir do renumerado
    assert client.post("/punches", headers=world["emp"], json={"kind": "entrada"}).status_code in (200, 201)
    db.expire_all()
    assert verify_chain(db, company.id)["ok"]


def test_import_previous_system(world, db):
    ana = world["ids"]["emp"]
    user = db.get(User, ana)
    company = db.get(Company, user.company_id)
    d = _last_month_weekday()
    d2 = d - timedelta(days=1 if d.weekday() else 3)
    start = date.today().replace(day=1)
    people = [
        {"name": "ANA", "cpf": user.cpf, "days": {str(d): ["07:49", "12:40", "13:38", "18:08"], str(d2): ["08:00", "12:00", "13:00", "17:00"]},
         "absences": {"ATESTADO MÉDICO": [str(d - timedelta(days=7)), str(d - timedelta(days=7))], "FALTA NAO JUSTIFICADA": [str(d), str(d)]},
         "bank_minutes": 28 * 60 + 41},
        {"name": "FULANO DE TAL", "cpf": "529.982.247-25", "days": {str(d): ["08:00", "17:00"]}, "absences": {}, "bank_minutes": -100},
    ]
    now = datetime.now(UTC).replace(tzinfo=None)
    rep = run(db, company, people, start, now)
    db.commit()
    assert rep["found"] == [user.name] and rep["missing"] == ["FULANO DE TAL"]
    assert rep["punches"] == {user.name: 8}
    assert len(rep["absences"]) == 1 and any("falta" in s for s in rep["skipped"])
    by_day = {x.date: x for x in month_days(db, user, company, d.year, d.month)}
    assert (by_day[d].status, by_day[d].worked) == ("ok", 4 * 60 + 51 + 4 * 60 + 30)
    assert by_day[d - timedelta(days=7)].status == "justificada" or by_day[d - timedelta(days=7)].justification
    user = db.get(User, ana)
    assert (user.hour_bank_enabled, user.hour_bank_start) == (True, start)
    assert summary(db, company, user)["balance"] >= 28 * 60 + 41 - 24 * 60  # saldo inicial + o que for de dezembro

    # de novo: nada duplica
    rep = run(db, company, people, start, now + timedelta(seconds=1))
    db.commit()
    assert rep["punches"] == {} and rep["absences"] == []
    assert db.query(HourBankEntry).filter(HourBankEntry.user_id == ana, HourBankEntry.reason == BANK_REASON).count() == 1
