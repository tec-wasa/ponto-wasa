/** A lista "Hoje" como vale depois do tratamento, igual à folha de ponto: sai a batida desconsiderada, entra a incluída (*).
 * Só muda o que se mostra: a ordem das próximas batidas continua vindo das marcações registradas. */

export interface ShownMark {
  day: string; // AAAA-MM-DD local
  time: string; // HH:MM
  kind: string;
  punchId?: number;
  treated?: boolean;
}

export interface DayTreatment {
  voided: number[];
  included: { time: string; kind: string | null }[];
}

export function treatedMarks<T extends ShownMark>(marks: T[], byDay: Record<string, DayTreatment>): (T | ShownMark)[] {
  const voided = new Set(Object.values(byDay).flatMap((t) => t.voided));
  const kept = marks.filter((m) => m.punchId === undefined || !voided.has(m.punchId));
  const added: ShownMark[] = Object.entries(byDay).flatMap(([day, t]) =>
    t.included.map((i) => ({ day, time: i.time, kind: i.kind ?? "", treated: true })));
  return [...kept, ...added].sort((a, b) => `${a.day} ${a.time}`.localeCompare(`${b.day} ${b.time}`));
}
