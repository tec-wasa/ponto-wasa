import { describe, expect, it } from "vitest";
import { dayPlansPayload, formRows, formWeekMinutes, hasOwnPlans, periodsText, planOf, weekGroups, weekMinutes } from "./scheduleDays";
import type { Schedule } from "./types";

const s: Schedule = {
  id: 1, name: "Comercial", weekdays: "0,1,2,3,4,5", daily_minutes: 480, break_minutes: 60, tolerance_minutes: 10,
  start_time: "08:00", break_start: "12:00",
  day_plans: {
    "4": { start_time: "08:00", daily_minutes: 420, break_start: "12:00", break_minutes: 60 },
    "5": { start_time: "08:00", daily_minutes: 240, break_start: "12:00", break_minutes: 0 },
  },
};

describe("jornada por dia da semana", () => {
  it("descreve a semana agrupando dias iguais", () => {
    expect(weekGroups(s)).toEqual([
      { days: "Seg a Qui", text: "08:00-12:00 e 13:00-17:00", minutes: 480 },
      { days: "Sex", text: "08:00-12:00 e 13:00-16:00", minutes: 420 },
      { days: "Sáb", text: "08:00-12:00", minutes: 240 },
    ]);
    expect(weekMinutes(s)).toBe(43 * 60);
    expect(hasOwnPlans(s)).toBe(true);
    expect(hasOwnPlans({ ...s, day_plans: null })).toBe(false);
    expect(planOf(s, 6)).toBeNull();
  });

  it("turno da noite com intervalo depois da meia-noite", () => {
    expect(periodsText({ start_time: "22:00", daily_minutes: 420, break_start: "02:00", break_minutes: 60 })).toBe("22:00-02:00 e 03:00-06:00");
  });

  it("envia só os dias diferentes do padrão", () => {
    const base = { start: "08:00", hours: "8", brk: "60", brkStart: "12:00" };
    const rows = formRows([0, 1, 2, 3, 4, 5], base, s.day_plans);
    expect(rows[0]).toEqual(base);
    expect(rows[5]).toEqual({ start: "08:00", hours: "4", brk: "0", brkStart: "12:00" });
    expect(dayPlansPayload([0, 1, 2, 3, 4, 5], base, rows)).toEqual(s.day_plans);
    expect(dayPlansPayload([0, 1, 2, 3, 4], base, rows)).toEqual({ "4": s.day_plans!["4"] }); // sábado saiu dos dias
    expect(dayPlansPayload([0, 1, 2, 3, 4], base, null)).toEqual({});
    expect(formWeekMinutes([0, 1, 2, 3, 4, 5], base, rows)).toBe(43 * 60);
  });
});

describe("escala cíclica", () => {
  it("descreve a escala e não usa horário por dia", async () => {
    const { cycleText, cyclePayload, hasOwnPlans, weekMinutes: avg } = await import("./scheduleDays");
    const c: Schedule = { ...s, weekdays: "0,1,2,3,4,5,6", daily_minutes: 720, break_minutes: 0, start_time: "19:00", day_plans: null,
      cycle: { work: 1, off: 1, start: "2026-08-03", holidays_worked: true }, cycle_label: "12x36" };
    expect(cycleText(c)).toBe("19:00-07:00 · 1 dia de trabalho e 1 dia de folga, desde 03/08/2026");
    expect(hasOwnPlans(c)).toBe(false);
    expect(avg(c)).toBe(42 * 60); // média: 12 h a cada 2 dias
    expect(avg({ ...c, daily_minutes: 440, cycle: { ...c.cycle!, work: 6, off: 1 } })).toBe(44 * 60);
    expect(cyclePayload({ work: "6", off: "1", start: "2026-08-01", holidays: false })).toEqual({ work: 6, off: 1, start: "2026-08-01", holidays_worked: false, night_extension: false });
    expect(cyclePayload(null)).toBeNull();
  });
});
