import { describe, expect, it } from "vitest";
import { nextKind } from "./sequence";
import { effectiveMarks } from "./treatedRows";

describe("marcações com o tratamento", () => {
  const now = Date.parse("2026-12-07T18:00:00Z");
  const rules = { tz: "America/Sao_Paulo", crosses: false };

  it("troca a desconsiderada pela incluída, da mais nova para a mais antiga", () => {
    const punches = [{ id: 2, kind: "inicio_intervalo", occurred_at: "2026-12-07T15:00:00" }, { id: 1, kind: "entrada", occurred_at: "2026-12-07T12:41:00" }];
    const marks = effectiveMarks(punches, { d: { voided: [1], included: [{ kind: "entrada", occurred_at: "2026-12-07T11:00:00Z" }] } }, now);
    expect(marks.map((m) => [m.kind, !!m.treated])).toEqual([["inicio_intervalo", false], ["entrada", true]]);
  });

  it("entrada esquecida e incluída: a próxima é o intervalo", () => {
    const marks = effectiveMarks([], { d: { voided: [], included: [{ kind: "entrada", occurred_at: "2026-12-07T11:00:00Z" }] } }, now);
    expect(nextKind(marks[0], true, now, rules)).toBe("inicio_intervalo");
  });

  it("horário incluído que ainda não chegou não conta", () => {
    expect(effectiveMarks([], { d: { voided: [], included: [{ kind: "saida", occurred_at: "2026-12-07T20:00:00Z" }] } }, now)).toEqual([]);
  });
});
