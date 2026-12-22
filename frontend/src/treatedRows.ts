/** As marcações como valem depois do tratamento (espelha `punching.recent_marks` do servidor): sai a desconsiderada, entra
 * a incluída. É o que a tela de ponto mostra e o que decide a próxima batida; o registro original não muda. */
import { parseUtc } from "./util";

export interface DayTreatment {
  voided: number[];
  included: { kind: string | null; occurred_at: string }[];
}

export interface EffectiveMark {
  kind: string;
  occurred_at: string;
  resumed?: boolean; // retorno depois da saída
  id?: number; // marcação registrada; sem id = incluída no tratamento
  treated?: boolean;
}

/** Da mais nova para a mais antiga, sem o que for posterior a `now`. */
export function effectiveMarks(punches: { id: number; kind: string; occurred_at: string }[],
  byDay: Record<string, DayTreatment>, now: number): EffectiveMark[] {
  const voided = new Set(Object.values(byDay).flatMap((t) => t.voided));
  const added: EffectiveMark[] = Object.values(byDay).flatMap((t) => t.included)
    .filter((i) => i.kind && parseUtc(i.occurred_at).getTime() <= now)
    .map((i) => ({ kind: i.kind!, occurred_at: i.occurred_at, treated: true }));
  const kept: EffectiveMark[] = punches.filter((p) => !voided.has(p.id));
  return [...kept, ...added].sort((a, b) => parseUtc(b.occurred_at).getTime() - parseUtc(a.occurred_at).getTime());
}
