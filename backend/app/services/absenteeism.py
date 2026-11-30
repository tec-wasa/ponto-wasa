"""Índice de absenteísmo: horas perdidas ÷ horas previstas pela escala, no período.

Horas perdidas:
- faltas: a jornada inteira dos dias de trabalho sem marcação nem justificativa;
- atrasos e saídas antecipadas: as horas a menos nos dias trabalhados, além da tolerância;
- ausências justificadas cujo motivo está marcado como "Entra no absenteísmo" (Gestão > Ausências > Motivos). Férias,
  licença e afastamento ficam de fora por padrão, como é o usual no índice.

Horas previstas: a jornada dos dias de trabalho já passados, pela escala, antes das justificativas. Hoje, dias futuros
e dias antes da admissão não entram.
"""
from dataclasses import dataclass

from .timecalc import DayResult

OUTSIDE = ("anterior", "futuro", "hoje")


@dataclass
class Absenteeism:
    planned: int = 0
    faltas: int = 0
    justified: int = 0
    late: int = 0

    @property
    def lost(self) -> int:
        return self.faltas + self.justified + self.late

    @property
    def index(self) -> float | None:
        """Percentual com uma casa; sem horas previstas, não há índice."""
        return round(100 * self.lost / self.planned, 1) if self.planned else None

    def __add__(self, other: "Absenteeism") -> "Absenteeism":
        return Absenteeism(self.planned + other.planned, self.faltas + other.faltas, self.justified + other.justified,
                           self.late + other.late)

    def as_dict(self) -> dict:
        return {"planned": self.planned, "faltas": self.faltas, "justified": self.justified, "late": self.late,
                "lost": self.lost, "index": self.index}


def of_days(days: list[DayResult]) -> Absenteeism:
    out = Absenteeism()
    for d in days:
        if d.status in OUTSIDE:
            continue
        out.planned += d.planned
        if d.status == "falta":
            out.faltas += d.planned
        elif d.status == "ok" and d.balance < 0:
            out.late += -d.balance
        out.justified += d.absent_justified
    return out
