"""Motivos de ausência (cadastro da empresa): o que cada um faz no cálculo e quem pode usar.

Os cinco motivos do sistema (atestado, abono, férias, licença, afastamento INSS) existem sempre; a empresa pode renomear,
ajustar as flags que a lei deixa livres e desativar. Os motivos próprios ("Day off", "Falta justificada não abonada",
"Atestado de acompanhamento"...) são criados pela empresa e nunca apagados: desativar tira das listas, o histórico fica.

Flags:
- `paid` (abona): a jornada do dia deixa de ser exigida. Sem abono, o dia fica justificado (não é falta nem inconsistência),
  mas as horas continuam devidas: saem do saldo e o dia inteiro vai para a folha como falta, sem perder o DSR.
- `absenteeism`: entra no índice de absenteísmo.
- `employee`: o próprio colaborador pode pedir (vai para aprovação); sem a flag, só o RH lança.
- `partial`: aceita só parte de um dia (em horas).
- `sensitive`: dado de saúde (LGPD, art. 11): motivo e anexo só para o dono e o RH.
- `bank` (só a "Folga do banco de horas"): o dia é justificado e não conta como falta nem perde o DSR, mas as horas da
  jornada saem do banco de horas de quem tem saldo.
"""
from dataclasses import dataclass, fields

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AbsenceReason

FLAGS = ("paid", "absenteeism", "employee", "partial", "sensitive", "active")


@dataclass(frozen=True)
class Reason:
    code: str
    label: str
    paid: bool = True
    absenteeism: bool = False
    employee: bool = False
    partial: bool = False
    sensitive: bool = False
    active: bool = True
    bank: bool = False
    builtin: bool = False

    def as_dict(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)} | {"locked": sorted(LOCKED.get(self.code, ()))}


BUILTIN: dict[str, Reason] = {r.code: r for r in (
    Reason("atestado_medico", "Atestado médico", absenteeism=True, employee=True, partial=True, sensitive=True, builtin=True),
    Reason("abono", "Abono", employee=True, partial=True, builtin=True),
    Reason("ferias", "Férias", builtin=True),
    Reason("licenca", "Licença", builtin=True),
    Reason("afastamento_inss", "Afastamento INSS", sensitive=True, builtin=True),
    Reason("folga_banco", "Folga do banco de horas", employee=True, bank=True, builtin=True),
)}
# O que a lei não deixa mudar: atestado, férias e afastamento não descontam; abono é, por definição, abonado;
# atestado e afastamento são dado de saúde.
LOCKED: dict[str, frozenset[str]] = {
    "atestado_medico": frozenset({"paid", "sensitive"}),
    "afastamento_inss": frozenset({"paid", "sensitive"}),
    "ferias": frozenset({"paid"}),
    "abono": frozenset({"paid"}),
    "folga_banco": frozenset({"paid", "absenteeism", "partial", "sensitive"}),  # é dia inteiro, descontado do banco
}


def _from_row(row: AbsenceReason) -> Reason:
    base = BUILTIN.get(row.code)
    values = {f: getattr(row, f) for f in FLAGS}
    for f in LOCKED.get(row.code, ()):
        values[f] = getattr(base, f)
    return Reason(row.code, row.label, builtin=base is not None, bank=bool(base and base.bank), **values)


def catalog(db: Session, company_id: int) -> dict[str, Reason]:
    """Todos os motivos da empresa: os do sistema (com o que a empresa mudou) e depois os próprios, por nome."""
    rows = {r.code: _from_row(r) for r in db.execute(select(AbsenceReason).where(AbsenceReason.company_id == company_id)).scalars()}
    out = {code: rows.pop(code, r) for code, r in BUILTIN.items()}
    out.update(dict(sorted(rows.items(), key=lambda kv: kv[1].label.lower())))
    return out


def get(cat: dict[str, Reason], code: str) -> Reason:
    """O motivo de uma ausência; código desconhecido (não deveria acontecer) vale como abonado, com o próprio código de nome."""
    return cat.get(code) or Reason(code, code)


def apply(row: AbsenceReason, label: str | None, values: dict) -> None:
    """Grava nome e flags, respeitando as travas dos motivos do sistema."""
    if label is not None:
        row.label = label
    for f, v in values.items():
        if v is not None and f in FLAGS and f not in LOCKED.get(row.code, ()):
            setattr(row, f, v)


def row_for(db: Session, company_id: int, code: str) -> AbsenceReason | None:
    """Linha do motivo; para um motivo do sistema ainda não editado, cria a linha com os valores padrão."""
    row = db.execute(select(AbsenceReason).where(AbsenceReason.company_id == company_id, AbsenceReason.code == code)).scalar_one_or_none()
    if row is None and code in BUILTIN:
        b = BUILTIN[code]
        row = AbsenceReason(company_id=company_id, code=code, label=b.label, **{f: getattr(b, f) for f in FLAGS})
        db.add(row)
    return row

