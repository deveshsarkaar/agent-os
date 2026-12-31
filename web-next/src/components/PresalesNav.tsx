"use client";

import Link from "next/link";

const LINKS = [
  { href: "/presales", label: "Presales hub" },
  { href: "/campaigns/cold-outreach", label: "Cold lead outreach" },
  { href: "/campaigns/lead-recycling", label: "Lead recycling" },
  { href: "/campaigns/site-visit-reminders", label: "Site visit reminders" },
  { href: "/sales-dashboard", label: "Sales dashboard" },
  { href: "/speed-to-lead", label: "Speed-to-lead" },
];

/** Shared section tabs for every presales command-centre screen. */
export default function PresalesNav({ active }: { active?: string }) {
  return (
    <nav className="suite-links ps-nav" aria-label="Presales command centre">
      {LINKS.map((item) => (
        <Link key={item.href} href={item.href} className={active === item.href ? "on" : undefined}>
          {item.label}
        </Link>
      ))}
    </nav>
  );
}
