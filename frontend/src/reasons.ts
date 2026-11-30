import { useCallback, useEffect, useState } from "react";
import { api } from "./api";

/** Motivo de ausência da empresa (Gestão > Ausências > Motivos). `code` é o que fica gravado na ausência. */
export interface Reason {
  code: string; label: string; paid: boolean; absenteeism: boolean; employee: boolean; partial: boolean; sensitive: boolean;
  active: boolean; builtin: boolean; locked: string[];
}

export const REASON_FLAGS: { key: "paid" | "absenteeism" | "employee" | "partial" | "sensitive"; label: string; hint: string }[] = [
  { key: "paid", label: "Abona", hint: "A jornada do dia deixa de ser exigida. Sem abono, o dia fica justificado, mas as horas são descontadas e o dia vai para a folha como falta (sem perder o DSR)." },
  { key: "employee", label: "Colaborador pode pedir", hint: "Aparece em Solicitações e vai para aprovação. Sem isso, só o RH lança." },
  { key: "partial", label: "Aceita parte do dia", hint: "Permite lançar só algumas horas de um dia (consulta, saída antecipada)." },
  { key: "sensitive", label: "Dado de saúde", hint: "Motivo e anexo ficam só para a pessoa e o RH; o gestor vê só o período (LGPD, art. 11)." },
  { key: "absenteeism", label: "Entra no absenteísmo", hint: "Conta no índice de absenteísmo." },
];

/** Os motivos da empresa; `reload` depois de editar. */
export function useReasons() {
  const [reasons, setReasons] = useState<Reason[]>([]);
  const reload = useCallback(() => api<Reason[]>("/absence-reasons").then(setReasons).catch(() => undefined), []);
  useEffect(() => { void reload(); }, [reload]);
  return { reasons, reload };
}

/** Aviso mostrado ao escolher um motivo que não abona. */
export const UNPAID_NOTE = "Este motivo não abona: o dia fica justificado, mas as horas são descontadas e o dia vai para a folha como falta.";
