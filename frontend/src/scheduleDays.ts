import type { DayPlan, Schedule } from "./types";

/** Horário por dia da semana das jornadas: o que a tela de Jornadas mostra e envia (espelha backend/app/services/workday.py). */

export const DAYS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"];

/** Linha do formulário: valores como o usuário digita (horas com decimais, minutos de intervalo). */
export interface PlanForm { start: string; hours: string; brk: string; brkStart: string }

const toMin = (hhmm: string) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));
const hhmm = (m: number) => `${String(Math.floor(((m % 1440) + 1440) % 1440 / 60)).padStart(2, "0")}:${String(((m % 60) + 60) % 60).padStart(2, "0")}`;

export function weekdaysOf(s: Pick<Schedule, "weekdays">): number[] {
  return s.weekdays.split(",").filter(Boolean).map(Number).sort((a, b) => a - b);
}

export function basePlan(s: Schedule): DayPlan {
  return { start_time: s.start_time, daily_minutes: s.daily_minutes, break_start: s.break_start, break_minutes: s.break_minutes };
}

/** Horário do dia da semana (0 = segunda), ou null na folga. */
export function planOf(s: Schedule, wd: number): DayPlan | null {
  if (!weekdaysOf(s).includes(wd)) return null;
  return s.day_plans?.[String(wd)] ?? basePlan(s);
}

/** "08:00-12:00 e 13:00-17:00" */
export function periodsText(p: DayPlan): string {
  const start = toMin(p.start_time);
  if (p.break_minutes > 0) {
    const first = (((toMin(p.break_start) - start) % 1440) + 1440) % 1440;
    if (first > 0 && first < p.daily_minutes) {
      const back = start + first + p.break_minutes;
      return `${hhmm(start)}-${hhmm(start + first)} e ${hhmm(back)}-${hhmm(back + p.daily_minutes - first)}`;
    }
  }
  return `${hhmm(start)}-${hhmm(start + p.daily_minutes)}`;
}

const same = (a: DayPlan, b: DayPlan) =>
  a.start_time === b.start_time && a.daily_minutes === b.daily_minutes && a.break_minutes === b.break_minutes
  && (a.break_minutes === 0 || a.break_start === b.break_start);

export function daysLabel(days: number[]): string {
  const run = days.length >= 3 && days.every((d, i) => i === 0 || d === days[i - 1] + 1);
  return run ? `${DAYS[days[0]]} a ${DAYS[days[days.length - 1]]}` : days.map((d) => DAYS[d]).join(", ");
}

/** Dias com o mesmo horário juntos: [{ days: "Seg a Qui", text: "08:00-12:00 e 13:00-17:00", minutes: 480 }, …] */
export function weekGroups(s: Schedule): { days: string; text: string; minutes: number }[] {
  const groups: { days: number[]; plan: DayPlan }[] = [];
  for (const wd of weekdaysOf(s)) {
    const p = planOf(s, wd)!;
    const g = groups.find((x) => same(x.plan, p));
    if (g) g.days.push(wd);
    else groups.push({ days: [wd], plan: p });
  }
  return groups.map((g) => ({ days: daysLabel(g.days), text: periodsText(g.plan), minutes: g.plan.daily_minutes }));
}

export function weekMinutes(s: Schedule): number {
  if (s.cycle) return Math.round(s.daily_minutes * s.cycle.work * 7 / (s.cycle.work + s.cycle.off)); // média semanal da escala
  return weekdaysOf(s).reduce((sum, wd) => sum + (planOf(s, wd)?.daily_minutes ?? 0), 0);
}

export function hasOwnPlans(s: Schedule): boolean {
  return !s.cycle && weekGroups(s).length > 1;
}

/** Escala cíclica: "07:00-19:00 · 1 dia de trabalho e 1 de folga, desde 03/08/2026". */
export function cycleText(s: Schedule): string {
  if (!s.cycle) return "";
  const { work, off, start } = s.cycle;
  const days = (n: number) => `${n} dia${n > 1 ? "s" : ""}`;
  return `${periodsText(basePlan(s))} · ${days(work)} de trabalho e ${days(off)} de folga, desde ${start.split("-").reverse().join("/")}`;
}

/** Formulário da escala: valores como o usuário digita. */
export interface CycleForm { work: string; off: string; start: string; holidays: boolean; nightExt?: boolean }

export function cyclePayload(c: CycleForm | null) {
  return c ? { work: Number(c.work), off: Number(c.off), start: c.start, holidays_worked: c.holidays, night_extension: !!c.nightExt } : null;
}

// --- Formulário ---------------------------------------------------------------
export function formOf(p: DayPlan): PlanForm {
  return { start: p.start_time, hours: String(p.daily_minutes / 60), brk: String(p.break_minutes), brkStart: p.break_start };
}

export function planOfForm(f: PlanForm): DayPlan {
  return { start_time: f.start, daily_minutes: Math.round(Number(f.hours) * 60), break_start: f.brkStart, break_minutes: Number(f.brk) };
}

/** Linhas do formulário para os dias de trabalho: o horário próprio salvo ou o padrão. */
export function formRows(days: number[], base: PlanForm, saved?: Record<string, DayPlan> | null): Record<number, PlanForm> {
  return Object.fromEntries([...days].sort((a, b) => a - b).map((wd) => [wd, saved?.[String(wd)] ? formOf(saved[String(wd)]) : { ...base }]));
}

/** O que vai para a API: só os dias de trabalho cujo horário difere do padrão ({} = nenhum). */
export function dayPlansPayload(days: number[], base: PlanForm, rows: Record<number, PlanForm> | null): Record<string, DayPlan> {
  if (!rows) return {};
  const b = planOfForm(base);
  const out: Record<string, DayPlan> = {};
  for (const wd of days) {
    const r = rows[wd];
    if (r && !same(planOfForm(r), b)) out[String(wd)] = planOfForm(r);
  }
  return out;
}

/** Carga semanal do formulário, em minutos. */
export function formWeekMinutes(days: number[], base: PlanForm, rows: Record<number, PlanForm> | null): number {
  return days.reduce((sum, wd) => sum + planOfForm(rows?.[wd] ?? base).daily_minutes, 0);
}
