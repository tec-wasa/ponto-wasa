import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAuth } from "./auth";
import {
  IconAlert, IconBars, IconBuilding, IconCalOff, IconCheck, IconClock, IconDash, IconDoc, IconHelp, IconHome, IconHourglass, IconInbox,
  IconList, IconMenu, IconMoney, IconMoon, IconMore, IconPen, IconPeople, IconSign, IconSun, IconUsersCog, IconWrench,
} from "./icons";
import Sidebar, { Crumbs, usePendingApprovals, useSidebar } from "./Sidebar";
import Account from "./pages/Account";
import Cadastros, { Empresa } from "./pages/Admin";
import Approvals from "./pages/Approvals";
import MyBank, { TeamBank } from "./pages/Bank";
import Diagnostic from "./pages/Diagnostic";
import { Privacy, Terms } from "./pages/Legal";
import Help from "./pages/Help";
import Inconsistencies from "./pages/Inconsistencies";
import Payroll from "./pages/Payroll";
import Signatures from "./pages/Signatures";
import TeamSignatures from "./pages/TeamSignatures";
import Login from "./pages/Login";
import Mirror from "./pages/Mirror";
import More from "./pages/More";
import MyRequests from "./pages/MyRequests";
import Punch from "./pages/Punch";
import Reports from "./pages/Reports";
import Team from "./pages/Team";
import TeamAbsences from "./pages/TeamAbsences";
import Treatment from "./pages/Treatment";
import { runSync } from "./sync";
import { applyTheme, currentTheme } from "./theme";
import type { Permission, User } from "./types";

function useOnline() {
  const [online, setOnline] = useState(navigator.onLine);
  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => {
      window.removeEventListener("online", on);
      window.removeEventListener("offline", off);
    };
  }, []);
  return online;
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  return ((parts[0]?.[0] ?? "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

function ThemeToggle() {
  const [theme, setTheme] = useState(currentTheme());
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button className="icon-btn" aria-label={next === "dark" ? "Mudar para o tema escuro" : "Mudar para o tema claro"}
      onClick={() => { applyTheme(next); setTheme(next); }}>
      {theme === "dark" ? <IconMoon /> : <IconSun />}
    </button>
  );
}

export interface NavItem {
  to: string; label: string; hint: string;
  icon?: ReactNode; // só as telas que viram aba no celular
  ico: ReactNode; // ícone do menu lateral
  group?: string; // grupo do menu lateral
  end?: boolean;
}

/** Os itens de cada área, conforme as permissões. É a única definição de menu (desktop, abas do celular e "Mais"). */
export function areaItems(can: (p: Permission) => boolean) {
  const mine: NavItem[] = can("punch") ? [
    { to: "/", label: "Ponto", hint: "Registrar entrada, intervalo e saída", icon: <IconHome />, ico: <IconClock />, group: "Meu ponto", end: true },
    { to: "/registros", label: "Registros", hint: "Espelho do mês e comprovantes", icon: <IconList />, ico: <IconList />, group: "Meu ponto" },
    { to: "/solicitacoes", label: "Solicitações", hint: "Corrigir marcação, atestado ou abono", icon: <IconClock />, ico: <IconInbox />, group: "Meu ponto" },
    { to: "/banco", label: "Banco de horas", hint: "Saldo e extrato", ico: <IconHourglass />, group: "Meu ponto" },
    { to: "/assinaturas", label: "Assinar folha", hint: "Folha de ponto do mês para conferir e assinar", ico: <IconPen />, group: "Meu ponto" },
  ] : [];
  const team = can("team.view");
  const empresa = [
    can("closing.view") && "fechamento", (can("fiscal.export") || can("integrity.view")) && "fiscalização",
    can("company.settings") && "configurações", can("audit.view") && "auditoria",
  ].filter(Boolean) as string[];
  const mgmt: NavItem[] = [
    ...(team ? [{ to: "/gestao", label: "Painel", hint: "Quem está trabalhando agora", icon: <IconPeople />, ico: <IconDash />, group: "Operação", end: true }] : []),
    ...(can("approvals") ? [{ to: "/gestao/aprovacoes", label: "Aprovações", hint: "Ajustes e ausências aguardando decisão", icon: <IconClock />, ico: <IconCheck />, group: "Operação" }] : []),
    ...(team ? [{ to: "/gestao/espelhos", label: "Espelhos", hint: "Espelho de ponto de cada pessoa", icon: <IconList />, ico: <IconDoc />, group: "Pessoas" }] : []),
    ...(team ? [{ to: "/gestao/assinaturas", label: "Assinaturas", hint: "Quem assinou a folha do mês, quem discordou e quem falta", ico: <IconSign />, group: "Pessoas" }] : []),
    ...(can("approvals") ? [{ to: "/gestao/tratamento", label: "Tratamento", hint: "Corrigir o ponto do mês de cada pessoa", ico: <IconWrench />, group: "Operação" }] : []),
    ...(team ? [{ to: "/gestao/inconsistencias", label: "Inconsistências", hint: "Falta, intervalo, 11 h entre jornadas, 7º dia, horas extras", ico: <IconAlert />, group: "Operação" }] : []),
    ...(team ? [{ to: "/gestao/banco", label: "Banco de horas", hint: "Saldos e lançamentos", ico: <IconHourglass />, group: "Pessoas" }] : []),
    ...(team ? [{ to: "/gestao/ausencias", label: "Ausências", hint: "Atestados, férias, licenças e afastamentos", ico: <IconCalOff />, group: "Pessoas" }] : []),
    ...(can("closing.manage") ? [{ to: "/gestao/folha", label: "Folha de pagamento", hint: "Horas extras, noturno, faltas e DSR para a Domínio, a Alterdata ou CSV", ico: <IconMoney />, group: "Fechamento" }] : []),
    ...(team ? [{ to: "/gestao/relatorios", label: "Relatórios", hint: "Fechamento mensal, banco de horas, ausências", icon: <IconBars />, ico: <IconBars />, group: "Fechamento" }] : []),
    ...(can("people.list") && (can("people.manage") || can("kiosks.view")) ? [{ to: "/gestao/cadastros", label: "Cadastros", hint: "Pessoas, jornadas e centrais", ico: <IconUsersCog />, group: "Administração" }] : []),
    ...(empresa.length ? [{ to: "/gestao/empresa", label: "Empresa", hint: empresa.join(", ").replace(/^./, (c) => c.toUpperCase()), ico: <IconBuilding />, group: "Administração" }] : []),
  ];
  return { mine, mgmt };
}

const NEUTRAL_TITLE: Record<string, string> = {
  "/mais": "Mais", "/conta": "Minha conta", "/ajuda": "Ajuda", "/diagnostico": "Diagnóstico", "/privacidade": "Privacidade", "/termos": "Termos de uso",
};

function TopBar({ user, title, area, onMenu }: { user: User; title: string; area: string; onMenu: () => void }) {
  return (
    <header className="topbar">
      <button className="icon-btn mob-only" onClick={onMenu} aria-label="Abrir o menu"><IconMenu /></button>
      <Link to="/" className="wordmark mob-only">Ponto</Link>
      <Crumbs area={area} title={title} />
      <span className="grow" />
      <div className="topbar-actions">
        <Link to="/ajuda" className="icon-btn help-btn" aria-label="Ajuda: manual do aplicativo" title="Ajuda"><IconHelp /></Link>
        <ThemeToggle />
        <NavLink to="/conta" className="avatar mob-only" aria-label={`Minha conta: ${user.name}`}>{initials(user.name)}</NavLink>
      </div>
    </header>
  );
}

export default function App() {
  const { user, company, loading, logout, restriction, can } = useAuth();
  const online = useOnline();
  const location = useLocation();
  const uid = user?.id;
  const punches = can("punch");
  const ready = !!company && !restriction;
  const lastArea = useRef<"mine" | "mgmt">("mine"); // "Mais", "Minha conta" e "Diagnóstico" ficam na área de onde a pessoa veio
  const sb = useSidebar();
  const pendingApprovals = usePendingApprovals(can("approvals") && !restriction && !!user, location.pathname);
  const closeDrawer = sb.setDrawer;
  useEffect(() => closeDrawer(false), [location.pathname, closeDrawer]); // a gaveta do celular fecha ao trocar de tela

  // Marcações feitas sem internet: enviadas ao voltar a rede, ao abrir o app e a cada 30 s enquanto houver conexão.
  useEffect(() => {
    if (!uid || !ready || !punches) return;
    const go = () => void runSync(uid).catch(() => undefined);
    go();
    const t = setInterval(go, 30_000);
    window.addEventListener("online", go);
    document.addEventListener("visibilitychange", go);
    return () => {
      clearInterval(t);
      window.removeEventListener("online", go);
      document.removeEventListener("visibilitychange", go);
    };
  }, [uid, ready, punches]);

  if (loading) return <p className="center muted" role="status">Carregando…</p>;
  if (!user) {
    return (
      <Routes>
        <Route path="/diagnostico" element={<Diagnostic />} />
        <Route path="/privacidade" element={<Privacy />} />
        <Route path="/termos" element={<Terms />} />
        <Route path="/ajuda" element={<Help />} />
        <Route path="*" element={<Login />} />
      </Routes>
    );
  }

  if (restriction) {
    // Pendência de segurança (senha temporária ou 2FA exigido): só a tela de conta, até resolver.
    return (
      <div className="shell plain">
        <header className="topbar">
          <span className="wordmark">Ponto</span>
          <div className="topbar-actions"><ThemeToggle /><button className="link" onClick={logout}>Sair</button></div>
        </header>
        <main><Account /></main>
      </div>
    );
  }

  if (!company) return <p className="center muted" role="status">Carregando…</p>; // nunca renderiza as telas sem a empresa

  const { mine, mgmt } = areaItems(can);
  const both = mine.length > 0 && mgmt.length > 0;
  const path = location.pathname;
  const neutral = ["/mais", "/conta", "/diagnostico", "/privacidade", "/termos", "/ajuda"].includes(path);
  const area: "mine" | "mgmt" = mine.length === 0 ? "mgmt" : mgmt.length === 0 ? "mine"
    : neutral ? lastArea.current : path.startsWith("/gestao") ? "mgmt" : "mine";
  lastArea.current = area;
  const items = area === "mgmt" ? mgmt : mine;
  const home = mine.length ? "/" : mgmt[0]?.to ?? "/conta";
  // Celular: as três primeiras telas da área viram abas; o resto fica em "Mais".
  const tabs = items.filter((i) => i.icon).slice(0, 3);
  const moreActive = !tabs.some((t) => (t.end ? path === t.to : path.startsWith(t.to)));

  const current = items
    .filter((i) => (i.end ? path === i.to : path === i.to || path.startsWith(`${i.to}/`)))
    .sort((x, y) => y.to.length - x.to.length)[0];
  const title = current?.label ?? NEUTRAL_TITLE[path] ?? "Ponto";

  return (
    <div className={`shell has-sb ${sb.collapsed ? "is-collapsed" : ""}`}>
      <Sidebar items={items} area={area} both={both} user={user} company={company} collapsed={sb.collapsed}
        badges={{ "/gestao/aprovacoes": pendingApprovals }} onToggle={() => sb.setCollapsed(!sb.collapsed)} drawer={sb.drawer} onClose={() => sb.setDrawer(false)} onLogout={logout} />
      <div className="main-col">
      <TopBar user={user} title={title} area={area === "mgmt" ? "Gestão" : "Meu ponto"} onMenu={() => sb.setDrawer(true)} />
      {!online && punches && area === "mine" && (
        <p className="banner" role="status">
          Sem conexão. Você ainda pode registrar ponto: a marcação fica guardada e é enviada quando a internet voltar.
        </p>
      )}
      {!online && area === "mgmt" && <p className="banner" role="status">Sem conexão: as informações da gestão podem estar desatualizadas.</p>}
      <main>
        <Routes>
          {punches && <Route path="/" element={<Punch online={online} />} />}
          {punches && <Route path="/registros" element={<Mirror mode="self" />} />}
          {punches && <Route path="/solicitacoes" element={<MyRequests />} />}
          {punches && <Route path="/banco" element={<MyBank />} />}
          {punches && <Route path="/assinaturas" element={<Signatures />} />}
          {can("team.view") && <Route path="/gestao" element={<Team />} />}
          {can("approvals") && <Route path="/gestao/aprovacoes" element={<Approvals />} />}
          {can("team.view") && <Route path="/gestao/espelhos" element={<Mirror mode="team" />} />}
          {can("team.view") && <Route path="/gestao/assinaturas" element={<TeamSignatures />} />}
          {can("approvals") && <Route path="/gestao/tratamento" element={<Treatment />} />}
          {can("team.view") && <Route path="/gestao/inconsistencias" element={<Inconsistencies />} />}
          {can("team.view") && <Route path="/gestao/banco" element={<TeamBank />} />}
          {can("team.view") && <Route path="/gestao/ausencias" element={<TeamAbsences />} />}
          {can("team.view") && <Route path="/gestao/relatorios" element={<Reports />} />}
          {can("closing.manage") && <Route path="/gestao/folha" element={<Payroll />} />}
          {mgmt.some((i) => i.to === "/gestao/cadastros") && <Route path="/gestao/cadastros" element={<Cadastros />} />}
          {mgmt.some((i) => i.to === "/gestao/empresa") && <Route path="/gestao/empresa" element={<Empresa />} />}
          <Route path="/conta" element={<Account />} />
          <Route path="/ajuda" element={<Help />} />
          <Route path="/diagnostico" element={<Diagnostic />} />
          <Route path="/privacidade" element={<Privacy />} />
          <Route path="/termos" element={<Terms />} />
          <Route path="/mais" element={<More items={items.filter((i) => !tabs.includes(i))} area={area} both={both} onLogout={logout} />} />
          {/* endereços antigos */}
          <Route path="/espelho" element={<Navigate to={punches ? "/registros" : "/gestao/espelhos"} replace />} />
          <Route path="/ajustes" element={<Navigate to={can("approvals") && !punches ? "/gestao/aprovacoes" : "/solicitacoes"} replace />} />
          <Route path="/ausencias" element={<Navigate to={punches ? "/solicitacoes?tipo=ausencia" : "/gestao/ausencias"} replace />} />
          <Route path="/equipe" element={<Navigate to="/gestao" replace />} />
          <Route path="/relatorios" element={<Navigate to="/gestao/relatorios" replace />} />
          <Route path="/admin" element={<Navigate to="/gestao/cadastros" replace />} />
          <Route path="*" element={<Navigate to={home} replace />} />
        </Routes>
      </main>
      <nav className="tabbar" aria-label="Navegação principal">
        {tabs.map((t) => <NavLink key={t.to} to={t.to} end={t.end}>{t.icon}{t.label}</NavLink>)}
        <NavLink to="/mais" className={moreActive ? "active" : ""}><IconMore />Mais</NavLink>
      </nav>
      </div>
    </div>
  );
}
