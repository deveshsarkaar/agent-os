"""PII retention policy engine (M7).

Per-category retention windows over the tables that hold personal
data. Two actions:

* ``anonymize`` — scrub the PII fields in place, keep the row (lead
  history/FKs and aggregate counts survive; the person does not).
  Already-scrubbed rows are excluded from later reports, so runs are
  idempotent.
* ``delete`` — remove the row (leaf/log tables only).

Safety contract, in order of importance:

1. **Dry-run is the default everywhere.** :func:`purge` changes
   nothing unless called with ``execute=True``; the CLI likewise
   needs ``--execute``. There is no scheduler hook in this module —
   wiring it to cron is an explicit operator decision.
2. **Tenant-scoped.** Purge requires one ``tenant_id``; there is no
   all-tenants purge path. Reports can cover one tenant or, read-only,
   every tenant.
3. **Audit-logged.** An executed purge writes one ``AuditEvent`` per
   category (counts and cutoff only, never the purged values) in the
   same transaction. A dry run writes nothing at all.
4. **Bounded.** ``batch_limit`` caps rows touched per category per
   run, so a first run against years of data cannot lock the table.

Retention days are env-overridable per category:
``RETENTION_LEADS_DAYS=365`` etc. A value of 0 or negative disables
the category (keep forever) — the safe direction for a typo is
keeping data, and the report says so explicitly.
"""
import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from ..models import AuditEvent, EventOutbox, MeetingTurn, UsageRecord

logger = logging.getLogger("agentos.dataprotection.retention")

REDACTED = "[redacted]"


@dataclass(frozen=True)
class Category:
    name: str
    model: object
    timestamp_attr: str = "created_at"
    default_days: int = 365
    action: str = "delete"  # "delete" | "anonymize"
    # field -> replacement value, for action="anonymize"
    scrub: dict = field(default_factory=dict)
    # field that proves a row is not yet scrubbed (idempotency filter)
    marker_attr: str = ""


def _categories() -> tuple:
    # Imported here so importing this module never drags in every
    # feature package; the models register themselves on import.
    from ..leads import Lead

    return (
        Category(
            name="leads", model=Lead, default_days=730,
            action="anonymize",
            scrub={"name": REDACTED, "phone": REDACTED, "message": ""},
            marker_attr="phone"),
        Category(
            name="meeting_turns", model=MeetingTurn, default_days=365,
            action="anonymize",
            scrub={"speaker": REDACTED, "text": ""},
            marker_attr="speaker"),
        Category(name="event_outbox", model=EventOutbox, default_days=90),
        Category(name="usage_records", model=UsageRecord, default_days=730),
        # Audit trail is kept longest: it is the evidence that purges
        # and approvals happened. Deleting it sooner defeats itself.
        Category(name="audit_events", model=AuditEvent, default_days=2555),
    )


CATEGORIES = None  # built lazily by categories()


def categories() -> tuple:
    global CATEGORIES
    if CATEGORIES is None:
        CATEGORIES = _categories()
    return CATEGORIES


def retention_days(category: Category, environ=None) -> int:
    env = os.environ if environ is None else environ
    raw = env.get("RETENTION_%s_DAYS" % category.name.upper())
    if raw is None or raw.strip() == "":
        return category.default_days
    try:
        return int(raw)
    except ValueError:
        logger.warning("invalid RETENTION_%s_DAYS; using default %d",
                       category.name.upper(), category.default_days)
        return category.default_days


def _expired_query(category: Category, tenant_id, cutoff):
    model = category.model
    stmt = select(model).where(
        getattr(model, category.timestamp_attr) < cutoff)
    if tenant_id is not None:
        stmt = stmt.where(model.tenant_id == tenant_id)
    if category.action == "anonymize" and category.marker_attr:
        stmt = stmt.where(
            getattr(model, category.marker_attr) != REDACTED)
    return stmt


def report(db, tenant_id: int = None, now: datetime = None,
           environ=None) -> dict:
    """Dry-run report: expired counts per category. Writes nothing."""
    now = now or datetime.now(timezone.utc)
    rows = []
    for category in categories():
        days = retention_days(category, environ)
        if days <= 0:
            rows.append({"category": category.name, "action": category.action,
                         "retention_days": days, "disabled": True,
                         "expired": 0, "cutoff": None})
            continue
        cutoff = now - timedelta(days=days)
        count = db.scalar(select(func.count()).select_from(
            _expired_query(category, tenant_id, cutoff).subquery()))
        rows.append({"category": category.name, "action": category.action,
                     "retention_days": days, "disabled": False,
                     "expired": int(count or 0),
                     "cutoff": cutoff.isoformat()})
    return {"tenant_id": tenant_id, "generated_at": now.isoformat(),
            "dry_run": True, "categories": rows,
            "total_expired": sum(row["expired"] for row in rows)}


def purge(db, tenant_id: int, execute: bool = False,
          batch_limit: int = 1000, now: datetime = None,
          environ=None, actor: str = "retention") -> dict:
    """Purge expired PII for ONE tenant. Dry-run unless execute=True.

    Returns the same shape as :func:`report` plus ``purged`` per
    category (0 in dry-run) and ``dry_run`` reflecting what happened.
    The caller owns the transaction boundary only in dry-run (nothing
    to commit); an executed purge commits its changes and audit rows
    together, or rolls both back on error.
    """
    if tenant_id is None:
        raise ValueError("purge is tenant-scoped: tenant_id is required")
    if batch_limit <= 0:
        raise ValueError("batch_limit must be positive")
    result = report(db, tenant_id=tenant_id, now=now, environ=environ)
    for row in result["categories"]:
        row["purged"] = 0
    if not execute:
        return result
    result["dry_run"] = False
    now = now or datetime.now(timezone.utc)
    try:
        for category, row in zip(categories(), result["categories"]):
            if row["disabled"] or row["expired"] == 0:
                continue
            cutoff = now - timedelta(days=row["retention_days"])
            stmt = (_expired_query(category, tenant_id, cutoff)
                    .order_by(category.model.id).limit(batch_limit))
            records = db.scalars(stmt).all()
            for record in records:
                if category.action == "anonymize":
                    for attr, replacement in category.scrub.items():
                        setattr(record, attr, replacement)
                else:
                    db.delete(record)
            row["purged"] = len(records)
            if records:
                db.add(AuditEvent(
                    tenant_id=tenant_id, actor=actor,
                    action="retention.purge", target=category.name,
                    meta=json.dumps({
                        "action": category.action,
                        "purged": len(records),
                        "retention_days": row["retention_days"],
                        "cutoff": row["cutoff"],
                        "batch_limit": batch_limit,
                        "remaining_expired": row["expired"] - len(records),
                    })))
        db.commit()
    except Exception:
        db.rollback()
        raise
    logger.info("retention purge tenant=%s purged=%d",
                tenant_id,
                sum(row["purged"] for row in result["categories"]))
    return result


def main(argv=None) -> int:  # pragma: no cover - thin CLI wrapper
    """CLI: dry-run report by default; --execute --tenant-id N purges."""
    import argparse

    parser = argparse.ArgumentParser(
        description="PII retention report / purge (dry-run by default)")
    parser.add_argument("--tenant-id", type=int, default=None)
    parser.add_argument("--execute", action="store_true",
                        help="actually purge (requires --tenant-id)")
    parser.add_argument("--batch-limit", type=int, default=1000)
    args = parser.parse_args(argv)
    if args.execute and args.tenant_id is None:
        parser.error("--execute requires --tenant-id (tenant-scoped purge)")
    from ..db import SessionLocal

    with SessionLocal() as db:
        if args.execute:
            result = purge(db, args.tenant_id, execute=True,
                           batch_limit=args.batch_limit, actor="cli")
        else:
            result = report(db, tenant_id=args.tenant_id)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
