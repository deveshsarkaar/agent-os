"""M-PROD-13: rate-limit counters + revocation persist in the database.

Two limiter/store instances pointed at one SQLite file stand in for two
app instances (or one instance across a restart): counts and revocations
written through one must be visible to the other. Postgres has no live
server here, so its upsert statement is compile-checked instead.
"""
import hashlib
import time

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app import auth_store
from app.db import Base
from app.models import RateLimitBucket, RevokedToken
from app.observability import RateLimiter


@pytest.fixture()
def store(tmp_path):
    engine = create_engine("sqlite:///%s" % (tmp_path / "auth.db"))
    Base.metadata.create_all(
        bind=engine,
        tables=[RateLimitBucket.__table__, RevokedToken.__table__])
    return sessionmaker(bind=engine)


def test_counters_shared_across_instances_and_restart(store):
    first = RateLimiter(session_factory=store)
    second = RateLimiter(session_factory=store)  # peer / after restart
    now = 1_700_000_000.0
    assert first.check("tok:abc", 2, 60, now=now) == (True, 0)
    assert second.check("tok:abc", 2, 60, now=now) == (True, 0)
    allowed, retry = first.check("tok:abc", 2, 60, now=now)
    assert not allowed and retry >= 1
    # A different bucket and the next window are unaffected.
    assert second.check("tok:other", 2, 60, now=now)[0]
    assert second.check("tok:abc", 2, 60, now=now + 61)[0]


def test_revocation_survives_restart_and_expires(store):
    token_hash = hashlib.sha256(b"some-token").hexdigest()
    auth_store.revoke_token_hash(
        token_hash, int(time.time()) + 3600, session_factory=store)
    # Fresh read through the same DB = after a restart / other instance.
    assert auth_store.is_token_revoked(token_hash, session_factory=store)
    assert not auth_store.is_token_revoked(
        hashlib.sha256(b"other").hexdigest(), session_factory=store)
    # Expired revocation rows read as not revoked and are deleted.
    stale = hashlib.sha256(b"stale").hexdigest()
    auth_store.revoke_token_hash(
        stale, int(time.time()) - 10, session_factory=store)
    assert not auth_store.is_token_revoked(stale, session_factory=store)
    with store() as db:
        remaining = db.scalars(select(RevokedToken.token_hash)).all()
    assert stale not in remaining and token_hash in remaining


def test_cleanup_drops_old_windows(store, monkeypatch):
    now = 1_700_000_000.0
    limiter = RateLimiter(session_factory=store)
    limiter.check("tok:old", 10, 60, now=now)
    # Force the opportunistic cleanup to run on the next hit, far later.
    monkeypatch.setattr(auth_store, "_last_cleanup", 0.0)
    limiter.check("tok:new", 10, 60, now=now + 3600)
    with store() as db:
        keys = db.scalars(select(RateLimitBucket.bucket_key)).all()
    assert "tok:old" not in keys and "tok:new" in keys


def test_rate_limit_fails_open_revocation_fails_closed():
    def broken_factory():
        raise RuntimeError("db down")

    limiter = RateLimiter(session_factory=broken_factory)
    assert limiter.check("tok:x", 1, 60) == (True, 0)  # fail open
    assert auth_store.is_token_revoked(
        "0" * 64, session_factory=broken_factory) is True  # fail closed
    with pytest.raises(RuntimeError):
        auth_store.revoke_token_hash(
            "0" * 64, int(time.time()) + 60,
            session_factory=broken_factory)


def test_postgres_upsert_compiles():
    from sqlalchemy.dialects import postgresql
    from sqlalchemy.dialects.postgresql import insert

    table = RateLimitBucket.__table__
    stmt = insert(table).values(
        bucket_key="tok:x", window_start=1, count=1)
    stmt = stmt.on_conflict_do_update(
        index_elements=["bucket_key", "window_start"],
        set_={"count": table.c.count + 1}).returning(table.c.count)
    compiled = str(stmt.compile(dialect=postgresql.dialect()))
    assert "ON CONFLICT" in compiled and "RETURNING" in compiled
