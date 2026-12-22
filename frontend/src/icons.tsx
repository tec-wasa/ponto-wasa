import type { ReactNode } from "react";

/** Ícones em traço (24×24, stroke 2, currentColor), como no design system. */
function Svg({ children }: { children: ReactNode }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {children}
    </svg>
  );
}

export const IconHome = () => <Svg><path d="M3 11l9-8 9 8" /><path d="M5 10v10h14V10" /></Svg>;
export const IconList = () => <Svg><path d="M8 6h13M8 12h13M8 18h13" /><path d="M3 6h.01M3 12h.01M3 18h.01" /></Svg>;
export const IconPeople = () => <Svg><circle cx="9" cy="8" r="3.5" /><path d="M2.5 20c0-3.6 2.9-6 6.5-6s6.5 2.4 6.5 6" /><path d="M16 4.6a3.5 3.5 0 010 6.8M18 14.3c2 .8 3.5 2.6 3.5 5.7" /></Svg>;
export const IconBars = () => <Svg><path d="M5 21V11M12 21V4M19 21v-7" /></Svg>;
export const IconMore = () => <Svg><path d="M4 6h16M4 12h16M4 18h16" /></Svg>;
export const IconSun = () => <Svg><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></Svg>;
export const IconMoon = () => <Svg><path d="M21 12.8A9 9 0 1111.2 3a7 7 0 009.8 9.8z" /></Svg>;
export const IconClock = () => <Svg><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></Svg>;

export const IconDash = () => <Svg><rect x="3" y="3" width="7.5" height="9" rx="2" /><rect x="13.5" y="3" width="7.5" height="5" rx="2" /><rect x="13.5" y="11" width="7.5" height="10" rx="2" /><rect x="3" y="15" width="7.5" height="6" rx="2" /></Svg>;
export const IconCheck = () => <Svg><circle cx="12" cy="12" r="9" /><path d="M8 12.5l3 3 5-6" /></Svg>;
export const IconWrench = () => <Svg><path d="M14.5 6.5a4 4 0 005 5L10 21a2.1 2.1 0 01-3-3z" /><path d="M14.5 6.5l3-3a4 4 0 00-1 5" /></Svg>;
export const IconAlert = () => <Svg><path d="M12 3.5l9.5 16.5h-19z" /><path d="M12 10v4M12 17.3v.2" /></Svg>;
export const IconDoc = () => <Svg><path d="M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8z" /><path d="M14 3v5h5M9 13h6M9 17h6" /></Svg>;
export const IconSign = () => <Svg><path d="M3 17c2-5 3.5-9 5-9 2 0-1 8 1 8 1.5 0 2-3 3.5-3s1 3 3 3c1 0 1.8-.8 2.5-2" /><path d="M3 21h18" /></Svg>;
export const IconHourglass = () => <Svg><path d="M6 3h12M6 21h12" /><path d="M7 3c0 5 5 6 5 9s-5 4-5 9M17 3c0 5-5 6-5 9s5 4 5 9" /></Svg>;
export const IconCalOff = () => <Svg><rect x="3.5" y="5" width="17" height="15.5" rx="2.5" /><path d="M8 3v4M16 3v4M3.5 10h17M9.5 14.5l5 3.5M14.5 14.5l-5 3.5" /></Svg>;
export const IconMoney = () => <Svg><rect x="2.5" y="6" width="19" height="12" rx="2.5" /><circle cx="12" cy="12" r="2.8" /><path d="M6 9.5v.1M18 14.5v.1" /></Svg>;
export const IconUsersCog = () => <Svg><circle cx="10" cy="8" r="3.5" /><path d="M3 20c.5-3.6 3.2-5.5 7-5.5 1.2 0 2.2.2 3.2.5" /><circle cx="18" cy="17" r="2.2" /><path d="M18 12.800v1.100M18 20.100v1.100M21.6 14.900l-1 .55M15.4 19.050l-1 .55M21.6 19.100l-1-.55M15.4 14.950l-1-.55" /></Svg>;
export const IconBuilding = () => <Svg><path d="M4 21V5a2 2 0 012-2h8a2 2 0 012 2v16M16 9h2a2 2 0 012 2v10M2.5 21h19M8 7h4M8 11h4M8 15h4" /></Svg>;
export const IconInbox = () => <Svg><path d="M4 13l2.4-7.200A2 2 0 018.3 4.500h7.400a2 2 0 011.9 1.300L20 13" /><path d="M4 13v5a2 2 0 002 2h12a2 2 0 002-2v-5h-5l-1.2 2h-4.600L9 13z" /></Svg>;
export const IconPen = () => <Svg><path d="M4 20h4L19 9a2.8 2.8 0 00-4-4L4 16z" /><path d="M13.5 6.500l4 4" /></Svg>;
export const IconCollapse = () => <Svg><path d="M13 7l-5 5 5 5M19 7l-5 5 5 5" /></Svg>;
export const IconBrief = () => <Svg><rect x="3" y="7" width="18" height="13" rx="2.5" /><path d="M8.5 7V5.500A1.5 1.5 0 0110 4h4a1.5 1.5 0 011.5 1.500V7M3 13h18" /></Svg>;
export const IconUser = () => <Svg><circle cx="12" cy="8" r="4" /><path d="M4 21c.7-4 3.8-6 8-6s7.3 2 8 6" /></Svg>;
export const IconHelp = () => <Svg><circle cx="12" cy="12" r="9" /><path d="M9.5 9.500a2.5 2.5 0 113.5 2.300c-.7.4-1 .9-1 1.700M12 17v.2" /></Svg>;
export const IconLogout = () => <Svg><path d="M10 4H6a2 2 0 00-2 2v12a2 2 0 002 2h4M15 8l4 4-4 4M19 12H9" /></Svg>;
export const IconChevRight = () => <Svg><path d="M9 6l6 6-6 6" /></Svg>;
export const IconMenu = () => <Svg><path d="M4 7h16M4 12h16M4 17h16" /></Svg>;
