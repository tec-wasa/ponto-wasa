import { useCallback, useEffect, useState } from "react";
import { api, download } from "../api";
import { useAuth } from "../auth";
import { currentMonth, fmtDateTimeMin, fmtMonth, shiftMonth } from "../util";
import type { SignatureItem } from "./Signatures";

/** Gestão > Assinaturas: pedir a assinatura da folha do mês fechado (todos ou alguns), acompanhar quem assinou, quem
 * discordou (com o motivo) e quem ainda não respondeu; baixar as folhas assinadas. */

interface Row { user_id: number; name: string; job_title: string | null; active: boolean; signature: SignatureItem | null }
interface Data {
  month: string; closed: boolean; can_request: boolean; rows: Row[];
  counts: { pending: number; signed: number; disagreed: number; none: number };
}

const TAG: Record<string, string> = { pending: "pending", signed: "approved", disagreed: "rejected" };
const FILTERS = [["", "Todos"], ["none", "Sem pedido"], ["pending", "Aguardando"], ["disagreed", "Em desacordo"], ["signed", "Assinadas"]] as const;

export default function TeamSignatures() {
  const { company } = useAuth();
  const tz = company!.timezone;
  const [month, setMonth] = useState(() => shiftMonth(currentMonth(tz), -1));
  const [data, setData] = useState<Data | null>(null);
  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [cancelling, setCancelling] = useState<number | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState<{ type: "ok" | "error"; text: string } | null>(null);

  const load = useCallback(async () => {
    setBusy("load");
    try {
      setData(await api<Data>(`/signatures?month=${month}`));
    } catch (e) {
      setData(null);
      setMsg({ type: "error", text: e instanceof Error ? e.message : "Erro ao carregar" });
    } finally {
      setBusy("");
    }
  }, [month]);
  useEffect(() => { setSelected(new Set()); void load(); }, [load]);

  const statusOf = (r: Row) => r.signature?.status ?? "none";
  const shown = (data?.rows ?? []).filter((r) => !filter || statusOf(r) === filter);
  const requestable = (r: Row) => !r.signature || r.signature.status === "disagreed";

  async function run(key: string, fn: () => Promise<string>) {
    setBusy(key);
    setMsg(null);
    try {
      setMsg({ type: "ok", text: await fn() });
      await load();
    } catch (e) {
      setMsg({ type: "error", text: e instanceof Error ? e.message : "Erro" });
    } finally {
      setBusy("");
    }
  }

  const request = (ids: number[] | null) => run("request", async () => {
    const r = await api<{ created: number; skipped: number }>("/signatures/request", { method: "POST", body: { month, user_ids: ids } });
    setSelected(new Set());
    return r.created ? `Pedido enviado para ${r.created} pessoa(s). Elas veem o aviso ao abrir o aplicativo.` : "Todos já tinham pedido em andamento ou assinado.";
  });

  const cancel = (id: number) => run("cancel", async () => {
    await api(`/signatures/${id}/cancel`, { method: "POST", body: { note: note.trim() } });
    setCancelling(null);
    setNote("");
    return "Pedido cancelado. O documento e o histórico continuam guardados.";
  });

  async function get(path: string, name: string) {
    try {
      await download(path, name);
    } catch (e) {
      setMsg({ type: "error", text: e instanceof Error ? e.message : "Erro ao baixar" });
    }
  }

  const c = data?.counts;
  const toggle = (id: number) => setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  return (
    <>
      <h1>Assinaturas da folha</h1>
      <p className="muted small" style={{ marginTop: -6 }}>
        Cada pessoa assina a folha de ponto do mês no aplicativo, sem papel, ou discorda com o motivo. O pedido só pode ser feito
        com o mês fechado, e a folha enviada fica guardada como estava.
      </p>
      {msg && <p className={`alert ${msg.type}`} role={msg.type === "error" ? "alert" : "status"}>{msg.text}</p>}

      <div className="month-nav" style={{ margin: "0 0 12px" }}>
        <button className="icon-btn" onClick={() => setMonth(shiftMonth(month, -1))} aria-label="Mês anterior">‹</button>
        <strong className="month-title" aria-live="polite">{fmtMonth(month)}</strong>
        <button className="icon-btn" onClick={() => setMonth(shiftMonth(month, 1))} aria-label="Próximo mês" disabled={month >= currentMonth(tz)}>›</button>
      </div>

      {data && !data.closed && data.can_request && (
        <p className="alert warn" role="status">Feche este mês em Empresa &gt; Fechamento para pedir as assinaturas.</p>
      )}
      {data && data.can_request && data.closed && c && c.none + c.disagreed > 0 && (
        <div className="row" style={{ marginBottom: 12 }}>
          <button className="primary" disabled={!!busy} onClick={() => request(null)}>
            {busy === "request" ? "Enviando…" : `Pedir assinatura de todos sem pedido (${c.none + c.disagreed})`}
          </button>
          {selected.size > 0 && (
            <button disabled={!!busy} onClick={() => request([...selected])}>Pedir só das {selected.size} marcada(s)</button>
          )}
        </div>
      )}

      {c && (
        <div className="chips-row" role="group" aria-label="Situação">
          {FILTERS.map(([k, label]) => (
            <button key={k} className={`fchip${filter === k ? " on" : ""}`} aria-pressed={filter === k} onClick={() => setFilter(k)}>
              {label} <span className="count">{k ? c[k as keyof typeof c] : data!.rows.length}</span>
            </button>
          ))}
        </div>
      )}

      {busy === "load" && !data && <p className="muted" role="status">Carregando…</p>}
      {data && shown.length === 0 && <p className="card muted">Ninguém nesta situação.</p>}
      {shown.length > 0 && (
        <section className="card" aria-label="Pessoas">
          <ul className="plain">
            {shown.map((r) => {
              const s = r.signature;
              return (
                <li key={r.user_id} className="request">
                  <div className="row" style={{ justifyContent: "space-between", flexWrap: "nowrap" }}>
                    {data!.can_request && data!.closed && requestable(r) ? (
                      <label className="check" style={{ flex: "0 1 auto", margin: 0 }}>
                        <input type="checkbox" checked={selected.has(r.user_id)} onChange={() => toggle(r.user_id)} />
                        <strong>{r.name}</strong>
                      </label>
                    ) : <strong>{r.name}</strong>}
                    <span className={`tag ${s ? TAG[s.status] : ""}`} style={{ flex: "none" }}>{s ? s.status_label : "Sem pedido"}</span>
                  </div>
                  {s && (
                    <span className="muted small">
                      Pedida em {fmtDateTimeMin(s.requested_at, tz)}
                      {s.answered_at && ` · respondida em ${fmtDateTimeMin(s.answered_at, tz)}`}
                      {s.method && ` · ${s.method === "google" ? "pelo Google" : "com senha"}`}
                    </span>
                  )}
                  {s?.reason && <span className="small">Motivo: “{s.reason}”</span>}
                  {s && cancelling === s.id ? (
                    <div className="request-actions">
                      <label>Por que cancelar? (fica registrado)
                        <input value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} autoFocus />
                      </label>
                      <div className="row">
                        <button className="primary" disabled={!!busy || note.trim().length < 3} onClick={() => cancel(s.id)}>Cancelar o pedido</button>
                        <button onClick={() => setCancelling(null)}>Voltar</button>
                      </div>
                    </div>
                  ) : s && (
                    <div className="row request-actions" style={{ justifyContent: "flex-start" }}>
                      <button style={{ flex: "0 0 auto" }} onClick={() => get(`/signatures/${s.id}/pdf`, `folha-${month}.pdf`)}>
                        {s.status === "signed" ? "Folha assinada (PDF)" : "Folha enviada (PDF)"}
                      </button>
                      {data!.can_request && s.status === "disagreed" && data!.closed && (
                        <button style={{ flex: "0 0 auto" }} disabled={!!busy} onClick={() => request([r.user_id])}>Pedir de novo</button>
                      )}
                      {data!.can_request && (
                        <button style={{ flex: "0 0 auto" }} onClick={() => { setCancelling(s.id); setNote(""); }}>Cancelar</button>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {c && c.signed > 0 && (
        <div className="row">
          <button onClick={() => get(`/signatures/signed.zip?month=${month}`, `folhas-assinadas-${month}.zip`)}>
            Baixar as {c.signed} folha(s) assinada(s) (ZIP)
          </button>
        </div>
      )}
    </>
  );
}
