import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";
import { api } from "./api";
import type { NavItem } from "./App";
import { IconBrief, IconBuilding, IconClock, IconCollapse, IconLogout, IconUser } from "./icons";
import type { Company, User } from "./types";
import { ROLE_LABEL, initials } from "./util";

/** Ordem dos grupos do menu lateral; cada item da área diz a que grupo pertence (`NavItem.group`). */
const GROUP_ORDER = ["Meu ponto", "Operação", "Pessoas", "Fechamento", "Administração"];

const KEY = "ponto.sidebar";
export const PENDING_EVENT = "ponto:pending";

/** Quantos pedidos (ajustes e ausências) aguardam decisão: o número do item "Aprovações" no menu. Só para quem aprova. */
export function usePendingApprovals(enabled: boolean, where: string): number {
  const [n, setN] = useState(0);
  useEffect(() => {
    if (!enabled) { setN(0); return; }
    let alive = true;
    const load = () => {
      Promise.all([api<unknown[]>("/adjustments?status=pending"), api<unknown[]>("/absences?status=pending")])
        .then(([a, b]) => { if (alive) setN(a.length + b.length); })
        .catch(() => undefined); // sem número: o menu segue funcionando
    };
    load();
    const t = setInterval(load, 90_000);
    window.addEventListener(PENDING_EVENT, load);
    return () => { alive = false; clearInterval(t); window.removeEventListener(PENDING_EVENT, load); };
  }, [enabled, where]);
  return n;
}
const readCollapsed = (): boolean => {
  try {
    const v = localStorage.getItem(KEY);
    if (v !== null) return v === "1";
  } catch { /* sem armazenamento: usa o padrão */ }
  return window.innerWidth < 1180; // telas médias começam recolhidas
};

/** Estado do menu: recolhido (faixa de ícones) ou aberto, lembrado neste aparelho; e a gaveta do celular. */
export function useSidebar() {
  const [collapsed, setCollapsedState] = useState(readCollapsed);
  const [drawer, setDrawer] = useState(false);
  const setCollapsed = (v: boolean) => {
    setCollapsedState(v);
    try { localStorage.setItem(KEY, v ? "1" : "0"); } catch { /* sem armazenamento */ }
  };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = document.activeElement as HTMLElement | null;
      if (e.key !== "[" || e.ctrlKey || e.metaKey || e.altKey) return;
      if (el && /^(input|textarea|select)$/i.test(el.tagName)) return;
      if (el?.isContentEditable) return;
      setCollapsedState((c) => {
        try { localStorage.setItem(KEY, c ? "0" : "1"); } catch { /* sem armazenamento */ }
        return !c;
      });
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  return { collapsed, setCollapsed, drawer, setDrawer };
}

interface Props {
  items: NavItem[];
  area: "mine" | "mgmt";
  both: boolean;
  user: User;
  company: Company;
  collapsed: boolean;
  onToggle: () => void;
  drawer: boolean;
  onClose: () => void;
  onLogout: () => void;
  badges?: Record<string, number>; // número de pendências por item do menu (chave = endereço)
}

export default function Sidebar({ items, area, both, user, company, collapsed, onToggle, drawer, onClose, onLogout, badges = {} }: Props) {
  const tip = useRef<HTMLDivElement>(null);
  const [tipText, setTipText] = useState("");

  // Com o menu recolhido, o nome da tela aparece ao passar o mouse (ou ao focar com o teclado) no ícone.
  useEffect(() => {
    const show = (el: HTMLElement) => {
      const t = tip.current;
      if (!t || !collapsed) return;
      setTipText(el.dataset.tip ?? "");
      const r = el.getBoundingClientRect();
      t.style.top = `${r.top + r.height / 2}px`;
      t.style.left = `${r.right + 12}px`;
      t.classList.add("show");
    };
    const hide = () => tip.current?.classList.remove("show");
    const over = (e: Event) => {
      const el = (e.target as HTMLElement).closest<HTMLElement>("[data-tip]");
      if (el) show(el); else hide();
    };
    const root = document.getElementById("sidebar");
    root?.addEventListener("mouseover", over);
    root?.addEventListener("focusin", over);
    root?.addEventListener("mouseleave", hide);
    root?.addEventListener("focusout", hide);
    return () => {
      root?.removeEventListener("mouseover", over);
      root?.removeEventListener("focusin", over);
      root?.removeEventListener("mouseleave", hide);
      root?.removeEventListener("focusout", hide);
    };
  }, [collapsed]);
  useEffect(() => { if (!collapsed) tip.current?.classList.remove("show"); }, [collapsed]);

  const groups = GROUP_ORDER.map((g) => ({ label: g, items: items.filter((i) => (i.group ?? "Meu ponto") === g) })).filter((g) => g.items.length);
  const funcs = (user.roles ?? [user.role]).filter((r) => r !== "auditor").map((r) => ROLE_LABEL[r]);
  const role = funcs.length ? funcs.join(" · ") : ROLE_LABEL[user.role];

  return (
    <>
      <aside id="sidebar" className={`sidebar ${drawer ? "open" : ""}`} aria-label="Menu principal">
        <div className="sb-head">
          <Link to={area === "mgmt" ? "/gestao" : "/"} className="brand" aria-label="Ponto: início" onClick={onClose}>
            <span className="logo" aria-hidden="true"><IconClock /></span><span className="brand-text">Ponto</span>
          </Link>
          <button className="icon-btn collapse-btn" onClick={onToggle} aria-expanded={!collapsed} aria-controls="sb-nav"
            aria-label={collapsed ? "Expandir o menu" : "Recolher o menu"} data-tip={collapsed ? "Expandir o menu ( [ )" : "Recolher o menu ( [ )"}>
            <IconCollapse />
          </button>
        </div>

        {both && (
          <div className="area" role="group" aria-label="Área">
            <Link to="/gestao" className={area === "mgmt" ? "on" : ""} aria-current={area === "mgmt" ? "page" : undefined} data-tip="Gestão" onClick={onClose}>
              <IconBrief /><span>Gestão</span>
            </Link>
            <Link to="/" className={area === "mine" ? "on" : ""} aria-current={area === "mine" ? "page" : undefined} data-tip="Meu ponto" onClick={onClose}>
              <IconUser /><span>Meu ponto</span>
            </Link>
          </div>
        )}

        <nav id="sb-nav" className="sb-nav" aria-label="Navegação principal">
          {groups.map((g) => (
            <div className="grp" key={g.label}>
              <div className="grp-label">{g.label}</div>
              {g.items.map((i) => (
                <NavLink key={i.to} to={i.to} end={i.end} className="item" data-tip={badges[i.to] ? `${i.label} · ${badges[i.to]}` : i.label} onClick={onClose}>
                  {i.ico}<span className="label">{i.label}</span>
                  {badges[i.to] > 0 && <span className="badge" aria-label={`${badges[i.to]} aguardando`}>{badges[i.to]}</span>}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>

        <div className="sb-foot">
          <div className="company" data-tip={company.name}>
            <span className="co-ico" aria-hidden="true"><IconBuilding /></span>
            <span className="co-text"><small>Empresa</small><b>{company.name}</b></span>
          </div>
          <div className="user">
            <Link to="/conta" className="avatar" aria-label={`Minha conta: ${user.name}`} data-tip={`Minha conta · ${user.name}`} onClick={onClose}>{initials(user.name)}</Link>
            <Link to="/conta" className="who" onClick={onClose}><b>{user.name}</b><small>{role}</small></Link>
            <button className="icon-btn logout" onClick={onLogout} aria-label="Sair" data-tip="Sair"><IconLogout /></button>
          </div>
        </div>
      </aside>
      {drawer && <div className="scrim" onClick={onClose} aria-hidden="true" />}
      <div className="tip" ref={tip} role="tooltip">{tipText}</div>
    </>
  );
}

export function Crumbs({ area, title }: { area: string; title: string }): ReactNode {
  return (
    <div className="crumbs" aria-label="Você está em">
      <span>{area}</span><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg><b>{title}</b>
    </div>
  );
}
