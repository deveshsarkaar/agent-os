"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import type { Industry } from "@/lib/types";

function errText(reason: unknown): string {
  if (reason instanceof Error) return reason.message;
  return String(reason);
}

function initials(name: string): string {
  return name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part[0] || "")
    .join("")
    .toUpperCase() || "AI";
}

export default function IndustriesView() {
  const [items, setItems] = useState<Industry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");

  const load = useCallback(async () => {
    setError(null);
    try {
      const rows = await api.industries();
      const sorted = rows
        .filter((row) => row && row.slug)
        .slice()
        .sort((a, b) => String(a.name || a.slug).localeCompare(String(b.name || b.slug)));
      setItems(sorted);
    } catch (e) {
      setError(errText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const q = query.trim().toLowerCase();
  const filtered = useMemo(() => {
    const rows = items ?? [];
    if (!q) return rows;
    return rows.filter((row) =>
      [row.name, row.slug, row.summary || ""].some((value) => String(value).toLowerCase().includes(q))
    );
  }, [items, q]);

  const countText = items === null
    ? "Loading industries…"
    : filtered.length + (filtered.length === 1 ? " industry" : " industries") + (q ? " mili" : "");

  return (
    <div className="page industries-page">
      <div className="page-head">
        <div>
          <span className="kicker">Har industry ka apna AI office</span>
          <h1>Apni industry chuno</h1>
          <p>Ek industry select karo aur uska office kholo — wahi departments, wahi agents aur wahi live team jo us kaam ke liye bani hai.</p>
        </div>
        <Link className="btn primary" href="/onboarding">Apna office banao →</Link>
      </div>

      <label className="ind-search" htmlFor="wnIndSearch">
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="M20 20l-3.5-3.5" /></svg>
        <input
          id="wnIndSearch"
          type="search"
          placeholder="Industry dhundo — jaise clinic, retail, legal"
          autoComplete="off"
          aria-label="Search industry"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </label>

      <div className="ind-meta">
        <span aria-live="polite">{countText}</span>
        <span>Tap karke onboarding me pack kholo</span>
      </div>

      {error ? (
        <div className="ind-state err">
          <b>Industry list load nahi hui.</b> {error}
          <button type="button" onClick={() => void load()}>Dobara try karo</button>
        </div>
      ) : null}

      {!error && items === null ? (
        <div className="ind-state"><span className="spinner" aria-hidden="true" /> <span>Industry list load ho rahi hai...</span></div>
      ) : null}

      {!error && items !== null && items.length === 0 ? (
        <div className="ind-state"><b>Abhi koi industry list nahi hai.</b> Backend se /api/industries khaali aaya.</div>
      ) : null}

      {!error && items !== null && items.length > 0 && filtered.length === 0 ? (
        <div className="ind-state"><b>Koi match nahi.</b> Doosra naam try karo.</div>
      ) : null}

      {!error && filtered.length > 0 ? (
        <div className="ind-grid">
          {filtered.map((item) => {
            const name = item.name || item.slug;
            const packParam = item.pack_key || item.slug;
            return (
              <Link key={item.slug} className="ind-card" href={"/onboarding?pack=" + encodeURIComponent(packParam)}>
                <span className="ind-ini" aria-hidden="true">{initials(name)}</span>
                <h2>{name}</h2>
                <p>{item.summary || "Apna AI office aur live team."}</p>
                <span className="ind-open">Apna office banao
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6" /></svg>
                </span>
              </Link>
            );
          })}
        </div>
      ) : null}

      <section className="ind-cta-card" aria-label="Apna office banao">
        <div>
          <h2>Apni industry mil gayi?</h2>
          <p>Ab apne business ka naam do aur apna AI office taiyar karo — industry pehle se selected rahegi, aur baaki steps optional hain.</p>
        </div>
        <Link className="btn primary" href="/onboarding">Apna office banao →</Link>
      </section>

      <p className="ind-foot">Cards seedha live <b>/api/industries</b> se aate hain. Koi number yahan invent nahi kiya gaya.</p>
    </div>
  );
}
