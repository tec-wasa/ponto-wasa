import { describe, expect, it } from "vitest";
import { wrap } from "./ReceiptTicket";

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
