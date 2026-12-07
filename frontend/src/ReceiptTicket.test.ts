import { describe, expect, it } from "vitest";
import { dayMarks, wrap, type Receipt } from "./ReceiptTicket";

describe("ticket do comprovante", () => {
  const measure = (s: string) => s.length * 7; // 7 px por letra

  it("quebra o texto na largura, sem cortar palavras", () => {
    expect(wrap(measure, "WASA ASSESSORIA E SERVIÇOS CONTÁBEIS LTDA", 140)).toEqual(["WASA ASSESSORIA E", "SERVIÇOS CONTÁBEIS", "LTDA"]);
    expect(wrap(measure, "curto", 140)).toEqual(["curto"]);
  });

  it("palavra maior que a linha fica inteira numa linha só", () => {
    expect(wrap(measure, "a 0123456789012345678901234567890123456789 b", 70)).toEqual(["a", "0123456789012345678901234567890123456789", "b"]);
  });
});

describe("batidas do demonstrativo", () => {
  const punch = (punch_id: number, kind: string, time: string) => ({ punch_id, kind, occurred_at_local: `07/12/2026 ${time}:00` }) as Receipt;
  const head = { employer: "", cnpj: "", employee: "", cpf: "" };

  it("troca a batida desconsiderada pela corrigida, em ordem e marcada", () => {
    const marks = dayMarks([punch(1, "entrada", "09:41"), punch(2, "saida", "17:00")],
      { ...head, voided: [1], included: [{ time: "08:00", kind: "entrada" }] });
    expect(marks).toEqual([{ time: "08:00", kind: "entrada", treated: true }, { time: "17:00", kind: "saida", treated: false }]);
  });

  it("dia só com horários incluídos também aparece", () => {
    expect(dayMarks([], { ...head, voided: [], included: [{ time: "08:00", kind: "entrada" }] })).toHaveLength(1);
  });
});
