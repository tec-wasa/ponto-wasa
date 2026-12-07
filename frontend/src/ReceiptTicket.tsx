import { useEffect, useRef, useState } from "react";
import { api, download } from "./api";
import { KIND_LABEL, fmtCpf, fmtDay } from "./util";

/** Comprovante de uma batida, como a API devolve (Portaria 671, art. 79). */
export interface Receipt {
  title: string; employer: string; cnpj: string; caepf_cno: string | null; workplace: string | null; inpi: string;
  employee: string; cpf: string; nsr: number; kind: string; occurred_at_local: string; hash: string;
  punch_id: number | null; pdf_available: boolean; pdf_signed: boolean;
}

/** Correções aprovadas no dia (tratamento) e o cabeçalho, para o demonstrativo sair corrigido. */
export interface Treatment {
  employer: string; cnpj: string; employee: string; cpf: string;
  voided: number[];
  included: { time: string; kind: string | null }[];
}

export interface DayMark { time: string; kind: string | null; treated: boolean }

/** As batidas do dia como valem hoje, igual à folha de ponto: sem as desconsideradas, com as incluídas (marcadas com *). */
export function dayMarks(receipts: Receipt[], treatment: Treatment): DayMark[] {
  const kept = receipts.filter((r) => r.punch_id === null || !treatment.voided.includes(r.punch_id))
    .map((r) => ({ time: r.occurred_at_local.slice(11, 16), kind: r.kind as string | null, treated: false }));
  const added = treatment.included.map((m) => ({ ...m, treated: true }));
  return [...kept, ...added].sort((a, b) => a.time.localeCompare(b.time));
}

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

/** Desenha o demonstrativo do dia e devolve o canvas, já recortado na altura certa. */
export function drawTicket(marks: DayMark[], head: Treatment, day: string, generatedAt: string): HTMLCanvasElement {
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

  const text = (s: string, opt: { size?: number; bold?: boolean; color?: string; align?: CanvasTextAlign } = {}) => {
    const size = opt.size ?? 13;
    ctx.font = `${opt.bold ? "700 " : ""}${size}px ${SANS}`;
    ctx.fillStyle = opt.color ?? INK;
    ctx.textAlign = opt.align ?? "left";
    ctx.textBaseline = "top";
    for (const line of wrap((t) => ctx.measureText(t).width, s, inner)) {
      ctx.fillText(line, opt.align === "center" ? W / 2 : PAD, y);
      y += size + 5;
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

  text("DEMONSTRATIVO DE PONTO DO DIA", { size: 14, bold: true, align: "center" });
  rule();
  text(head.employer, { bold: true });
  text(`CNPJ ${head.cnpj}`, { color: SOFT, size: 12 });
  y += 6;
  text(head.employee, { bold: true });
  text(`CPF ${fmtCpf(head.cpf)}`, { color: SOFT, size: 12 });
  rule();
  text(new Date(`${day}T12:00:00Z`).toLocaleDateString("pt-BR", { weekday: "long", day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC" }),
    { size: 12, color: SOFT });
  y += 4;
  for (const m of marks) {
    ctx.fillStyle = INK;
    ctx.textBaseline = "top";
    ctx.font = `700 20px ${MONO}`;
    ctx.textAlign = "right";
    ctx.fillText(m.time + (m.treated ? "*" : " "), W - PAD, y); // o espaço mantém os horários alinhados
    ctx.font = `700 15px ${SANS}`;
    ctx.textAlign = "left";
    ctx.fillText(KIND_LABEL[m.kind ?? ""] ?? "Marcação", PAD, y + 3);
    y += 30;
  }
  rule();
  if (marks.some((m) => m.treated)) text("* horário corrigido", { size: 11, color: SOFT });
  text(`Gerado em ${generatedAt}. Apenas para consulta.`, { size: 11, color: SOFT });
  y += PAD - 5;

  const out = document.createElement("canvas");
  out.width = W * scale;
  out.height = Math.ceil(y * scale);
  out.getContext("2d")!.drawImage(big, 0, 0);
  return out;
}

/** O demonstrativo do dia num modal: imagem para salvar ou compartilhar e, quando houver, o PDF original de cada batida. */
export function ReceiptTicket({ day, onClose }: { day: string; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [receipts, setReceipts] = useState<Receipt[] | null>(null);
  const [treatment, setTreatment] = useState<Treatment | null>(null);
  const [image, setImage] = useState<{ url: string; blob: Blob } | null>(null);
  const [error, setError] = useState("");
  const name = `ponto-${day}.png`;

  useEffect(() => { ref.current?.showModal(); }, []);
  useEffect(() => {
    // as duas juntas: a imagem nunca sai com o horário original sem a correção
    Promise.all([api<Receipt[]>(`/receipts/day?day=${day}`), api<Treatment>(`/receipts/day/treatment?day=${day}`)])
      .then(([r, t]) => { setTreatment(t); setReceipts(r); })
      .catch((e) => setError(e instanceof Error ? e.message : "Erro"));
  }, [day]);
  useEffect(() => {
    if (!receipts || !treatment) return;
    const marks = dayMarks(receipts, treatment);
    if (!marks.length) return;
    const stamp = new Date().toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });
    drawTicket(marks, treatment, day, stamp).toBlob((blob) => { if (blob) setImage({ url: URL.createObjectURL(blob), blob }); }, "image/png");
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
      {receipts && treatment && dayMarks(receipts, treatment).length === 0 && <p className="muted">Nenhuma batida neste dia.</p>}
      {!receipts && !error && <p className="muted">Carregando…</p>}
      {image && <img className="ticket-img" src={image.url} alt={`Batidas de ${fmtDay(day)}`} />}
      {image && (
        <div className="row" style={{ marginTop: 10 }}>
          <a className="button primary" href={image.url} download={name}>Salvar imagem</a>
          {canShare && <button type="button" onClick={share}>Compartilhar</button>}
        </div>
      )}
      {withPdf.length > 0 ? (
        <p className="small" style={{ marginBottom: 0 }}>
          Comprovante original em PDF{withPdf[0].pdf_signed ? " assinado" : " (teste)"}:{" "}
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
