import { FormEvent, useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, download } from "../api";
import { useAuth } from "../auth";
import { fmtDateTimeMin, fmtMonth } from "../util";

/** Meu ponto > Assinar folha: a folha de ponto do mês que a empresa pediu para assinar. Assina confirmando a senha
 * (ou na sessão do Google) ou discorda, escrevendo o motivo. A folha assinada ganha uma página de comprovante. */

export interface SignatureItem {
  id: number; month: string; status: "pending" | "signed" | "disagreed" | "cancelled"; status_label: string;
  requested_at: string; answered_at: string | null; method: string | null; reason: string | null; sha256: string;
}

const TAG: Record<SignatureItem["status"], string> = { pending: "pending", signed: "approved", disagreed: "rejected", cancelled: "" };

/** Aviso na tela inicial quando há folha esperando a assinatura. */
export function SignaturePrompt() {
  const [pending, setPending] = useState(0);
  useEffect(() => {
    api<{ pending: number }>("/signatures/mine").then((r) => setPending(r.pending)).catch(() => setPending(0));
  }, []);
  if (!pending) return null;
  return (
    <Link to="/assinaturas" className="alert warn sign-prompt" style={{ display: "block", textDecoration: "none" }}>
      <b>{pending === 1 ? "Há uma folha de ponto para você assinar." : `Há ${pending} folhas de ponto para você assinar.`}</b> Toque para conferir e assinar.
    </Link>
  );
}

export default function Signatures() {
  const { user, company } = useAuth();
  const tz = company!.timezone;
  const google = user?.login_method === "google";
  const [items, setItems] = useState<SignatureItem[] | null>(null);
  const [open, setOpen] = useState<{ id: number; mode: "sign" | "disagree" } | null>(null);
  const [password, setPassword] = useState("");
  const [agree, setAgree] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ type: "ok" | "error"; text: string } | null>(null);

  const load = useCallback(async () => {
    try {
      setItems((await api<{ items: SignatureItem[] }>("/signatures/mine")).items);
    } catch (e) {
      setMsg({ type: "error", text: e instanceof Error ? e.message : "Erro ao carregar" });
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  function start(id: number, mode: "sign" | "disagree") {
    setOpen({ id, mode });
    setPassword("");
    setAgree(false);
    setReason("");
    setMsg(null);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!open) return;
    setBusy(true);
    try {
      if (open.mode === "sign") {
        await api(`/signatures/${open.id}/sign`, { method: "POST", body: google ? {} : { password } });
        setMsg({ type: "ok", text: "Folha assinada. Você pode baixar a folha assinada, com o comprovante, quando quiser." });
      } else {
        await api(`/signatures/${open.id}/disagree`, { method: "POST", body: { reason: reason.trim() } });
        setMsg({ type: "ok", text: "Discordância enviada. A gestão vai conferir e mandar a folha de novo." });
      }
      setOpen(null);
      await load();
    } catch (err) {
      setMsg({ type: "error", text: err instanceof Error ? err.message : "Erro" });
    } finally {
      setBusy(false);
    }
  }

  async function getPdf(it: SignatureItem) {
    try {
      await download(`/signatures/${it.id}/pdf`, `folha-${it.month}.pdf`);
    } catch (err) {
      setMsg({ type: "error", text: err instanceof Error ? err.message : "Erro ao baixar" });
    }
  }

  return (
    <>
      <h1>Assinar folha de ponto</h1>
      <p className="muted small" style={{ marginTop: -6 }}>
        Confira a folha do mês e assine no aplicativo, sem papel. Se algo estiver errado, discorde e escreva o motivo: a gestão
        corrige e manda de novo.
      </p>
      {msg && <p className={`alert ${msg.type}`} role={msg.type === "error" ? "alert" : "status"}>{msg.text}</p>}
      {items && items.length === 0 && <p className="card muted">Nenhuma folha de ponto enviada para você assinar.</p>}
      {items && items.length > 0 && (
        <section className="card" aria-label="Folhas de ponto">
          <ul className="plain">
            {items.map((it) => (
              <li key={it.id} className="request">
                <div className="row" style={{ justifyContent: "space-between", flexWrap: "nowrap" }}>
                  <strong>{fmtMonth(it.month)}</strong>
                  <span className={`tag ${TAG[it.status]}`} style={{ flex: "none" }}>{it.status_label}</span>
                </div>
                <span className="muted small">
                  Enviada em {fmtDateTimeMin(it.requested_at, tz)}
                  {it.answered_at && ` · ${it.status === "signed" ? "assinada" : "respondida"} em ${fmtDateTimeMin(it.answered_at, tz)}`}
                </span>
                {it.reason && <span className="small">Seu motivo: “{it.reason}”</span>}
                {open?.id === it.id ? (
                  <form className="request-actions" onSubmit={submit}>
                    {open.mode === "sign" ? (
                      <>
                        <label className="check">
                          <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} />
                          <span>Conferi a folha de {fmtMonth(it.month).toLowerCase()}: reconheço a exatidão e confirmo a frequência.</span>
                        </label>
                        {google ? (
                          <p className="muted small">Você entrou com o Google: a assinatura usa essa autenticação.</p>
                        ) : (
                          <label>Sua senha (confirma que é você)
                            <input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
                          </label>
                        )}
                        <div className="row">
                          <button className="primary" disabled={busy || !agree || (!google && !password)}>{busy ? "Assinando…" : "Assinar"}</button>
                          <button type="button" onClick={() => setOpen(null)}>Voltar</button>
                        </div>
                      </>
                    ) : (
                      <>
                        <label>O que está errado?
                          <textarea rows={3} maxLength={1000} required value={reason} onChange={(e) => setReason(e.target.value)}
                            placeholder="Ex.: no dia 10 saí às 19h, não às 17h." autoFocus />
                        </label>
                        <div className="row">
                          <button className="primary" disabled={busy || reason.trim().length < 5}>{busy ? "Enviando…" : "Enviar discordância"}</button>
                          <button type="button" onClick={() => setOpen(null)}>Voltar</button>
                        </div>
                      </>
                    )}
                  </form>
                ) : (
                  <div className="row request-actions" style={{ justifyContent: "flex-start" }}>
                    <button style={{ flex: "0 0 auto" }} onClick={() => getPdf(it)}>{it.status === "signed" ? "Baixar folha assinada" : "Ver a folha (PDF)"}</button>
                    {it.status === "pending" && (
                      <>
                        <button className="primary" style={{ flex: "0 0 auto" }} onClick={() => start(it.id, "sign")}>Assinar</button>
                        <button style={{ flex: "0 0 auto" }} onClick={() => start(it.id, "disagree")}>Discordar</button>
                      </>
                    )}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
