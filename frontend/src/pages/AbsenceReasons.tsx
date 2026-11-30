import { useState, type FormEvent } from "react";
import { api } from "../api";
import { REASON_FLAGS, type Reason } from "../reasons";

/** Gestão > Ausências > Motivos de ausência (RH e Administração): os motivos do sistema e os da empresa, com o que cada um faz. */
export default function AbsenceReasons({ reasons, onChanged, onMsg }: {
  reasons: Reason[]; onChanged: () => void; onMsg: (m: { type: "ok" | "error"; text: string }) => void;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);

  async function save(path: string, method: "POST" | "PATCH", body: object, ok: string) {
    try {
      await api(path, { method, body });
      onMsg({ type: "ok", text: ok });
      onChanged();
      return true;
    } catch (e) {
      onMsg({ type: "error", text: e instanceof Error ? e.message : "Erro" });
      return false;
    }
  }

  return (
    <details className="fold">
      <summary>Motivos de ausência</summary>
      <p className="muted small" style={{ marginTop: 0 }}>
        O que cada motivo faz no ponto: se abona o dia, se a pessoa pode pedir, se aceita parte do dia e se é dado de saúde. Crie os
        motivos da empresa (por exemplo, “Falta justificada não abonada” ou “Day off”). Um motivo nunca é apagado: desative quando não
        for mais usar, e as ausências antigas continuam com o nome.
      </p>
      <ul className="plain">
        {reasons.map((r) => (
          <li key={r.code} style={{ flexDirection: "column", alignItems: "stretch", opacity: r.active ? 1 : 0.6 }}>
            <div className="row" style={{ justifyContent: "space-between", flexWrap: "nowrap" }}>
              <span>
                <strong>{r.label}</strong>
                {!r.active && <span className="tag cancelled" style={{ marginLeft: 6 }}>Desativado</span>}
                {r.builtin && <span className="muted small"> · do sistema</span>}
              </span>
              {editing !== r.code && <button className="link" style={{ minHeight: 32 }} onClick={() => setEditing(r.code)}>Editar</button>}
            </div>
            <span className="muted small">{summary(r)}</span>
            {editing === r.code && (
              <ReasonForm initial={r} onCancel={() => setEditing(null)}
                onSave={async (body) => {
                  if (await save(`/absence-reasons/${r.code}`, "PATCH", body, `${body.label ?? r.label} salvo.`)) setEditing(null);
                }} />
            )}
          </li>
        ))}
      </ul>
      {adding ? (
        <ReasonForm onCancel={() => setAdding(false)}
          onSave={async (body) => { if (await save("/absence-reasons", "POST", body, `${body.label} criado.`)) setAdding(false); }} />
      ) : (
        <button style={{ marginTop: 8 }} onClick={() => { setAdding(true); setEditing(null); }}>Novo motivo</button>
      )}
    </details>
  );
}

function summary(r: Reason): string {
  const parts = [r.paid ? "Abona" : "Não abona (desconta as horas)"];
  parts.push(r.employee ? "a pessoa pode pedir" : "só o RH lança");
  if (r.partial) parts.push("aceita parte do dia");
  if (r.sensitive) parts.push("dado de saúde");
  if (r.absenteeism) parts.push("entra no absenteísmo");
  return parts.join(" · ");
}

type Body = Partial<Pick<Reason, "label" | "paid" | "absenteeism" | "employee" | "partial" | "sensitive" | "active">>;

function ReasonForm({ initial, onSave, onCancel }: { initial?: Reason; onSave: (b: Body) => void; onCancel: () => void }) {
  const [label, setLabel] = useState(initial?.label ?? "");
  const [flags, setFlags] = useState<Record<string, boolean>>(() => Object.fromEntries(REASON_FLAGS.map((f) => [f.key, initial ? initial[f.key] : f.key === "paid"])));
  const [active, setActive] = useState(initial?.active ?? true);
  const locked = new Set(initial?.locked ?? []);

  function submit(e: FormEvent) {
    e.preventDefault();
    const body: Body = { label: label.trim(), ...flags };
    for (const k of locked) delete (body as Record<string, unknown>)[k];
    if (initial) body.active = active;
    onSave(body);
  }

  return (
    <form className="card" style={{ marginTop: 8 }} onSubmit={submit} aria-label={initial ? `Editar ${initial.label}` : "Novo motivo"}>
      <label>Nome<input required minLength={2} maxLength={60} value={label} onChange={(e) => setLabel(e.target.value)} autoFocus={!initial} /></label>
      {REASON_FLAGS.map((f) => (
        <label className="check" key={f.key} title={locked.has(f.key) ? "Definido pela lei para este motivo" : undefined}>
          <input type="checkbox" checked={flags[f.key]} disabled={locked.has(f.key)}
            onChange={(e) => setFlags({ ...flags, [f.key]: e.target.checked })} />
          <span>{f.label}{locked.has(f.key) && " (fixo pela lei)"}<br /><span className="muted small">{f.hint}</span></span>
        </label>
      ))}
      {initial && (
        <label className="check">
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
          <span>Ativo<br /><span className="muted small">Desativado, some das opções novas; as ausências já lançadas continuam valendo.</span></span>
        </label>
      )}
      <div className="row"><button className="primary">Salvar</button><button type="button" onClick={onCancel}>Cancelar</button></div>
    </form>
  );
}
