"""Manutenção: apaga do banco TODO o histórico de ponto anterior a uma data (todas as pessoas). Para a virada do sistema anterior.

    python -m app.limpar_antes --data 2026-12-01            # simulação (não grava nada): mostra o que sairia
    python -m app.limpar_antes --data 2026-12-01 --aplicar  # apaga de verdade

Apaga, antes da data (no fuso de cada empresa): marcações e as fotos delas, inclusões e desconsiderações, ausências (as que
atravessam a data ficam só com a parte a partir dela), lançamentos do banco de horas, fechamentos, assinaturas de espelho e
inconsistências resolvidas. Quem tem banco de horas começando antes da data passa a começar nela.

Fica: cadastros (empresa, pessoas, escalas, feriados, centrais), os eventos do AFD (inclusão de empregados etc.) e a trilha de
auditoria, que recebe um registro desta limpeza. O NSR das marcações que sobram é renumerado e a cadeia de hashes refeita.

Roda como DONO do banco (PONTO_OWNER_DATABASE_URL, ou PONTO_DATABASE_URL em SQLite), porque o papel da aplicação não pode apagar
marcações. Tudo numa transação. FAÇA BACKUP ANTES: não há como desfazer.
"""
import argparse
import os
import sys
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, delete, func, or_, select, update
from sqlalchemy.orm import Session

from .limpar_pessoas import _set_triggers, renumber_nsr
from .models import (
    Absence,
    Adjustment,
    AuditLog,
    Closing,
    Company,
    HourBankEntry,
    InconsistencyResolution,
    KioskTicket,
    MirrorSignature,
    Punch,
    PunchPhoto,
    PunchReminder,
    User,
)


def _count(db: Session, stmt) -> int:
    return db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()


def clean_company(conn, db: Session, company: Company, cut: date) -> dict:
    """Apaga o histórico da empresa antes de `cut`. Devolve quantos registros de cada tipo saíram."""
    zone = ZoneInfo(company.timezone)
    cut_utc = datetime(cut.year, cut.month, cut.day, tzinfo=zone).astimezone(UTC).replace(tzinfo=None)
    month = f"{cut:%Y-%m}"
    cid = company.id
    punch_ids = db.execute(select(Punch.id).where(Punch.company_id == cid, Punch.occurred_at < cut_utc)).scalars().all()
    adjustments = select(Adjustment.id).where(Adjustment.company_id == cid, or_(
        (Adjustment.kind == "incluir") & (Adjustment.requested_at < cut_utc), Adjustment.target_punch_id.in_(punch_ids)))
    absences_gone = select(Absence.id).where(Absence.company_id == cid, Absence.end_date < cut)
    absences_cut = select(Absence.id).where(Absence.company_id == cid, Absence.start_date < cut, Absence.end_date >= cut)
    counts = {
        "marcações": len(punch_ids),
        "fotos": _count(db, select(PunchPhoto.id).where(PunchPhoto.punch_id.in_(punch_ids))),
        "inclusões e desconsiderações": _count(db, adjustments),
        "ausências apagadas": _count(db, absences_gone),
        "ausências encurtadas (começam na data)": _count(db, absences_cut),
        "lançamentos do banco de horas": _count(db, select(HourBankEntry.id).where(HourBankEntry.company_id == cid, HourBankEntry.entry_date < cut)),
        "fechamentos": _count(db, select(Closing.id).where(Closing.company_id == cid, Closing.month < month)),
        "assinaturas de espelho": _count(db, select(MirrorSignature.id).where(MirrorSignature.company_id == cid, MirrorSignature.month < month)),
        "inconsistências resolvidas": _count(db, select(InconsistencyResolution.id).where(
            InconsistencyResolution.company_id == cid, InconsistencyResolution.day < cut)),
        "bancos de horas que passam a começar na data": _count(db, select(User.id).where(
            User.company_id == cid, User.hour_bank_start.is_not(None), User.hour_bank_start < cut)),
    }
    photo_keys = db.execute(select(PunchPhoto.storage_key).where(PunchPhoto.punch_id.in_(punch_ids))).scalars().all()

    conn.execute(delete(InconsistencyResolution).where(InconsistencyResolution.company_id == cid, InconsistencyResolution.day < cut))
    conn.execute(delete(PunchPhoto).where(PunchPhoto.punch_id.in_(punch_ids)))
    conn.execute(delete(Adjustment).where(Adjustment.id.in_(adjustments)))
    conn.execute(delete(Absence).where(Absence.id.in_(absences_gone)))
    conn.execute(update(Absence).where(Absence.id.in_(absences_cut)).values(start_date=cut))
    conn.execute(delete(HourBankEntry).where(HourBankEntry.company_id == cid, HourBankEntry.entry_date < cut))
    conn.execute(delete(Closing).where(Closing.company_id == cid, Closing.month < month))
    conn.execute(delete(MirrorSignature).where(MirrorSignature.company_id == cid, MirrorSignature.month < month))
    conn.execute(delete(KioskTicket).where(KioskTicket.company_id == cid, KioskTicket.created_at < cut_utc))
    conn.execute(delete(PunchReminder).where(PunchReminder.day < cut, PunchReminder.user_id.in_(
        select(User.id).where(User.company_id == cid))))
    conn.execute(update(User).where(User.company_id == cid, User.hour_bank_start.is_not(None), User.hour_bank_start < cut)
                 .values(hour_bank_start=cut))
    conn.execute(delete(Punch).where(Punch.id.in_(punch_ids)))
    counts["NSR renumerado até"] = renumber_nsr(conn, db, cid)
    conn.execute(AuditLog.__table__.insert().values(
        company_id=cid, actor_id=None, action="cleanup", entity="history", entity_id=None,
        before={"antes_de": cut.isoformat()}, after=dict(counts), ip="manutencao",
        at=datetime.now(UTC).replace(tzinfo=None)))
    counts["_photos"] = photo_keys
    return counts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True, type=date.fromisoformat, help="apaga o que for ANTES deste dia (AAAA-MM-DD)")
    ap.add_argument("--aplicar", action="store_true", help="grava as alterações (sem isto é só simulação)")
    args = ap.parse_args()

    url = os.environ.get("PONTO_OWNER_DATABASE_URL") or os.environ.get("PONTO_DATABASE_URL")
    if not url:
        sys.exit("Defina PONTO_OWNER_DATABASE_URL (dono do banco)")
    engine = create_engine(url)
    photos: list[str] = []
    with engine.connect() as conn:
        tx = conn.begin()
        db = Session(bind=conn)
        _set_triggers(conn, False)
        try:
            for company in db.execute(select(Company).order_by(Company.id)).scalars().all():
                counts = clean_company(conn, db, company, args.data)
                photos += counts.pop("_photos")
                print(f"{company.name} (#{company.id}): antes de {args.data:%d/%m/%Y}")
                for k, v in counts.items():
                    print(f"  {k}: {v}")
        finally:
            _set_triggers(conn, True)
        if not args.aplicar:
            tx.rollback()
            print("\nSIMULAÇÃO: nada foi gravado. Repita com --aplicar para apagar de verdade (faça backup antes).")
            return
        tx.commit()
    removed = 0
    if photos:
        from .services import photos as photo_svc
        store = photo_svc.store()
        for key in photos:
            try:
                store.delete(key)
                removed += 1
            except Exception:  # noqa: BLE001 - arquivo já ausente não impede a limpeza
                pass
    print(f"\nAPLICADO: histórico anterior a {args.data:%d/%m/%Y} apagado; NSR renumerado; {removed} foto(s) removida(s).")
    print("Confira com: python -m app.integrity")


if __name__ == "__main__":
    main()
