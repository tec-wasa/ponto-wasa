import { describe, expect, it } from "vitest";
import { type ShownMark, treatedMarks } from "./treatedRows";

describe("lista Hoje com o tratamento", () => {
  const day = "2026-12-07";
  const marks: ShownMark[] = [{ day, time: "09:41", kind: "entrada", punchId: 1 }, { day, time: "12:01", kind: "inicio_intervalo", punchId: 2 }];

  it("troca a batida desconsiderada pela corrigida, em ordem e marcada", () => {
    const shown = treatedMarks(marks, { [day]: { voided: [1], included: [{ time: "08:00", kind: "entrada" }] } });
    expect(shown.map((m) => [m.time, m.kind, !!m.treated])).toEqual([["08:00", "entrada", true], ["12:01", "inicio_intervalo", false]]);
  });

  it("sem tratamento, nada muda; batida na fila (sem id) fica", () => {
    const queued = [...marks, { day, time: "13:00", kind: "fim_intervalo" }];
    expect(treatedMarks(queued, {})).toEqual(queued);
  });
});
