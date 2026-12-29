"""Database-backed rate-limit counters and token revocation (M-PROD-13).

Replaces the in-memory stores from M-PROD-07 so limits and logout
revocations survive restarts and are shared across app instances.
SQLite and Postgres take the same code path: one atomic
``INSERT ... ON CONFLICT DO UPDATE SET count = count + 1 RETURNING``
per counted request, so concurrent instances cannot lose increments
(the only tolerance is the fixed window itself, unchanged).

Failure behaviour, deliberately asymmetric:

* rate limiting fails **open** -- if the counter store errors, the
  request is allowed and a warning is logged. A broken limiter must
  not take the whole API down; /healthz and /readyz are exempt anyway.
* revocation checks fail **closed** -- if the revocation store errors,
  the token is treated as revoked (401). Serving a logged-out token
  because the store hiccuped is the worse failure. ``revoke_token``
  likewise raises instead of reporting a logout that did not persist.

Raw tokens are never stored or logged: revocation rows key on the
token's SHA-256, rate-limit bucket keys are hashed/opaque labels.
Expired rows are deleted opportunistically, at most once a minute
per process, so cleanup cost stays bounded.
"""
import logging
import threading
import time

from sqlalchemy import delete, select

from .db import SessionLocal
from .models import RateLimitBucket, RevokedToken

logger = logging.getLogger("agentos.auth_store")

_CLEANUP_INTERVAL_SECONDS = 60
_cleanup_lock = threading.Lock()
_last_cleanup = 0.0


def _factory(session_factory):
    return session_factory if session_factory is not None else SessionLocal


def _maybe_cleanup(session_factory, bucket_cutoff: int, now: int) -> None:
    """Bounded opportunistic cleanup of expired rows (best effort)."""
    global _last_cleanup
    with _cleanup_lock:
        if now - _last_cleanup < _CLEANUP_INTERVAL_SECONDS:
            return
        _last_cleanup = now
    try:
        with _factory(session_factory)() as db:
            db.execute(delete(RateLimitBucket).where(
                RateLimitBucket.window_start < bucket_cutoff))
            db.execute(delete(RevokedToken).where(
                RevokedToken.expires_at <= now))
            db.commit()
    except Exception:  # noqa: BLE001 - cleanup must never break traffic
        logger.warning("auth_store cleanup failed", exc_info=True)


def _upsert_count(db, key: str, window_start: int) -> int:
    """Atomically increment one bucket and return its new count."""
    table = RateLimitBucket.__table__
    dialect = db.get_bind().dialect.name
    if dialect in ("sqlite", "postgresql"):
        if dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert
        else:
            from sqlalchemy.dialects.postgresql import insert
        stmt = insert(table).values(
            bucket_key=key, window_start=window_start, count=1)
        stmt = stmt.on_conflict_do_update(
            index_elements=["bucket_key", "window_start"],
            set_={"count": table.c.count + 1}).returning(table.c.count)
        return int(db.execute(stmt).scalar_one())
    # Unknown dialect fallback: update, else insert (small race window,
    # documented; SQLite/Postgres above are the supported paths).
    from sqlalchemy import update

    result = db.execute(update(table).where(
        table.c.bucket_key == key,
        table.c.window_start == window_start).values(
        count=table.c.count + 1).returning(table.c.count))
    row = result.scalar_one_or_none()
    if row is None:
        db.execute(table.insert().values(
            bucket_key=key, window_start=window_start, count=1))
        return 1
    return int(row)


def increment_bucket(key: str, window_start: int, window: int,
                     now: float, session_factory=None) -> int:
    """Count one hit in *key*'s fixed window; returns the window count."""
    with _factory(session_factory)() as db:
        count = _upsert_count(db, key, window_start)
        db.commit()
    # Keep one grace window so a peer instance with a longer configured
    # window or slight clock skew does not lose its live bucket.
    _maybe_cleanup(session_factory, window_start - window, int(now))
    return count


def reset_buckets(session_factory=None) -> None:
    """Drop all counters (tests / operator reset)."""
    with _factory(session_factory)() as db:
        db.execute(delete(RateLimitBucket))
        db.commit()


def revoke_token_hash(token_hash: str, expires_at: int,
                      session_factory=None) -> None:
    """Persist a revocation. Raises on store failure (no fake logout)."""
    now = int(time.time())
    with _factory(session_factory)() as db:
        existing = db.get(RevokedToken, token_hash)
        if existing is None:
            db.add(RevokedToken(token_hash=token_hash,
                                expires_at=expires_at))
        else:
            existing.expires_at = max(existing.expires_at, expires_at)
        db.commit()
    _maybe_cleanup(session_factory, 0, now)


def is_token_revoked(token_hash: str, session_factory=None) -> bool:
    """True if revoked and unexpired. Fails closed on store errors."""
    now = int(time.time())
    try:
        with _factory(session_factory)() as db:
            expires = db.scalar(select(RevokedToken.expires_at).where(
                RevokedToken.token_hash == token_hash))
            if expires is None:
                return False
            if expires <= now:
                db.execute(delete(RevokedToken).where(
                    RevokedToken.token_hash == token_hash))
                db.commit()
                return False
            return True
    except Exception:  # noqa: BLE001 - fail closed, see module docstring
        logger.warning("revocation check failed; failing closed",
                       exc_info=True)
        return True
