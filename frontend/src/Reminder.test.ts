import { describe, expect, it } from "vitest";
import { iosNeedsInstall, urlB64ToBytes } from "./Reminder";

describe("lembrete de batida", () => {
  it("converte a chave VAPID (base64url) em bytes", () => {
    expect(Array.from(urlB64ToBytes("AQID_-8"))).toEqual([1, 2, 3, 255, 239]);
    expect(urlB64ToBytes("BA".padEnd(87, "A"))).toHaveLength(65);
  });

  it("no iPhone só funciona com o app instalado", () => {
    const iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 Version/17.4 Mobile Safari/604.1";
    expect(iosNeedsInstall(iphone, false)).toBe(true);
    expect(iosNeedsInstall(iphone, true)).toBe(false);
    expect(iosNeedsInstall("Mozilla/5.0 (Linux; Android 14) Chrome/131 Mobile", false)).toBe(false);
  });
});
