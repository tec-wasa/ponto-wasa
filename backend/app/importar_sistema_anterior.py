"""Manutenção: traz para o Ponto o mês do sistema anterior (batidas, férias e atestados) e o saldo do banco de horas.

    python -m app.importar_sistema_anterior dados.json            # simulação: mostra quem foi encontrado e o que entraria
    python -m app.importar_sistema_anterior dados.json --aplicar  # grava
    ... - --aplicar < dados.json                                  # o arquivo pode vir pela entrada padrão

O arquivo é uma lista de pessoas: {"name", "cpf", "days": {"AAAA-MM-DD": ["08:00", "12:00", ...]},
"absences": {"FÉRIAS": [início, fim], "ATESTADO MÉDICO": [início, fim]}, "bank_minutes": saldo acumulado ou null}.
Só entra quem for encontrado na empresa pelo CPF; os demais aparecem na lista de não encontrados.

- Batidas: entram como inclusões aprovadas (como Empresa > Importar marcações), numa importação que pode ser desfeita na tela.
  Dias que já têm marcações no Ponto são pulados.
- Férias e atestado: ausências aprovadas (o atestado sem CID). Outros tipos (falta, suspensão) não são lançados.
- Banco de horas: liga o banco da pessoa a partir de `--inicio-banco` (padrão 01/12/2026) e lança o saldo do sistema anterior
  como crédito (ou compensação, se negativo) nesse dia. Rodar de novo não duplica nada.
"""
import argparse
import json
import os
import sys
from datetime import UTC, date, datetime

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from .models import Absence, AuditLog, Company, HourBankEntry, User
from .services import punch_import
from .services.cpf import digits

REASON = "Migração do sistema anterior (relatório de ponto)"
BANK_REASON = "Saldo do banco de horas no sistema anterior"
ABSENCE_KINDS = {"FÉRIAS": "ferias", "ATESTADO MÉDICO": "atestado_medico"}


def run(db: Session, company: Company, people: list[dict], bank_start: date, now: datetime) -> dict:
    """Lança tudo na sessão (sem commit). Devolve o relatório."""
    actor = next((u for u in db.execute(select(User).where(User.company_id == company.id, User.active.is_(True))
                                         .order_by(User.id)).scalars() if u.role == "admin"), None)
    if actor is None:
        raise SystemExit("A empresa não tem administrador ativo para assinar os lançamentos")
    users = {digits(u.cpf): u for u in db.execute(select(User).where(User.company_id == company.id)).scalars() if u.cpf}
    found = [(p, users[digits(p["cpf"])]) for p in people if digits(p["cpf"]) in users]
    report: dict = {"found": [u.name for _, u in found], "missing": [p["name"] for p in people if digits(p["cpf"]) not in users],
                    "punches": {}, "absences": [], "bank": [], "skipped": [], "batch": None}

    lines = ["cpf;data;batidas"] + [f"{u.cpf};{date.fromisoformat(d):%d/%m/%Y};{' '.join(ts)}"
                                    for p, u in found for d, ts in sorted(p.get("days", {}).items()) if ts]
    if len(lines) > 1:
        res = punch_import.parse(db, company, "\n".join(lines), now)
        if res.errors:
            raise SystemExit("Erros nas batidas:\n" + "\n".join(f"  {e.person}: {e.message}" for e in res.errors))
        report["skipped"] += [f"{i.person}: {i.message}" for i in res.skipped]
        if res.rows:
            tag = f"{punch_import.TAG_PREFIX}{now:%Y%m%d-%H%M%S}"
            adjs = punch_import.to_adjustments(res, company, actor, REASON, tag, now)
            db.add_all(adjs)
            report["batch"] = tag
            for r in res.rows:
                report["punches"][r.user.name] = report["punches"].get(r.user.name, 0) + len(r.times)
            db.add(AuditLog(company_id=company.id, actor_id=actor.id, action="import", entity="adjustment", entity_id=tag,
                            after={"batch": tag, "reason": REASON, "inclusions": len(adjs), "days": len(res.rows), "manutencao": True},
                            ip="manutencao", at=now))

    for p, u in found:
        for label, (start, end) in (p.get("absences") or {}).items():
            kind = ABSENCE_KINDS.get(label)
            if not kind:
                report["skipped"].append(f"{u.name}: {label.lower()} não é lançado")
                continue
            start, end = date.fromisoformat(start), date.fromisoformat(end)
            clash = db.execute(select(Absence.id).where(Absence.user_id == u.id, Absence.status.in_(("approved", "pending")),
                                                        Absence.start_date <= end, Absence.end_date >= start)).first()
            if clash:
                report["skipped"].append(f"{u.name}: já tem ausência entre {start:%d/%m} e {end:%d/%m}")
                continue
            db.add(Absence(company_id=company.id, user_id=u.id, kind=kind, start_date=start, end_date=end, reason=REASON,
                           status="approved", created_by=actor.id, decided_by=actor.id, decided_at=now))
            report["absences"].append(f"{u.name}: {label.lower()} de {start:%d/%m} a {end:%d/%m}")

        minutes = p.get("bank_minutes")
        if minutes is None:
            continue
        u.hour_bank_enabled = True
        if u.hour_bank_start is None or u.hour_bank_start < bank_start:
            u.hour_bank_start = bank_start
        dup = db.execute(select(HourBankEntry.id).where(HourBankEntry.user_id == u.id, HourBankEntry.reason == BANK_REASON)).first()
        if minutes and not dup:
            db.add(HourBankEntry(company_id=company.id, user_id=u.id, entry_date=bank_start, kind="credito" if minutes > 0 else "compensacao",
                                 minutes=abs(minutes), reason=BANK_REASON, created_by=actor.id, created_at=now))
        sign = "-" if minutes < 0 else ""
        report["bank"].append(f"{u.name}: {sign}{abs(minutes) // 60}:{abs(minutes) % 60:02d}" + (" (já lançado)" if dup else ""))
    db.flush()
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("arquivo", help="JSON com as pessoas (ou - para a entrada padrão)")
    ap.add_argument("--aplicar", action="store_true", help="grava (sem isto é só simulação)")
    ap.add_argument("--inicio-banco", type=date.fromisoformat, default=date(2026, 12, 1), help="início do banco de horas (AAAA-MM-DD)")
    ap.add_argument("--empresa", type=int, help="id da empresa, se houver mais de uma")
    args = ap.parse_args()
    people = json.load(sys.stdin if args.arquivo == "-" else open(args.arquivo, encoding="utf-8"))

    url = os.environ.get("PONTO_DATABASE_URL")
    if not url:
        sys.exit("Defina PONTO_DATABASE_URL")
    with Session(create_engine(url)) as db:
        companies = db.execute(select(Company).order_by(Company.id)).scalars().all()
        company = next((c for c in companies if c.id == args.empresa), None) if args.empresa else (companies[0] if len(companies) == 1 else None)
        if company is None:
            sys.exit("Informe --empresa <id>: " + ", ".join(f"#{c.id} {c.name}" for c in companies))
        rep = run(db, company, people, args.inicio_banco, datetime.now(UTC).replace(tzinfo=None))
        print(f"Encontradas ({len(rep['found'])}): {', '.join(rep['found']) or '-'}")
        print(f"Não encontradas ({len(rep['missing'])}): {', '.join(rep['missing']) or '-'}")
        print("Batidas (inclusões):")
        for name, n in rep["punches"].items():
            print(f"  {name}: {n}")
        print("Ausências:" + ("" if rep["absences"] else " nenhuma"))
        for a in rep["absences"]:
            print(f"  {a}")
        print(f"Banco de horas a partir de {args.inicio_banco:%d/%m/%Y}:" + ("" if rep["bank"] else " nenhum"))
        for b in rep["bank"]:
            print(f"  {b}")
        for s in rep["skipped"]:
            print(f"  pulado: {s}")
        if args.aplicar:
            db.commit()
            print(f"\nAPLICADO. A importação das batidas aparece como \"{rep['batch']}\" em Empresa > Importar marcações.")
        else:
            db.rollback()
            print("\nSIMULAÇÃO: nada foi gravado. Repita com --aplicar para gravar.")


if __name__ == "__main__":
    main()
