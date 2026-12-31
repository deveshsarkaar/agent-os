import type { ReactNode } from "react";

export function SkeletonRows({ rows = 4, label = "Loading live data…" }: { rows?: number; label?: string }) {
  return (
    <div className="sk-wrap" aria-busy="true" aria-live="polite">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }).map((_, i) => (
        <div className="sk-row" key={i}>
          <span className="sk sk-dot" />
          <div className="sk-lines"><span className="sk sk-line" /><span className="sk sk-line short" /></div>
        </div>
      ))}
    </div>
  );
}

export function SkeletonCards({ count = 4, label = "Loading live data…" }: { count?: number; label?: string }) {
  return (
    <div className="sk-cards" aria-busy="true" aria-live="polite">
      <span className="sr-only">{label}</span>
      {Array.from({ length: count }).map((_, i) => <div className="sk sk-card" key={i} />)}
    </div>
  );
}

export function PendingPanel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="pending-panel" role="note">
      <b><span className="badge warm">Backend pending</span> {title}</b>
      <p>{children}</p>
    </div>
  );
}

export function ErrorPanel({ title, message, onRetry }: { title: string; message: string; onRetry?: () => void }) {
  return (
    <div className="ind-state err" role="alert">
      <b>{title}</b> {message}
      {onRetry ? <div><button type="button" onClick={onRetry}>Dobara try karo</button></div> : null}
    </div>
  );
}

export function EmptyPanel({ children }: { children: ReactNode }) {
  return <div className="ind-state"><b>Kuch nahi mila.</b> {children}</div>;
}
