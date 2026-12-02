import { describe, expect, it } from "vitest";
import { initialSlots, normTime, slotKind } from "./Treatment";

const TZ = "America/Sao_Paulo";
const mark = (hhmm: string, kind: string, extra = {}) => ({
  type: "original" as const, adjustment_id: null, at: `2026-11-03T${String(Number(hhmm.slice(0, 2)) + 3).padStart(2, "0")}:${hhmm.slice(3)}:00`,
  kind, label: "", note: null, by: null, ...extra,
});

describe("modal do dia no Tratamento", () => {
  it("lê o horário digitado de vários jeitos", () => {
    expect(normTime("0807")).toBe("08:07");
    expect(normTime("807")).toBe("08:07");
    expect(normTime("8:07")).toBe("08:07");
    expect(normTime("17")).toBe("17:00");
    expect(normTime("2560")).toBe("");
    expect(normTime("")).toBe("");
  });

  it("dá o tipo de cada campo pela posição", () => {
    expect([0, 1, 2, 3].map((i) => slotKind(i, 4))).toEqual(["entrada", "inicio_intervalo", "fim_intervalo", "saida"]);
    expect([0, 1, 2, 3, 4, 5].map((i) => slotKind(i, 6))).toEqual(
      ["entrada", "inicio_intervalo", "fim_intervalo", "inicio_intervalo", "fim_intervalo", "saida"]);
  });

  it("encaixa as marcações no campo do seu tipo", () => {
    const s = initialSlots([mark("08:00", "entrada"), mark("17:00", "saida")], TZ);
    expect(s.map((x) => x.time)).toEqual(["08:00", "", "", "17:00"]);
    // tipos que não cabem (intervalo repetido): na ordem, para a gestão corrigir
    const odd = initialSlots([mark("08:07", "entrada"), mark("13:00", "inicio_intervalo"), mark("13:43", "inicio_intervalo"), mark("19:14", "inicio_intervalo")], TZ);
    expect(odd.map((x) => x.time)).toEqual(["08:07", "13:00", "13:43", "19:14"]);
    expect(initialSlots([], TZ)).toHaveLength(4);
    expect(initialSlots([1, 2, 3, 4, 5].map((h) => mark(`0${h}:00`, h % 2 ? "entrada" : "saida")), TZ)).toHaveLength(6);
  });
});
