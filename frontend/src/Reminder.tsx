import { useCallback, useEffect, useState } from "react";
import { api } from "./api";

/** Lembrete de batida: liga (ou desliga) as notificações deste aparelho. O servidor avisa quando passa do horário da escala
 * sem a batida; aqui só se pede a permissão e se inscreve o aparelho (Web Push). */

export type ReminderState = "unsupported" | "ios-browser" | "denied" | "off" | "on" | "loading";

export function urlB64ToBytes(b64: string): Uint8Array {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

/** No iPhone, o push só funciona com o app instalado na tela de início. */
export function iosNeedsInstall(ua: string, standalone: boolean): boolean {
  return /iPhone|iPad|iPod/.test(ua) && !standalone;
}

function deviceName(): string {
  const ua = navigator.userAgent;
  const os = /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iPhone" : /Windows/.test(ua) ? "Windows" : /Mac/.test(ua) ? "Mac" : "Aparelho";
  const browser = /Edg\//.test(ua) ? "Edge" : /Chrome\//.test(ua) ? "Chrome" : /Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : "";
  return [os, browser].filter(Boolean).join(" · ");
}

async function registration(): Promise<ServiceWorkerRegistration | null> {
  if (!("serviceWorker" in navigator)) return null;
  return (await navigator.serviceWorker.getRegistration("/")) ?? null;
}

export function useReminder() {
  const [state, setState] = useState<ReminderState>("loading");
  const [delay, setDelay] = useState(10);

  const refresh = useCallback(async () => {
    const standalone = window.matchMedia?.("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone === true;
    if (iosNeedsInstall(navigator.userAgent, !!standalone)) { setState("ios-browser"); return; }
    if (!("Notification" in window) || !("PushManager" in window)) { setState("unsupported"); return; }
    if (Notification.permission === "denied") { setState("denied"); return; }
    const reg = await registration();
    if (!reg) { setState("unsupported"); return; }
    setState((await reg.pushManager.getSubscription()) ? "on" : "off");
  }, []);
  useEffect(() => { void refresh(); }, [refresh]);

  async function enable() {
    const { public_key, delay_minutes } = await api<{ public_key: string; delay_minutes: number }>("/push/key");
    setDelay(delay_minutes);
    if ((await Notification.requestPermission()) !== "granted") { await refresh(); throw new Error("O aparelho não deu permissão para notificações."); }
    const reg = await navigator.serviceWorker.ready;
    let sub = await reg.pushManager.getSubscription();
    if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlB64ToBytes(public_key) as BufferSource });
    const json = sub.toJSON();
    await api("/push/subscribe", { method: "POST", body: { endpoint: json.endpoint, keys: json.keys, device: deviceName() } });
    setState("on");
  }

  async function disable() {
    const reg = await registration();
    const sub = await reg?.pushManager.getSubscription();
    if (sub) {
      await api("/push/unsubscribe", { method: "POST", body: { endpoint: sub.endpoint } }).catch(() => undefined);
      await sub.unsubscribe();
    }
    setState("off");
  }

  async function test() {
    return api<{ devices: number; sent: number }>("/push/test", { method: "POST" });
  }

  return { state, delay, enable, disable, test, refresh };
}

/** Cartão de configuração (Minha conta). `compact`: o convite na tela de ponto, que some quando ligado ou dispensado. */
export function ReminderCard({ compact = false }: { compact?: boolean }) {
  const r = useReminder();
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ type: "ok" | "error"; text: string } | null>(null);
  const [dismissed, setDismissed] = useState(() => localStorage.getItem("ponto.reminder.dismissed") === "1");

  async function run(fn: () => Promise<unknown>, ok: string) {
    setBusy(true);
    setMsg(null);
    try {
      await fn();
      setMsg({ type: "ok", text: ok });
    } catch (e) {
      setMsg({ type: "error", text: e instanceof Error ? e.message : "Não foi possível" });
    } finally {
      setBusy(false);
    }
  }

  if (compact && (dismissed || r.state !== "off")) return null;
  if (compact) {
    return (
      <div className="alert info noprint" style={{ marginBottom: 14 }}>
        <p className="small" style={{ margin: "0 0 8px" }}>
          Quer receber um aviso no celular se passar do horário e você não tiver batido o ponto?
        </p>
        {msg && <p className={`small ${msg.type === "error" ? "neg" : ""}`} role="status">{msg.text}</p>}
        <div className="row">
          <button className="primary" disabled={busy} onClick={() => run(r.enable, "Lembrete ligado neste aparelho.")}>Ligar lembrete</button>
          <button onClick={() => { localStorage.setItem("ponto.reminder.dismissed", "1"); setDismissed(true); }}>Agora não</button>
        </div>
      </div>
    );
  }

  return (
    <section className="card" aria-labelledby="h-lembrete">
      <h2 id="h-lembrete" className="section-title">Lembrete de batida</h2>
      <p className="muted small" style={{ marginTop: 0 }}>
        Se passar {r.delay} minutos do horário da sua escala e a batida não tiver sido feita, este aparelho recebe um aviso. Ele se repete a cada
        10 minutos, até 3 vezes, ou até você bater o ponto; não avisa em folga, feriado nem ausência.
      </p>
      {r.state === "ios-browser" && (
        <p className="alert info small">No iPhone, o lembrete só funciona com o Ponto instalado: no Safari, toque em Compartilhar &gt;
          Adicionar à Tela de Início e abra o Ponto por lá.</p>
      )}
      {r.state === "unsupported" && <p className="alert info small">Este navegador não recebe notificações. Use o Chrome no Android ou o app instalado.</p>}
      {r.state === "denied" && (
        <p className="alert warn small">As notificações do Ponto estão bloqueadas neste aparelho. Libere nas configurações do navegador
          (permissões do site) e volte aqui.</p>
      )}
      {msg && <p className={`alert ${msg.type} small`} role={msg.type === "error" ? "alert" : "status"}>{msg.text}</p>}
      {r.state === "off" && (
        <button className="primary" disabled={busy} onClick={() => run(r.enable, "Lembrete ligado neste aparelho.")}>Ligar neste aparelho</button>
      )}
      {r.state === "on" && (
        <div className="row">
          <span className="tag st-presente" style={{ alignSelf: "center" }}>Ligado neste aparelho</span>
          <button disabled={busy} onClick={() => run(async () => {
            const t = await r.test();
            if (!t.sent) throw new Error("O aviso de teste não chegou ao serviço de notificações. Tente desligar e ligar de novo.");
          }, "Aviso de teste enviado. Ele deve aparecer em alguns segundos.")}>Mandar um teste</button>
          <button disabled={busy} onClick={() => run(r.disable, "Lembrete desligado neste aparelho.")}>Desligar</button>
        </div>
      )}
    </section>
  );
}
