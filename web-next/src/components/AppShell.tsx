"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

const NAV = [
  { href: "/", label: "Home", short: "Home" },
  { href: "/industries", label: "Industries", short: "Sectors" },
  { href: "/onboarding", label: "Onboarding", short: "Setup" },
  { href: "/leads", label: "Leads", short: "Leads" },
  { href: "/presales", label: "Presales", short: "Presales" },
  { href: "/reports", label: "Reports", short: "Reports" },
  { href: "/approvals", label: "Approvals", short: "Approvals" },
];

/** Presales sub-screens keep the Presales tab highlighted. */
const PRESALES_PATHS = ["/presales", "/campaigns", "/sales-dashboard", "/speed-to-lead"];

function Mark() {
  return (
    <span className="brand-mark" aria-hidden="true">
      <svg viewBox="0 0 32 32" width="22" height="22">
        <path d="M4 15.5 16 5l12 10.5" />
        <path d="M7.5 13.5V27h17V13.5" />
        <path d="M13.5 27v-8h5v8" />
      </svg>
    </span>
  );
}

export default function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const isClinic = pathname.startsWith("/clinic");
  const isActive = (href: string) => {
    if (href === "/") return pathname === "/";
    if (href === "/presales") return PRESALES_PATHS.some((p) => pathname === p || pathname.startsWith(p + "/"));
    return pathname.startsWith(href);
  };

  return (
    <div className="app">
      <header className="topbar">
        <Link href="/" className="brand" aria-label={isClinic ? "Aarogya Clinic · Agent OS home" : "Ghar Leads home"}>
          <Mark />
          <span className="brand-word">
            <b>{isClinic ? "Aarogya Clinic" : "Ghar Leads"}</b>
            <em>{isClinic ? "Clinic pack · AI Team" : "Real Estate · AI Team"}</em>
          </span>
        </Link>
        <nav className="topnav" aria-label="Main">
          {NAV.map((item) => (
            <Link key={item.href} href={item.href} className={isActive(item.href) ? "on" : undefined}>
              {item.label}
            </Link>
          ))}
          <Link href="/settings/connectors" className={isActive("/settings") ? "on" : undefined}>Settings</Link>
        </nav>
        <Link href="/settings/connectors" className="settings-link-mobile" aria-label="Settings and connectors">⚙</Link>
      </header>

      <main className="content">{children}</main>

      <nav className="tabbar" aria-label="Sections">
        {NAV.map((item) => (
          <Link key={item.href} href={item.href} className={isActive(item.href) ? "on" : undefined}>
            {item.short}
          </Link>
        ))}
      </nav>
    </div>
  );
}
