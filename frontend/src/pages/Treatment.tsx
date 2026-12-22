import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import { UNPAID_NOTE, useReasons } from "../reasons";
import type { User } from "../types";
import { KIND_LABEL, currentMonth, fmtDateTimeMin, fmtDay, fmtMinutes, fmtMonth, fmtTime, localToUtcIso, shiftMonth, todayLocal } from "../util";

/** Gestão > Tratamento: o mês de uma pessoa, dia a dia, para a gestão corrigir o ponto por conta própria.
 * Nada apaga a marcação original: incluir e desconsiderar viram tratamentos aprovados (AEJ), com motivo, e podem ser desfeitos. */

interface Mark {
  type: "original" | "inclusao"; punch_id?: number; nsr?: number; adjustment_id: number | null; at: string; kind: string; label: string;
  origin?: string; offline?: boolean; voided?: boolean; note: string | null; by: string | null;
}
interface Day {
  date: string; expected: number; worked: number; balance: number; status: string; warnings: string[]; justification: string | null;
  marks: Mark[]; pending: { adjustment_id: number; kind: string; at: string; label: string; reason: string }[];
  absences: { absence_id: number; label: string; status: string; minutes: number | null }[];
  history: HistoryEvent[];
  /** Horários da escala do dia, para sugerir nos campos vazios. */
  planned: { kind: string; time: string }[];
}
/** O que mudou no dia, da trilha de auditoria: quem fez, quando e o motivo. */
interface HistoryEvent { at: string; by: string | null; text: string; note: string | null }
interface Data {
  user: { id: number; name: string; job_title: string | null }; month: string; closed: boolean; can_treat: boolean; can_justify: boolean;
  totals: { worked_minutes: number; expected_minutes: number; balance_minutes: number; absences: number; justified_days: number; incomplete_days: number };
  days: Day[];
}

const STATUS: Record<string, string> = {
  ok: "Regular", folga: "Folga", falta: "Falta", incompleto: "Incompleto", hoje: "Hoje", futuro: "—",
  anterior: "Antes da admissão", justificada: "Justificada", feriado: "Feriado",
};
const EDIT_REASONS = ["Esqueceu de bater", "Batida errada", "Falha no aparelho", "Trabalho externo"];
const FILL_REASONS = ["Trabalho externo", "Viagem a serviço", "Falha no aparelho", "Curso ou treinamento"];
/** Dias que o "preencher pela escala" do mês tenta completar: falta e saída não registrada, já passados. */
const fillable = (d: Day) => d.status === "falta" || d.status === "incompleto";
const attention = (d: Day) => d.status === "falta" || d.status === "incompleto" || d.warnings.length > 0 || d.pending.length > 0;
const sign = (m: number) => (m > 0 ? "+" : "") + fmtMinutes(m);

function dayParts(date: string) {
  const d = new Date(`${date}T12:00:00Z`);
  return { num: String(d.getUTCDate()).padStart(2, "0"), week: d.toLocaleDateString("pt-BR", { weekday: "short", timeZone: "UTC" }).replace(".", "") };
}

export default function Treatment() {
  const { user, company } = useAuth();
  const tz = company!.timezone;
  const [params, setParams] = useSearchParams();
  const [people, setPeople] = useState<User[]>([]);
  const [target, setTarget] = useState<number | "">(Number(params.get("user")) || "");
  const [month, setMonth] = useState(params.get("mes") ?? currentMonth(tz));
  const [data, setData] = useState<Data | null>(null);
  const [view, setView] = useState<"atencao" | "uteis" | "todos">(
    params.get("dia") ? "todos" : params.get("ver") === "pendencias" ? "atencao" : "uteis");
  const [open, setOpen] = useState<string | null>(params.get("dia")); // vindo das Inconsistências: abre direto no dia
  const [msg, setMsg] = useState<{ type: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    api<User[]>("/users").then((u) => setPeople(u.filter((p) => p.id !== user?.id && p.active && p.tracks_time !== false))).catch(() => undefined);
  }, [user?.id]);

  const load = useCallback(async () => {
    if (!target) { setData(null); return; }
    try {
      setData(await api<Data>(`/treatment?month=${month}&user_id=${target}`));
    } catch (e) {
      setData(null);
      setMsg({ type: "error", text: e instanceof Error ? e.message : "Erro ao carregar" });
    }
  }, [target, month]);
  useEffect(() => { void load(); }, [load]);
  const [jump] = useState(params.get("dia"));
  useEffect(() => {
    if (jump && data) document.getElementById(`dia-${jump}`)?.scrollIntoView({ block: "center" });
  }, [jump, data]);
  useEffect(() => { setParams(target ? { user: String(target), mes: month } : {}, { replace: true }); }, [target, month, setParams]);

  const shown = useMemo(() => {
    const days = data?.days ?? [];
    if (view === "atencao") return days.filter(attention);
    if (view === "uteis") return days.filter((d) => !["folga", "feriado", "futuro", "anterior"].includes(d.status) || d.marks.length > 0);
    return days;
  }, [data, view]);

  async function act(path: string, body: object | undefined, okText: string) {
    try {
      await api(path, { method: "POST", body });
      setMsg({ type: "ok", text: okText });
      await load();
      return true;
    } catch (e) {
      setMsg({ type: "error", text: e instanceof Error ? e.message : "Erro" });
      return false;
    }
  }

  const editable = !!data && data.can_treat && !data.closed;
  const [filling, setFilling] = useState(false);
  const toFill = (data?.days ?? []).filter(fillable).map((d) => d.date);
  const t = data?.totals;
  const openDay = data?.days.find((d) => d.date === open) ?? null;
  const pendingDays = (data?.days ?? []).filter(attention).length;

  return (
    <>
      <h1>Tratamento do ponto</h1>
      <p className="muted small" style={{ marginTop: -6 }}>
        Toque num dia para corrigir os horários, justificar ou preencher pela escala. A marcação original nunca é apagada: cada correção
        fica com o motivo, no histórico do dia, no espelho da pessoa e no AEJ.
      </p>
      {msg && <p className={`alert ${msg.type}`} role={msg.type === "error" ? "alert" : "status"}>{msg.text}</p>}

      <div className="grid2 keep" style={{ alignItems: "end" }}>
        <label>Colaborador
          <select value={target} onChange={(e) => { setTarget(e.target.value ? Number(e.target.value) : ""); setOpen(null); setMsg(null); }}>
            <option value="">Escolha…</option>
            {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
        <div className="month-nav" style={{ marginBottom: 12 }}>
          <button className="icon-btn" onClick={() => setMonth(shiftMonth(month, -1))} aria-label="Mês anterior">‹</button>
          <strong className="month-title" aria-live="polite">{fmtMonth(month)}</strong>
          <button className="icon-btn" onClick={() => setMonth(shiftMonth(month, 1))} aria-label="Próximo mês" disabled={month >= currentMonth(tz)}>›</button>
        </div>
      </div>

      {!target && <p className="card muted">Escolha uma pessoa para ver o mês dela.</p>}
      {data?.closed && <p className="alert info">Este mês está fechado. Para corrigir, reabra em Empresa &gt; Fechamento.</p>}
      {data && !data.can_treat && !data.closed && <p className="alert info">Você acompanha esta pessoa, mas não trata o ponto dela.</p>}

      <div className={t ? "split aside-left" : undefined}>
      <div>
      {t && (
        <section className="card summary" aria-label="Resumo do mês">
          <div className="summary-main">
            <div><span className="section-title">Trabalhadas</span><b>{fmtMinutes(t.worked_minutes)}</b></div>
            <div><span className="section-title">Previstas</span><b>{fmtMinutes(t.expected_minutes)}</b></div>
            <div><span className="section-title">Saldo</span><b className={t.balance_minutes >= 0 ? "pos" : "neg"}>{sign(t.balance_minutes)}</b></div>
          </div>
          <p className="summary-line muted small">
            Faltas <b>{t.absences}</b> · Justificados <b>{t.justified_days}</b> · Incompletos <b>{t.incomplete_days}</b>
            {" · "}<Link to={`/gestao/espelhos?user=${data!.user.id}`}>Ver o espelho</Link>
          </p>
        </section>
      )}

      {data && editable && toFill.length > 0 && (
            <div style={{ marginBottom: 10 }}>
              {filling ? (
                <FillForm dates={toFill} userId={data.user.id} act={act} onDone={() => setFilling(false)}
                  title={`Preencher pela escala ${toFill.length} dia(s) com falta ou saída não registrada`} />
              ) : (
                <button onClick={() => setFilling(true)}>Preencher pela escala ({toFill.length} dia(s) pendente(s))</button>
              )}
            </div>
      )}
      </div>

      {data && (
        <div>
          <div className="seg" role="group" aria-label="Quais dias mostrar">
            <button className={view === "atencao" ? "on" : ""} aria-pressed={view === "atencao"} onClick={() => setView("atencao")}>
              Pendências{pendingDays > 0 && <span className="count">{pendingDays}</span>}
            </button>
            <button className={view === "uteis" ? "on" : ""} aria-pressed={view === "uteis"} onClick={() => setView("uteis")}>Dias úteis</button>
            <button className={view === "todos" ? "on" : ""} aria-pressed={view === "todos"} onClick={() => setView("todos")}>Todos</button>
          </div>
          <section className="card" style={{ padding: "4px 16px" }}>
            {shown.length === 0 && <p className="muted">{view === "atencao" ? "Nenhuma pendência neste mês." : "Nenhum dia para mostrar."}</p>}
            {shown.map((d) => <DayRow key={d.date} d={d} tz={tz} onOpen={() => { setMsg(null); setOpen(d.date); }} />)}
          </section>
          {openDay && (
            <DayModal key={openDay.date} d={openDay} tz={tz} editable={editable} canJustify={!!data.can_justify && !data.closed}
              userId={data.user.id} act={act} onClose={() => setOpen(null)} />
          )}
        </div>
      )}
      </div>
    </>
  );
}

function DayRow({ d, tz, onOpen }: { d: Day; tz: string; onOpen: () => void }) {
  const { num, week } = dayParts(d.date);
  const valid = d.marks.filter((m) => !m.voided);
  return (
    <button type="button" className="day-row day-row-btn" id={`dia-${d.date}`} onClick={onOpen} aria-label={`Abrir o dia ${fmtDay(d.date)}`}>
      <span className="day-date"><b>{num}</b><small>{week}</small></span>
      <span className="day-main">
        <span>
          <span className={`tag ${d.status}`}>{STATUS[d.status] ?? d.status}</span>
          {d.justification && <span className="muted small"> {d.justification}</span>}
          {d.pending.length > 0 && <span className="tag pending" style={{ marginLeft: 4 }}>{d.pending.length} pedido(s)</span>}
          {d.warnings.length > 0 && <span className="warn small" title={d.warnings.join(" · ")}> ⚠</span>}
        </span>
        <span className="muted small day-times">{valid.length ? valid.map((m) => fmtTime(m.at, tz)).join(" · ") : "Sem marcações"}</span>
      </span>
      <span className="day-num">
        {d.worked ? fmtMinutes(d.worked) : ""}
        {d.balance ? <small className={d.balance > 0 ? "pos" : "neg"}>{sign(d.balance)}</small> : null}
      </span>
    </button>
  );
}

/** Tipo de cada campo pela posição: entrada, (saída para intervalo, retorno)*, saída. Com o par extra (`second`): entrada,
 * saída para intervalo, retorno, saída, segunda entrada, segunda saída. */
const SECOND_KINDS = ["entrada", "inicio_intervalo", "fim_intervalo", "saida", "entrada", "saida"];
export const slotKind = (i: number, n: number, second = false) =>
  second && n === 6 ? SECOND_KINDS[i] : i === 0 ? "entrada" : i === n - 1 ? "saida" : i % 2 ? "inicio_intervalo" : "fim_intervalo";
/** O dia já tem uma saída antes da última marcação: a pessoa voltou a trabalhar (segunda entrada e segunda saída). */
export const hasSecondPair = (valid: { kind: string }[]) => valid.some((m, i) => m.kind === "saida" && i < valid.length - 1);
function slotLabel(i: number, n: number, second = false) {
  if (second && n === 6 && i >= 4) return i === 4 ? "Segunda Entrada" : "Segunda Saída";
  const k = slotKind(i, n, second);
  const pair = Math.ceil(i / 2);
  const extra = n > 4 && !second && (k === "inicio_intervalo" || k === "fim_intervalo") ? ` ${pair}` : "";
  return (k === "inicio_intervalo" ? "Saída p/ intervalo" : k === "fim_intervalo" ? "Retorno do intervalo" : KIND_LABEL[k]) + extra;
}
const IN_KINDS = ["entrada", "fim_intervalo"];
const toMin = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
/** Aceita 0807, 807, 8:07 ou 08:07; devolve HH:MM ou "" se não for um horário. */
export function normTime(v: string) {
  const digits = v.replace(/\D/g, "");
  if (!digits) return "";
  const s = digits.length <= 2 ? digits.padStart(2, "0") + "00" : digits.padStart(4, "0").slice(-4);
  const h = Number(s.slice(0, 2)), m = Number(s.slice(2));
  return h < 24 && m < 60 ? `${s.slice(0, 2)}:${s.slice(2)}` : "";
}

interface Slot { time: string; mark: Mark | null }

/** Encaixa as marcações que valem nos campos: cada uma no campo do seu tipo; se não couber, na ordem. */
export function initialSlots(valid: Mark[], tz: string, second = hasSecondPair(valid)): Slot[] {
  const n = second ? 6 : Math.max(4, valid.length + (valid.length % 2));
  const slots: Slot[] = Array.from({ length: n }, () => ({ time: "", mark: null }));
  const fits = valid.every((m) => {
    const free = slots.findIndex((s, i) => !s.mark && slotKind(i, n, second) === m.kind);
    if (free < 0) return false;
    slots[free] = { time: fmtTime(m.at, tz), mark: m };
    return true;
  }) && slots.filter((s) => s.mark).map((s) => s.mark!.at).every((at, i, a) => i === 0 || a[i - 1] < at);
  if (fits) return slots;
  return Array.from({ length: n }, (_, i) => ({ time: valid[i] ? fmtTime(valid[i].at, tz) : "", mark: valid[i] ?? null }));
}

function origin(m: Mark) {
  return m.type === "original" ? `${m.origin}${m.offline ? " (sem internet)" : ""}` : `Incluída${m.by ? ` por ${m.by}` : ""}`;
}

/** O dia num modal: os campos de marcação com o que vale hoje; corrigir é só mudar o horário (ou apagar) e salvar com o motivo. */
function DayModal({ d, tz, editable, canJustify, userId, act, onClose }: {
  d: Day; tz: string; editable: boolean; canJustify: boolean; userId: number;
  act: (path: string, body: object | undefined, ok: string) => Promise<boolean>; onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const valid = useMemo(() => d.marks.filter((m) => !m.voided), [d]);
  const [second, setSecond] = useState(() => hasSecondPair(valid));
  const [slots, setSlots] = useState<Slot[]>(() => initialSlots(valid, tz));
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [panel, setPanel] = useState<"" | "justificar" | "preencher">("");
  useEffect(() => { ref.current?.showModal(); }, []);

  const past = d.date < todayLocal(tz);
  const future = d.status === "futuro" || d.date > todayLocal(tz);
  const blocked = d.pending.length > 0;
  const canEdit = editable && !future && !blocked;
  const n = slots.length;
  const byKind = Object.fromEntries(d.planned.map((p) => [p.kind, p.time]));
  /** Horário da escala sugerido no campo vazio: entrada, primeiro intervalo e saída (não há sugestão para o par extra). */
  const suggest = (i: number): string | undefined =>
    second && i >= 4 ? undefined
      : i === 0 ? byKind.entrada : i === (second ? 3 : n - 1) ? byKind.saida : i === 1 ? byKind.inicio_intervalo : i === 2 ? byKind.fim_intervalo : undefined;
  const status = (s: Slot, i: number) => {
    const was = s.mark ? fmtTime(s.mark.at, tz) : "";
    if (!s.mark) return s.time ? "nova" : "";
    if (!s.time) return "removida";
    if (s.time !== was) return "alterada";
    return s.mark.kind !== slotKind(i, n, second) ? "tipo corrigido" : "";
  };
  const changes = slots.filter((s, i) => status(s, i)).length + valid.filter((m) => !slots.some((s) => s.mark === m)).length;

  const filled = slots.map((s, i) => ({ ...s, kind: slotKind(i, n, second) })).filter((s) => s.time);
  let worked = 0, pause = 0, start: number | null = null, lastOut: number | null = null;
  for (const s of filled) {
    const t = toMin(s.time);
    if (IN_KINDS.includes(s.kind)) {
      if (lastOut !== null && s.kind === "fim_intervalo") pause += t - lastOut;
      start = t;
    } else if (start !== null) {
      worked += t - start;
      lastOut = t;
      start = null;
    }
  }
  const ordered = filled.every((s, i) => i === 0 || toMin(filled[i - 1].time) < toMin(s.time));

  function setTime(i: number, v: string) {
    setError("");
    setSlots((all) => all.map((s, j) => (j === i ? { ...s, time: v } : s)));
  }
  function addSecondPair() {
    setSecond(true);
    setSlots((all) => [...all, { time: "", mark: null }, { time: "", mark: null }]);
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    const bad = slots.findIndex((s) => s.time && !/^\d{2}:\d{2}$/.test(s.time));
    if (bad >= 0) { setError(`${slotLabel(bad, n, second)}: horário inválido`); return; }
    if (!ordered) { setError("Os horários têm de estar em ordem crescente."); return; }
    if (filled.length && filled[0].kind !== "entrada") { setError("Preencha a entrada."); return; }
    if (reason.trim().length < 5) { setError("Informe o motivo da correção (pelo menos 5 letras)."); return; }
    const marks = filled.map((s) => ({ kind: s.kind, at: localToUtcIso(d.date, s.time, tz) }));
    if (await act("/treatment/day", { user_id: userId, date: d.date, marks, reason: reason.trim() }, `${fmtDay(d.date)}: ${changes} correção(ões) salva(s).`)) onClose();
  }

  return (
    <dialog ref={ref} className="day-modal" onClose={onClose} aria-labelledby="day-modal-title">
      <form id="day-edit" onSubmit={save}>
        <header className="day-modal-head">
          <div>
            <h2 id="day-modal-title">{fmtDay(d.date)} <span className={`tag ${d.status}`}>{STATUS[d.status] ?? d.status}</span></h2>
            {d.planned.length > 0 && <p className="muted small">Escala: {d.planned.map((p) => p.time).join(" · ")}</p>}
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Fechar">✕</button>
        </header>

        {blocked && (
          <p className="alert info small">
            {d.pending.map((p) => `${p.kind === "incluir" ? "Pede inclusão" : "Pede desconsiderar"} de ${p.label.toLowerCase()} às ${fmtTime(p.at, tz)}: “${p.reason}”`).join(" · ")}
            {" "}<Link to="/gestao/aprovacoes">Decida em Aprovações</Link> antes de corrigir o dia.
          </p>
        )}

        <div className="mark-grid">
          {slots.map((s, i) => {
            const st = status(s, i);
            return (
              <label key={i} className={`mark-field${st ? " changed" : ""}`}>
                <span className="mark-label">{slotLabel(i, n, second)}{st && <span className="tag mark-tag">{st}</span>}</span>
                <input inputMode="numeric" maxLength={5} value={s.time} disabled={!canEdit} placeholder={suggest(i) ?? "--:--"}
                  onChange={(e) => setTime(i, e.target.value.replace(/[^\d:]/g, ""))}
                  onBlur={(e) => setTime(i, normTime(e.target.value) || (e.target.value ? e.target.value : ""))} />
                <span className="muted small">{s.mark ? origin(s.mark) : suggest(i) && !s.time ? "Sugestão da escala" : " "}</span>
              </label>
            );
          })}
        </div>
        {canEdit && n === 4 && !second && (
          <button type="button" className="link" onClick={addSecondPair}>+ Adicionar segunda entrada e saída</button>
        )}

        <p className="day-modal-sum small">
          Trabalhadas <b>{fmtMinutes(worked)}</b>{pause > 0 && <> · Intervalo <b>{fmtMinutes(pause)}</b></>}
          {!changes && d.balance ? <> · Saldo <b className={d.balance > 0 ? "pos" : "neg"}>{sign(d.balance)}</b></> : null}
        </p>
        {!changes && d.warnings.map((w) => <p className="warn small" key={w}>⚠ {w}</p>)}
        {d.absences.map((a) => (
          <p className="small" key={a.absence_id} style={{ margin: "4px 0" }}>
            <span className={`tag ${a.status}`}>{a.status === "pending" ? "Pedido" : "Ausência"}</span> {a.label}{a.minutes ? ` (${fmtMinutes(a.minutes)})` : ""}
          </p>
        ))}

        {canEdit && changes > 0 && (
          <div className="day-modal-reason">
            <div className="quick" role="group" aria-label="Motivos comuns">
              {EDIT_REASONS.map((r) => <button type="button" key={r} className={`fchip${reason === r ? " on" : ""}`} onClick={() => setReason(r)}>{r}</button>)}
            </div>
            <label>Motivo da correção<input value={reason} maxLength={500} onChange={(e) => { setReason(e.target.value); setError(""); }} placeholder="Esqueceu de bater o retorno" /></label>
          </div>
        )}
        {error && <p className="alert error small" role="alert">{error}</p>}
      </form>
      <div className="day-modal-rest">
        {panel === "preencher" && <FillForm dates={[d.date]} userId={userId} act={act} onDone={onClose} />}
        {panel === "justificar" && <JustifyForm date={d.date} userId={userId} act={act} onDone={onClose} />}
        {d.history.length > 0 && <DayHistory events={d.history} tz={tz} />}

        <footer className="day-modal-foot">
          <div className="row">
            {canJustify && !future && <button type="button" className="link" onClick={() => setPanel(panel === "justificar" ? "" : "justificar")}>Justificar o dia</button>}
            {canEdit && past && (fillable(d) || d.warnings.length > 0) && d.status !== "justificada" && (
              <button type="button" className="link" onClick={() => setPanel(panel === "preencher" ? "" : "preencher")}>Preencher pela escala</button>
            )}
          </div>
          <div className="row">
            <button type="button" onClick={onClose}>{changes ? "Cancelar" : "Fechar"}</button>
            {canEdit && changes > 0 && <button form="day-edit" className="primary">Salvar {changes} correção(ões)</button>}
          </div>
        </footer>
      </div>
    </dialog>
  );
}

function DayHistory({ events, tz }: { events: HistoryEvent[]; tz: string }) {
  return (
    <details className="day-history">
      <summary className="small">Histórico do dia ({events.length})</summary>
      <ol>
        {events.map((e, i) => (
          <li key={i} className="small">
            <span className="muted">{fmtDateTimeMin(e.at, tz)} · {e.by ?? "Sistema"}</span>
            <span>{e.text}{e.note ? `: “${e.note}”` : ""}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}

interface FillDay { date: string; marks: { kind: string; label: string; time: string }[]; skipped: string | null }

/** Preenchimento pela escala: escolhe o motivo, confere (nada é gravado) e inclui as marcações que faltam. */
function FillForm({ dates, userId, act, onDone, title }: {
  dates: string[]; userId: number; act: (p: string, b: object | undefined, ok: string) => Promise<boolean>;
  onDone: () => void; title?: string;
}) {
  const [reason, setReason] = useState("");
  const [preview, setPreview] = useState<FillDay[] | null>(null);
  const [error, setError] = useState("");
  const body = (dry: boolean) => ({ user_id: userId, dates, reason: reason.trim(), dry_run: dry });
  const ready = (preview ?? []).filter((d) => d.marks.length > 0);
  const total = ready.reduce((n, d) => n + d.marks.length, 0);
  useEffect(() => { setPreview(null); }, [reason]);

  async function check(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      setPreview((await api<{ days: FillDay[] }>("/treatment/fill", { method: "POST", body: body(true) })).days);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro");
    }
  }

  async function confirm() {
    if (await act("/treatment/fill", body(false), `${total} marcação(ões) incluída(s) pelo horário da escala.`)) onDone();
  }

  return (
    <form className="card" style={{ marginTop: 8 }} onSubmit={check} aria-label="Preencher pela escala">
      {title && <p style={{ marginTop: 0 }}><b>{title}</b></p>}
      <p className="muted small" style={{ marginTop: 0 }}>
        Entram só as marcações que faltam, no horário da escala, como inclusões com o motivo abaixo. O que a pessoa bateu continua valendo.
      </p>
      <div className="quick" role="group" aria-label="Motivos comuns">
        {FILL_REASONS.map((r) => <button type="button" key={r} className="fchip" onClick={() => setReason(r)}>{r}</button>)}
      </div>
      <label>Motivo<input required minLength={5} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
      {error && <p className="alert error small" role="alert">{error}</p>}
      {preview && (
        <div role="status">
          {preview.length > 1 || ready.length === 0 ? (
            <ul className="plain small">
              {preview.map((d) => (
                <li key={d.date} style={{ flexDirection: "column", alignItems: "flex-start", gap: 2 }}>
                  <b>{fmtDay(d.date)}</b>
                  {d.marks.length ? <span>{d.marks.map((m) => `${m.label} ${m.time}`).join(" · ")}</span>
                    : <span className="muted">Fica de fora: {d.skipped}</span>}
                </li>
              ))}
            </ul>
          ) : (
            <p className="small">Entram: {ready[0].marks.map((m) => `${m.label} ${m.time}`).join(" · ")}</p>
          )}
        </div>
      )}
      <div className="row">
        {preview && total > 0 ? (
          <button type="button" className="primary" onClick={confirm}>Incluir {total} marcação(ões)</button>
        ) : (
          <button className="primary">Conferir</button>
        )}
        <button type="button" onClick={onDone}>Cancelar</button>
      </div>
    </form>
  );
}

function JustifyForm({ date, userId, act, onDone }: {
  date: string; userId: number; act: (p: string, b: object | undefined, ok: string) => Promise<boolean>; onDone: () => void;
}) {
  const active = useReasons().reasons.filter((r) => r.active);
  const [kind, setKind] = useState("abono");
  const [partial, setPartial] = useState(false);
  const [hours, setHours] = useState("1");
  const [reason, setReason] = useState("");
  const reasonOf = active.find((r) => r.code === kind);
  const canPartial = !!reasonOf?.partial;

  async function submit(e: FormEvent) {
    e.preventDefault();
    const ok = await act("/absences", {
      kind, user_id: userId, start_date: date, end_date: date, reason: reason.trim(),
      minutes: partial && canPartial ? Math.round(Number(hours) * 60) : null,
    }, "Dia justificado.");
    if (ok) onDone();
  }

  return (
    <form className="card" style={{ marginTop: 8 }} onSubmit={submit} aria-label="Justificar o dia">
      <label>Tipo
        <select value={kind} onChange={(e) => setKind(e.target.value)}>
          {active.map((r) => <option key={r.code} value={r.code}>{r.label}</option>)}
        </select>
      </label>
      {reasonOf && !reasonOf.paid && <p className="alert warn small">{UNPAID_NOTE}</p>}
      {canPartial && (
        <label className="check">
          <input type="checkbox" checked={partial} onChange={(e) => setPartial(e.target.checked)} />
          <span>Só parte do dia</span>
        </label>
      )}
      {partial && canPartial && <label>Horas justificadas<input type="number" min="0.25" max="12" step="0.25" value={hours} onChange={(e) => setHours(e.target.value)} /></label>}
      <label>Motivo<input required minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Sem diagnóstico nem CID" /></label>
      <p className="muted small">Para vários dias seguidos (férias, licença), use Gestão &gt; Ausências.</p>
      <div className="row"><button className="primary">Justificar</button><button type="button" onClick={onDone}>Cancelar</button></div>
    </form>
  );
}
