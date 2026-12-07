import { useEffect, useRef, useState } from "react";
import { api, download } from "./api";
import { KIND_LABEL, fmtCpf, fmtDay } from "./util";

/** Comprovante de uma batida, como a API devolve (Portaria 671, art. 79). */
export interface Receipt {
  title: string; employer: string; cnpj: string; caepf_cno: string | null; workplace: string | null; inpi: string;
  employee: string; cpf: string; nsr: number; kind: string; occurred_at_local: string; hash: string;
  punch_id: number | null; pdf_available: boolean; pdf_signed: boolean;
}

/** Correções aprovadas no dia (tratamento). A marcação original nunca muda: a correção aparece ao lado dela. */
export interface Treatment {
  voided: { punch_id: number; reason: string }[];
  included: { time: string; kind: string | null; reason: string }[];
}

const NO_TREATMENT: Treatment = { voided: [], included: [] };

const W = 380; // largura lógica do ticket (px); a imagem sai em 2x
const PAD = 22;
const SANS = "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif";
const MONO = "ui-monospace, 'SFMono-Regular', Menlo, Consolas, monospace";
const INK = "#1d2420";
const SOFT = "#5d6862";

/** Quebra o texto em linhas que cabem na largura. */
export function wrap(measure: (s: string) => number, text: string, width: number): string[] {
  const out: string[] = [];
  let line = "";
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const next = line ? `${line} ${word}` : word;
    if (measure(next) <= width || !line) {
      line = next;
    } else {
      out.push(line);
      line = word;
    }
  }
  if (line) out.push(line);
  return out;
}

/** Desenha o ticket do dia e devolve o canvas, já recortado na altura certa. */
export function drawTicket(receipts: Receipt[], day: string, generatedAt: string, treatment: Treatment = NO_TREATMENT): HTMLCanvasElement {
  const scale = 2;
  const big = document.createElement("canvas");
  big.width = W * scale;
  big.height = 3000 * scale;
  const ctx = big.getContext("2d")!;
  ctx.scale(scale, scale);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, W, 3000);
  const inner = W - PAD * 2;
  let y = PAD;

  const text = (s: string, opt: { size?: number; bold?: boolean; mono?: boolean; color?: string; align?: CanvasTextAlign; gap?: number } = {}) => {
    const size = opt.size ?? 13;
    ctx.font = `${opt.bold ? "700 " : ""}${size}px ${opt.mono ? MONO : SANS}`;
    ctx.fillStyle = opt.color ?? INK;
    ctx.textAlign = opt.align ?? "left";
    ctx.textBaseline = "top";
    for (const line of wrap((t) => ctx.measureText(t).width, s, inner)) {
      ctx.fillText(line, opt.align === "center" ? W / 2 : opt.align === "right" ? W - PAD : PAD, y);
      y += size + (opt.gap ?? 5);
    }
  };
  const rule = () => {
    y += 6;
    ctx.strokeStyle = "#b9c2bd";
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(PAD, y);
    ctx.lineTo(W - PAD, y);
    ctx.stroke();
    ctx.setLineDash([]);
    y += 12;
  };
  const first = receipts[0];

  text("COMPROVANTE DE REGISTRO DE PONTO DO TRABALHADOR", { size: 14, bold: true, align: "center" });
  rule();
  text(first.employer, { bold: true });
  text(`CNPJ ${first.cnpj}`, { color: SOFT, size: 12 });
  if (first.caepf_cno) text(`CAEPF/CNO ${first.caepf_cno}`, { color: SOFT, size: 12 });
  if (first.workplace) text(`Local: ${first.workplace}`, { color: SOFT, size: 12 });
  text(`REP-P · registro INPI ${first.inpi || "—"}`, { color: SOFT, size: 12 });
  rule();
  text(first.employee, { bold: true });
  text(`CPF ${fmtCpf(first.cpf)}`, { color: SOFT, size: 12 });
  rule();
  text(new Date(`${day}T12:00:00Z`).toLocaleDateString("pt-BR", { weekday: "long", day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC" }),
    { size: 12, color: SOFT });
  y += 4;
  for (const r of receipts) {
    const time = r.occurred_at_local.slice(11);
    const voided = treatment.voided.find((v) => v.punch_id === r.punch_id);
    ctx.font = `700 20px ${MONO}`;
    ctx.fillStyle = voided ? SOFT : INK;
    ctx.textAlign = "right";
    ctx.textBaseline = "top";
    ctx.fillText(time, W - PAD, y);
    if (voided) ctx.fillRect(W - PAD - ctx.measureText(time).width, y + 10, ctx.measureText(time).width, 2); // riscado
    ctx.font = `700 15px ${SANS}`;
    ctx.textAlign = "left";
    ctx.fillText(KIND_LABEL[r.kind] ?? r.kind, PAD, y + 3);
    y += 26;
    if (voided) text(`DESCONSIDERADA no tratamento: ${voided.reason}`, { size: 12, bold: true });
    text(`NSR ${String(r.nsr).padStart(9, "0")} · ${r.occurred_at_local.slice(0, 10)}`, { size: 11, color: SOFT, mono: true });
    text(`${r.hash.slice(0, 32)} ${r.hash.slice(32)}`, { size: 10, color: SOFT, mono: true, gap: 3 });
    y += 10;
  }
  if (treatment.included.length) {
    rule();
    text("HORÁRIOS CORRIGIDOS (incluídos no tratamento)", { size: 12, bold: true });
    y += 4;
    for (const m of treatment.included) {
      ctx.font = `700 20px ${MONO}`;
      ctx.fillStyle = INK;
      ctx.textAlign = "right";
      ctx.textBaseline = "top";
      ctx.fillText(m.time, W - PAD, y);
      ctx.font = `700 15px ${SANS}`;
      ctx.textAlign = "left";
      ctx.fillText(KIND_LABEL[m.kind ?? ""] ?? m.kind ?? "Marcação", PAD, y + 3);
      y += 26;
      text(`Motivo: ${m.reason}`, { size: 11, color: SOFT });
      y += 6;
    }
  }
  rule();
  text(`Gerado em ${generatedAt}`, { size: 11, color: SOFT });
  text(first.pdf_signed
    ? "Comprovante oficial: o PDF assinado com certificado ICP-Brasil, disponível no aplicativo."
    : "Imagem para consulta. O comprovante oficial em PDF assinado (Portaria 671, art. 80) fica disponível no aplicativo quando a empresa configurar o certificado.",
  { size: 11, color: SOFT });
  y += PAD - 5;

  const out = document.createElement("canvas");
  out.width = W * scale;
  out.height = Math.ceil(y * scale);
  out.getContext("2d")!.drawImage(big, 0, 0);
  return out;
}

/** O ticket do dia num modal: imagem para salvar ou compartilhar e, quando houver, o PDF de cada batida. */
export function ReceiptTicket({ day, onClose }: { day: string; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [receipts, setReceipts] = useState<Receipt[] | null>(null);
  const [treatment, setTreatment] = useState<Treatment>(NO_TREATMENT);
  const [image, setImage] = useState<{ url: string; blob: Blob } | null>(null);
  const [error, setError] = useState("");
  const name = `comprovante-${day}.png`;

  useEffect(() => { ref.current?.showModal(); }, []);
  useEffect(() => {
    // as duas juntas: a imagem nunca sai com o horário original sem a correção
    Promise.all([api<Receipt[]>(`/receipts/day?day=${day}`), api<Treatment>(`/receipts/day/treatment?day=${day}`)])
      .then(([r, t]) => { setTreatment(t); setReceipts(r); })
      .catch((e) => setError(e instanceof Error ? e.message : "Erro"));
  }, [day]);
  useEffect(() => {
    if (!receipts?.length) return;
    const stamp = new Date().toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });
    drawTicket(receipts, day, stamp, treatment).toBlob((blob) => { if (blob) setImage({ url: URL.createObjectURL(blob), blob }); }, "image/png");
  }, [receipts, day, treatment]);
  useEffect(() => () => { if (image) URL.revokeObjectURL(image.url); }, [image]);

  const file = image ? new File([image.blob], name, { type: "image/png" }) : null;
  const canShare = !!file && !!navigator.canShare?.({ files: [file] });

  async function share() {
    try {
      await navigator.share({ files: [file!], title: "Comprovante de ponto" });
    } catch { /* a pessoa fechou o compartilhamento */ }
  }

  async function pdf(r: Receipt) {
    setError("");
    try {
      await download(`/punches/${r.punch_id}/receipt.pdf`, `comprovante-NSR${r.nsr}.pdf`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erro ao baixar o PDF");
    }
  }

  const withPdf = (receipts ?? []).filter((r) => r.pdf_available && r.punch_id);
  return (
    <dialog ref={ref} className="day-modal ticket-modal" onClose={onClose} aria-labelledby="ticket-title">
      <header className="day-modal-head">
        <h2 id="ticket-title">Comprovante · {fmtDay(day)}</h2>
        <button type="button" className="icon-btn" onClick={onClose} aria-label="Fechar">✕</button>
      </header>
      {error && <p className="alert error small" role="alert">{error}</p>}
      {receipts && receipts.length === 0 && <p className="muted">Nenhuma batida registrada neste dia.</p>}
      {receipts && receipts.length === 0 && treatment.included.length > 0 && (
        <p className="small">Incluídas no tratamento: {treatment.included.map((m) => `${KIND_LABEL[m.kind ?? ""] ?? m.kind} ${m.time}`).join(" · ")}</p>
      )}
      {!receipts && !error && <p className="muted">Carregando…</p>}
      {image && <img className="ticket-img" src={image.url} alt={`Comprovante das batidas de ${fmtDay(day)}`} />}
      {image && (
        <div className="row" style={{ marginTop: 10 }}>
          <a className="button primary" href={image.url} download={name}>Salvar imagem</a>
          {canShare && <button type="button" onClick={share}>Compartilhar</button>}
        </div>
      )}
      {withPdf.length > 0 ? (
        <p className="small" style={{ marginBottom: 0 }}>
          PDF{withPdf[0].pdf_signed ? " assinado" : " (teste)"}:{" "}
          {withPdf.map((r, i) => (
            <span key={r.nsr}>{i > 0 && " · "}<button type="button" className="link" style={{ minHeight: 32, padding: 0 }} onClick={() => pdf(r)}>
              {KIND_LABEL[r.kind] ?? r.kind} {r.occurred_at_local.slice(11, 16)}
            </button></span>
          ))}
        </p>
      ) : receipts && receipts.length > 0 && (
        <p className="muted small" style={{ marginBottom: 0 }}>Comprovante em PDF assinado: aguardando o certificado da empresa.</p>
      )}
    </dialog>
  );
}
