"""M7 — secrets vault interface, plan rate limits, PII retention,
backup/restore drill. No real vault, no live purge, no network."""
import json
import logging
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.dataprotection import backup as backup_mod
from app.dataprotection import retention
from app.dataprotection.ratelimit import (
    PLAN_LIMITS,
    TenantPlan,
    plan_limit,
    set_tenant_plan,
    tenant_plan_limit,
)
from app.dataprotection.secrets import (
    EnvBackend,
    FileBackend,
    SecretNotFound,
    SecretResolver,
    SecretValue,
    VaultBackend,
    resolver_from_env,
)
from app.db import Base, SessionLocal
from app.leads import Lead
from app.main import create_app
from app.models import AuditEvent, EventOutbox, MeetingTurn, Tenant, UsageRecord

SECRET = "super-secret-value-123"


# ------------------------------------------------------------------ secrets
def test_env_backend_and_redacted_value(caplog):
    resolver = SecretResolver([EnvBackend(environ={"API_KEY": SECRET})])
    with caplog.at_level(logging.DEBUG, logger="agentos.dataprotection.secrets"):
        value = resolver.get("API_KEY")
    assert value.reveal() == SECRET
    assert SECRET not in repr(value)
    assert SECRET not in str(value)
    assert SECRET not in "%s" % value
    assert SECRET not in caplog.text
    assert isinstance(value, SecretValue) and value.source == "env"


def test_missing_secret_raises_and_optional_returns_none():
    resolver = SecretResolver([EnvBackend(environ={})])
    with pytest.raises(SecretNotFound):
        resolver.get("NOPE")
    assert resolver.get("NOPE", required=False) is None


def test_file_backend_directory_json_and_traversal(tmp_path):
    (tmp_path / "db_password").write_text(SECRET + "\n")
    resolver = SecretResolver([FileBackend(tmp_path)])
    assert resolver.get("DB_PASSWORD").reveal() == SECRET
    json_file = tmp_path / "secrets.json"
    json_file.write_text(json.dumps({"TOKEN": SECRET}))
    assert SecretResolver([FileBackend(json_file)]).get("TOKEN").reveal() == SECRET
    with pytest.raises(SecretNotFound):
        resolver.get("../etc/passwd")


def test_chain_fallback_and_cache_rotation():
    environ = {"KEY": "old-value"}
    clock = {"now": 1000.0}
    resolver = SecretResolver(
        [FileBackend("/nonexistent-dir-xyz"), EnvBackend(environ=environ)],
        cache_ttl_seconds=60, clock=lambda: clock["now"])
    assert resolver.get("KEY").reveal() == "old-value"
    environ["KEY"] = "new-value"  # rotated upstream
    assert resolver.get("KEY").reveal() == "old-value"  # within TTL
    assert resolver.rotate("KEY").reveal() == "new-value"  # forced re-read
    environ["KEY"] = "third-value"
    clock["now"] += 61  # TTL expiry picks rotation up on its own
    assert resolver.get("KEY").reveal() == "third-value"


def _vault(handler, monkeypatch):
    monkeypatch.setenv("VAULT_TOKEN", "vault-token-xyz")
    return VaultBackend(addr="https://vault.example:8200",
                        transport=httpx.MockTransport(handler))


def test_vault_backend_kv2_and_token_header(monkeypatch):
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["token"] = request.headers.get("x-vault-token")
        return httpx.Response(200, json={"data": {"data": {"value": SECRET}}})

    resolver = SecretResolver([_vault(handler, monkeypatch)])
    assert resolver.get("API_KEY").reveal() == SECRET
    assert seen["url"].endswith("/v1/secret/data/agentos/api_key")
    assert seen["token"] == "vault-token-xyz"
    assert "vault-token-xyz" not in seen["url"]


def test_vault_404_miss_500_falls_through_chain(monkeypatch):
    not_found = _vault(lambda req: httpx.Response(404, json={}), monkeypatch)
    with pytest.raises(SecretNotFound):
        SecretResolver([not_found]).get("API_KEY")
    broken = _vault(lambda req: httpx.Response(500, json={}), monkeypatch)
    resolver = SecretResolver(
        [broken, EnvBackend(environ={"API_KEY": SECRET})])
    assert resolver.get("API_KEY").reveal() == SECRET


def test_resolver_from_env_and_unknown_backend():
    resolver = resolver_from_env({"SECRETS_BACKENDS": "env",
                                  "SECRETS_ENV_PREFIX": "APP_",
                                  "APP_KEY": SECRET})
    assert resolver.get("KEY").reveal() == SECRET
    with pytest.raises(Exception):
        resolver_from_env({"SECRETS_BACKENDS": "carrier-pigeon"})


# --------------------------------------------------------------- rate limits
def test_plan_limit_defaults_and_env_override():
    assert plan_limit("free") == PLAN_LIMITS["free"]
    assert plan_limit("enterprise") == 0  # unlimited
    assert plan_limit("nope") is None
    env = {"RATE_LIMIT_PLAN_FREE_PER_WINDOW": "5"}
    assert plan_limit("free", env) == 5


@pytest.fixture()
def plan_db(tmp_path):
    engine = create_engine("sqlite:///%s" % (tmp_path / "plan.db"))
    Base.metadata.create_all(engine, tables=[
        Tenant.__table__, TenantPlan.__table__])
    factory = sessionmaker(bind=engine)
    with factory() as db:
        db.add_all([Tenant(id=1, slug="a", name="A"),
                    Tenant(id=2, slug="b", name="B")])
        db.commit()
    yield factory
    from app.dataprotection import ratelimit

    ratelimit._cache.invalidate()


def test_tenant_plan_limit_assignment_override_and_unassigned(plan_db):
    assert tenant_plan_limit(1, session_factory=plan_db, environ={}) is None
    with plan_db() as db:
        set_tenant_plan(db, 1, "free")
        db.commit()
    assert tenant_plan_limit(1, session_factory=plan_db, environ={}) == \
        PLAN_LIMITS["free"]
    with plan_db() as db:
        set_tenant_plan(db, 1, "pro", limit_per_window=7)
        db.commit()
    assert tenant_plan_limit(1, session_factory=plan_db, environ={}) == 7
    # Env assignment works without a row; tenant 2 stays unassigned.
    env = {"TENANT_PLANS": "2:starter"}
    assert tenant_plan_limit(2, session_factory=plan_db, environ=env) == \
        PLAN_LIMITS["starter"]
    with pytest.raises(ValueError):
        with plan_db() as db:
            set_tenant_plan(db, 1, "platinum")


def test_plan_limit_cache_does_not_leak_across_stores(plan_db):
    # Regression: tenant 1 unassigned in this store must not be
    # served a value cached from the default store, and vice versa.
    from app.dataprotection import ratelimit

    ratelimit._cache.put(1, 999999)
    try:
        assert tenant_plan_limit(1, session_factory=plan_db,
                                 environ={}) is None
        with plan_db() as db:
            set_tenant_plan(db, 1, "free")
            db.commit()
        assert tenant_plan_limit(1, session_factory=plan_db,
                                 environ={}) == PLAN_LIMITS["free"]
    finally:
        ratelimit._cache.invalidate()


def test_plan_limit_enforced_by_middleware_and_isolated(monkeypatch):
    from app.observability import RateLimiter

    with TestClient(create_app()) as client:
        RateLimiter().reset()  # after lifespan init_db created the tables
        def register():
            email = "m7-%s@example.com" % uuid.uuid4().hex[:8]
            resp = client.post("/api/auth/register", json={
                "email": email, "password": "strong-pass-123",
                "company": "M7 Co", "industry": "real-estate"})
            assert resp.status_code == 200, resp.text
            body = resp.json()
            return ({"Authorization": "Bearer " + body["token"]},
                    body["tenant_id"])

        headers_a, tenant_a = register()
        headers_b, _tenant_b = register()
        with SessionLocal() as db:
            set_tenant_plan(db, tenant_a, "free", limit_per_window=2)
            db.commit()
        try:
            RateLimiter().reset()
            monkeypatch.setenv("RATE_LIMIT_TOKEN_PER_WINDOW", "10000")
            monkeypatch.setenv("RATE_LIMIT_TENANT_PER_WINDOW", "10000")
            assert client.get("/api/me", headers=headers_a).status_code == 200
            assert client.get("/api/me", headers=headers_a).status_code == 200
            blocked = client.get("/api/me", headers=headers_a)
            assert blocked.status_code == 429
            assert int(blocked.headers["retry-after"]) >= 1
            # Unassigned tenant keeps the flat limit: unaffected.
            assert client.get("/api/me", headers=headers_b).status_code == 200
        finally:
            with SessionLocal() as db:
                row = db.scalar(select(TenantPlan).where(
                    TenantPlan.tenant_id == tenant_a))
                if row is not None:
                    db.delete(row)
                    db.commit()
            from app.dataprotection import ratelimit

            ratelimit._cache.invalidate(tenant_a)


# ---------------------------------------------------------------- retention
@pytest.fixture()
def retention_db(tmp_path):
    engine = create_engine("sqlite:///%s" % (tmp_path / "retention.db"))
    Base.metadata.create_all(engine, tables=[
        Tenant.__table__, Lead.__table__, MeetingTurn.__table__,
        EventOutbox.__table__, UsageRecord.__table__, AuditEvent.__table__])
    factory = sessionmaker(bind=engine)
    old = datetime.now(timezone.utc) - timedelta(days=900)
    fresh = datetime.now(timezone.utc)
    with factory() as db:
        db.add_all([Tenant(id=1, slug="a", name="A"),
                    Tenant(id=2, slug="b", name="B")])
        db.add_all([
            Lead(tenant_id=1, name="Old Person", phone="9999999999",
                 source="web", message="call me", created_at=old),
            Lead(tenant_id=1, name="Fresh Person", phone="8888888888",
                 source="web", message="hi", created_at=fresh),
            Lead(tenant_id=2, name="Other Tenant", phone="7777777777",
                 source="web", message="hi", created_at=old),
            MeetingTurn(tenant_id=1, meeting_id=1, speaker="owner",
                        text="private words", created_at=old),
            EventOutbox(tenant_id=1, kind="x", payload="{}", created_at=old),
            UsageRecord(tenant_id=1, created_at=old),
            AuditEvent(tenant_id=1, actor="api", action="old.action",
                       created_at=old),
        ])
        db.commit()
    yield factory


def test_retention_report_and_dry_run_change_nothing(retention_db):
    with retention_db() as db:
        result = retention.report(db, tenant_id=1)
        by_name = {row["category"]: row for row in result["categories"]}
        assert by_name["leads"]["expired"] == 1
        assert by_name["meeting_turns"]["expired"] == 1
        assert by_name["event_outbox"]["expired"] == 1
        assert by_name["audit_events"]["expired"] == 0  # 7y default
        dry = retention.purge(db, tenant_id=1)  # execute defaults False
        assert dry["dry_run"] is True
        assert all(row["purged"] == 0 for row in dry["categories"])
        lead = db.scalar(select(Lead).where(Lead.tenant_id == 1,
                                           Lead.phone == "9999999999"))
        assert lead is not None and lead.name == "Old Person"
        assert db.scalar(select(EventOutbox)) is not None


def test_retention_purge_execute_tenant_scoped_audited_idempotent(retention_db):
    env = {"RETENTION_AUDIT_EVENTS_DAYS": "30"}
    with retention_db() as db:
        result = retention.purge(db, tenant_id=1, execute=True, environ=env)
        assert result["dry_run"] is False
        purged = {row["category"]: row["purged"]
                  for row in result["categories"]}
        assert purged == {"leads": 1, "meeting_turns": 1, "event_outbox": 1,
                          "usage_records": 1, "audit_events": 1}
        old_lead = db.scalar(select(Lead).where(
            Lead.tenant_id == 1, Lead.name == retention.REDACTED))
        assert old_lead.phone == retention.REDACTED
        assert old_lead.message == ""
        fresh = db.scalar(select(Lead).where(Lead.phone == "8888888888"))
        assert fresh.name == "Fresh Person"
        other = db.scalar(select(Lead).where(Lead.tenant_id == 2))
        assert other.name == "Other Tenant"  # tenant isolation
        turn = db.scalar(select(MeetingTurn))
        assert turn.text == "" and turn.speaker == retention.REDACTED
        assert db.scalar(select(EventOutbox)) is None
        audits = db.scalars(select(AuditEvent).where(
            AuditEvent.action == "retention.purge")).all()
        assert len(audits) == 5
        assert all("9999999999" not in audit.meta for audit in audits)
        again = retention.purge(db, tenant_id=1, execute=True, environ=env)
        assert all(row["purged"] == 0 for row in again["categories"])


def test_retention_purge_requires_tenant_and_disabled_category(retention_db):
    with retention_db() as db:
        with pytest.raises(ValueError):
            retention.purge(db, tenant_id=None, execute=True)
        result = retention.report(
            db, tenant_id=1, environ={"RETENTION_LEADS_DAYS": "0"})
        leads = [row for row in result["categories"]
                 if row["category"] == "leads"][0]
        assert leads["disabled"] is True and leads["expired"] == 0


# ------------------------------------------------------------------- backup
def _make_sqlite(path):
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE tenants (id INTEGER PRIMARY KEY, name TEXT)")
    conn.executemany("INSERT INTO tenants VALUES (?, ?)",
                     [(1, "A"), (2, "B")])
    conn.commit()
    conn.close()


def test_sqlite_backup_verify_drill_and_restore(tmp_path):
    source = tmp_path / "app.db"
    _make_sqlite(source)
    manifest = backup_mod.create_backup(
        "sqlite:///%s" % source, tmp_path / "backups")
    backup_file = tmp_path / "backups" / manifest["file"]
    assert manifest["table_counts"] == {"tenants": 2}
    assert backup_mod.verify_backup(backup_file)["ok"] is True
    drill = backup_mod.restore_drill(backup_file)
    assert drill["drill_ok"] is True
    assert drill["restored_table_counts"] == {"tenants": 2}
    # Dry-run restore writes nothing.
    target = tmp_path / "restored.db"
    plan = backup_mod.restore(backup_file, target)
    assert plan["dry_run"] is True and not target.exists()
    done = backup_mod.restore(backup_file, target, execute=True)
    assert done["restored"] is True and target.exists()
    with pytest.raises(backup_mod.BackupError):
        backup_mod.restore(backup_file, target, execute=True)
    assert backup_mod.restore(backup_file, target, execute=True,
                              force=True)["restored"] is True


def test_backup_tamper_fails_verification_and_restore(tmp_path):
    source = tmp_path / "app.db"
    _make_sqlite(source)
    manifest = backup_mod.create_backup(
        "sqlite:///%s" % source, tmp_path / "backups")
    backup_file = tmp_path / "backups" / manifest["file"]
    with backup_file.open("ab") as handle:
        handle.write(b"tamper")
    assert backup_mod.verify_backup(backup_file)["checksum_ok"] is False
    assert backup_mod.restore_drill(backup_file)["drill_ok"] is False
    with pytest.raises(backup_mod.BackupError):
        backup_mod.restore(backup_file, tmp_path / "x.db", execute=True)


class _Result:
    def __init__(self, stdout=""):
        self.returncode = 0
        self.stdout = stdout
        self.stderr = ""


def test_postgres_backup_drill_restore_password_never_in_argv(tmp_path):
    calls = []

    def runner(argv, env):
        calls.append((argv, env))
        if argv[0] == "pg_dump":
            target = argv[argv.index("-f") + 1]
            with open(target, "wb") as handle:
                handle.write(b"fake-dump")
        if "--list" in argv:
            return _Result(stdout="1; 0 0 TABLE public tenants\n")
        return _Result()

    url = "postgresql://agentos:p%40ss@db.internal:5432/agentos"
    manifest = backup_mod.create_backup(url, tmp_path, runner=runner)
    assert "p@ss" not in json.dumps(manifest)
    assert "[redacted]" in manifest["source"]
    backup_file = tmp_path / manifest["file"]
    assert backup_mod.restore_drill(backup_file, runner=runner)["drill_ok"]
    plan = backup_mod.restore(backup_file, url, runner=runner)
    assert plan["dry_run"] is True and "p@ss" not in plan["target"]
    assert backup_mod.restore(backup_file, url, execute=True,
                              runner=runner)["restored"] is True
    for argv, env in calls:
        assert not any("p@ss" in arg or "p%40ss" in arg for arg in argv)
    assert calls[0][1]["PGPASSWORD"] == "p@ss"
