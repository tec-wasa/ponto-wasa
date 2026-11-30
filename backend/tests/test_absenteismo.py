"""Índice de absenteísmo: horas perdidas (faltas, atrasos e ausências cujo motivo conta) ÷ horas previstas pela escala."""
from datetime import date, datetime, timedelta

from app.models import User
from app.services.absenteeism import of_days
from app.services.timecalc import Justification, ScheduleRule, compute_month
from tests.test_pendencias_painel import _last_month_weekday

TODAY = date(2026, 9, 30)
WEEK = [date(2026, 8, d) for d in range(3, 8)]  # segunda 3/8 a sexta 7/8


def utc(d: date, h: int, m: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day) + timedelta(hours=h + 3, minutes=m)


def _week(punches, justified, rule=ScheduleRule()):
    days = compute_month(punches, rule, "America/Sao_Paulo", 2026, 8, TODAY, justified=justified)
    return of_days([d for d in days if d.date in WEEK])


def test_index_counts_faltas_late_and_flagged_absences():
    mon, tue, wed, thu, fri = WEEK
    punches = [(utc(tue, 8), "entrada"), (utc(tue, 12), "saida"), (utc(tue, 13), "entrada"), (utc(tue, 16), "saida"),  # 1 h a menos
               (utc(fri, 8), "entrada"), (utc(fri, 12), "saida"), (utc(fri, 13), "entrada"), (utc(fri, 15), "saida")]
    justified = {
        wed: Justification("Atestado médico", absenteeism=True),
        thu: Justification("Férias"),  # não conta
        fri: Justification("Atestado médico", 120, absenteeism=True),  # 2 h de consulta; trabalhou as outras 6 h
    }
    a = _week(punches, justified)
    assert (a.planned, a.faltas, a.late, a.justified) == (2400, 480, 60, 600)
    assert (a.lost, a.index) == (1140, 47.5)


def test_unpaid_reason_counts_once_and_nothing_without_planned_hours():
    # justificado sem abono: o dia todo conta uma vez (não vira atraso nem falta)
    a = _week([], {d: Justification("Falta não abonada", paid=False, absenteeism=True) for d in WEEK})
    assert (a.faltas, a.late, a.justified, a.index) == (0, 0, 2400, 100.0)
    # sem flag de absenteísmo, a mesma ausência sai do índice
    assert _week([], {d: Justification("Falta não abonada", paid=False) for d in WEEK}).index == 0.0
    # sem jornada prevista (só fins de semana): não há índice
    days = compute_month([], ScheduleRule(), "America/Sao_Paulo", 2026, 8, TODAY)
    assert of_days([d for d in days if d.date.weekday() >= 5]).index is None


def test_report_and_panel(client, world, db):
    hr = world["hr"]
    ana = world["ids"]["emp"]
    user = db.get(User, ana)
    user.admitted_at = date(2026, 1, 5)
    db.commit()
    d = _last_month_weekday()
    month = f"{d:%Y-%m}"
    # Ana não bateu ponto no mês: tudo falta, índice de 100 %
    panel = client.get(f"/dashboard/month?month={month}", headers=hr).json()
    ana_row = next(p for p in panel["people"] if p["user_id"] == ana)
    assert ana_row["absenteeism"] == 100.0
    assert panel["totals"]["absenteeism"]["faltas"] >= panel["totals"]["absenteeism"]["planned"] / 2

    r = client.get(f"/reports/absenteeism?month={month}&format=csv", headers=hr)
    assert r.status_code == 200 and "absenteismo-" in r.headers["content-disposition"]
    text = r.content.decode("utf-8-sig")
    assert "Absenteísmo (%)" in text and "Ana Colab" in text and "100,0%" in text and "Totais" in text
    pdf = client.get(f"/reports/absenteeism?month={month}&format=pdf", headers=hr)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    # gestor vê a equipe; colaborador não emite
    assert "Beto" not in client.get(f"/reports/absenteeism?month={month}&format=csv", headers=world["mgr"]).content.decode("utf-8-sig")
    assert client.get(f"/reports/absenteeism?month={month}", headers=world["emp"]).status_code == 403
    assert client.get("/reports/absenteeism?month=2026-13", headers=hr).status_code == 422
