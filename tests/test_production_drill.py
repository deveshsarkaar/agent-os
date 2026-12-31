"""TASK 4 production drill: backup/restore, migration dry-run,
rate limits, honest Gemini/WhatsApp-down states.

Local/test databases only (tmp_path); no keys, no real sends -- every
provider call is monkeypatched or a mock transport.
"""
import sqlite3
import uuid

import httpx
import pytest

from app.agents import routes as agent_routes
from app.connectors.outreach import OutreachRouter
from app.db import Base, make_engine
from app.migrations import cutover
from app.observability import RateLimiter
from app.ops import production_drill as drill


def _source_db(tmp_path):
    """A real app-schema SQLite file with tenant + lead rows."""
    cutover._register_all_models()
    path = tmp_path / "source.db"
    engine = make_engine("sqlite:///%s" % path)
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO tenants (id, slug, name, pack_key, created_at) "
            "VALUES (1, 'acme', 'Acme', 'real_estate', '2026-12-01 10:00:00')")
        conn.exec_driver_sql(
            "INSERT INTO leads (id, tenant_id, name, phone, source, "
            "message, budget, status, status_changed_at, created_at) "
            "VALUES (1, 1, 'Lead A', '9000000001', 'web', '', NULL, "
            "'new', NULL, '2026-12-03 09:00:00'), "
            "(2, 1, 'Lead B', '9000000002', 'web', 'hi', 500000, "
            "'new', NULL, '2026-12-03 09:05:00')")
    engine.dispose()
    return path


def _tenant(client, pack="real_estate"):
    email = "drill-%s@example.com" % uuid.uuid4().hex[:8]
    resp = client.post("/api/auth/register", json={
        "email": email, "password": "strong-pass-123",
        "company": "Drill Co", "industry": "real-estate"})
    assert resp.status_code == 200, resp.text
    headers = {"Authorization": "Bearer " + resp.json()["token"]}
    created = client.post("/api/tenants", headers=headers, json={
        "name": "Drill Co %s" % uuid.uuid4().hex[:6], "pack_key": pack})
    assert created.status_code == 200, created.text
    tenant_id = created.json()["tenant_id"]
    return {**headers, "X-Tenant-Id": str(tenant_id)}, tenant_id


# ---------------------------------------------------------- backup/restore
def test_backup_restore_round_trip_real_rows(tmp_path):
    source = _source_db(tmp_path)
    manifest = drill.backup_sqlite(
        str(source), str(tmp_path / "backup.db"))
    assert manifest["tables"]["tenants"] == 1
    assert manifest["tables"]["leads"] == 2
    assert (tmp_path / "backup.db.sha256").is_file()

    restored = drill.restore_sqlite(
        str(tmp_path / "backup.db"), str(tmp_path / "scratch.db"))
    assert restored["integrity"] == "ok"
    assert restored["checksum_verified"] is True
    assert restored["tables"] == manifest["tables"]
    conn = sqlite3.connect(str(tmp_path / "scratch.db"))
    try:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM leads ORDER BY id")]
    finally:
        conn.close()
    assert names == ["Lead A", "Lead B"]  # data itself, not just counts


def test_backup_restore_refusals_never_overwrite(tmp_path):
    source = _source_db(tmp_path)
    drill.backup_sqlite(str(source), str(tmp_path / "backup.db"))
    with pytest.raises(drill.DrillError):  # destination exists
        drill.backup_sqlite(str(source), str(tmp_path / "backup.db"))
    with pytest.raises(drill.DrillError):  # restore over the source
        drill.restore_sqlite(str(tmp_path / "backup.db"), str(source))
    with pytest.raises(drill.DrillError):  # missing source
        drill.backup_sqlite(str(tmp_path / "nope.db"),
                            str(tmp_path / "b2.db"))
    not_sqlite = tmp_path / "dump.bin"
    not_sqlite.write_bytes(b"PGDMP-not-sqlite")
    with pytest.raises(drill.DrillError) as exc:  # honest Postgres pointer
        drill.backup_sqlite(str(not_sqlite), str(tmp_path / "b3.db"))
    assert "backup_restore_drill" in str(exc.value)


def test_restore_refuses_corrupt_backup(tmp_path):
    source = _source_db(tmp_path)
    drill.backup_sqlite(str(source), str(tmp_path / "backup.db"))
    with open(tmp_path / "backup.db", "ab") as handle:
        handle.write(b"tampered")
    with pytest.raises(drill.DrillError) as exc:
        drill.restore_sqlite(str(tmp_path / "backup.db"),
                             str(tmp_path / "scratch.db"))
    assert "checksum mismatch" in str(exc.value)
    assert not (tmp_path / "scratch.db").exists()


def test_full_drill_includes_migration_dry_run_and_writes_no_source(tmp_path):
    source = _source_db(tmp_path)
    before = drill._sha256(source)
    report = drill.run_drill(str(source), str(tmp_path / "work"))
    assert report["ok"] is True
    dry = report["migration_dry_run"]
    assert dry["cutover_mode"] == "dry-run" and dry["cutover_ok"]
    assert dry["total_source_rows"] >= 3
    assert dry["unknown_source_tables"] == []
    assert dry["runner_exit"] == 0
    assert drill._sha256(source) == before  # source untouched
    with pytest.raises(drill.DrillError):  # no silent reuse of old backup
        drill.run_drill(str(source), str(tmp_path / "work"))


# ------------------------------------------------------------- Gemini down
def _agent_id(client, headers):
    me = client.get("/api/tenants/me", headers=headers)
    assert me.status_code == 200, me.text
    return me.json()["agents"][0]["id"]


def test_gemini_not_connected_is_honest(client, monkeypatch):
    headers, _ = _tenant(client)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI", raising=False)
    resp = client.post("/api/agents/%d/ask" % _agent_id(client, headers),
                       headers=headers, json={"text": "Aaj ke leads?"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "fallback"
    assert body["gemini_status"] == "not_connected"
    assert body["audio_status"] == "not_connected"
    assert body["audio_base64"] is None and body["answer"]


def test_gemini_down_is_unavailable_not_fake_success(client, monkeypatch):
    headers, _ = _tenant(client)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")

    def boom(*args, **kwargs):
        raise RuntimeError("gemini 503")

    monkeypatch.setattr(agent_routes, "gemini_answer", boom)
    monkeypatch.setattr(agent_routes, "gemini_tts", boom)
    resp = client.post("/api/agents/%d/ask" % _agent_id(client, headers),
                       headers=headers, json={"text": "Aaj ke leads?"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "fallback"  # never dressed as Gemini
    assert body["gemini_status"] == "unavailable"
    assert body["audio_status"] == "unavailable"
    assert body["audio_base64"] is None


def test_gemini_ok_reports_source_gemini(client, monkeypatch):
    headers, _ = _tenant(client)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(agent_routes, "gemini_answer",
                        lambda *a: "Gemini jawab.")
    monkeypatch.setattr(agent_routes, "gemini_tts",
                        lambda *a: ("AAAA", "audio/wav"))
    resp = client.post("/api/agents/%d/ask" % _agent_id(client, headers),
                       headers=headers, json={"text": "Haal?"})
    body = resp.json()
    assert body["source"] == "gemini"
    assert body["gemini_status"] == "ok" and body["audio_status"] == "ok"


# ----------------------------------------------------------- WhatsApp down
def _clear_whatsapp_env(monkeypatch):
    for name in ("WABRIDGE_APP_KEY", "WABRIDGE_AUTH_KEY",
                 "WABRIDGE_DEVICE_ID", "WABRIDGE_TEMPLATE_ID",
                 "WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID"):
        monkeypatch.delenv(name, raising=False)


def test_whatsapp_not_connected_never_sent(client, monkeypatch):
    headers, _ = _tenant(client)
    _clear_whatsapp_env(monkeypatch)
    status = client.get("/api/outreach/status", headers=headers)
    assert status.json()["channels"]["whatsapp"]["delivery_state"] \
        == "not_connected"
    resp = client.post("/api/outreach/send", headers=headers, json={
        "channel": "whatsapp", "recipient": "9000000001",
        "text": "Site visit kal?", "opt_in": True,
        "idempotency_key": "drill-wa-1"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "dry_run"
    assert body["delivery_state"] == "not_connected"
    assert body["provider_id"] is None and body["retryable"] is False


def test_whatsapp_down_failed_retryable_not_queued(client, monkeypatch):
    headers, tenant_id = _tenant(client)
    _clear_whatsapp_env(monkeypatch)
    for name in ("WABRIDGE_APP_KEY", "WABRIDGE_AUTH_KEY",
                 "WABRIDGE_DEVICE_ID"):
        monkeypatch.setenv("%s_TENANT_%d" % (name, tenant_id), "test")
    calls = []

    def down(request):
        calls.append(str(request.url))
        return httpx.Response(503, json={"status": False})

    monkeypatch.setattr(
        "app.connectors.outreach_routes.make_router",
        lambda: OutreachRouter(transport=httpx.MockTransport(down),
                               sleep=lambda _s: None))
    resp = client.post("/api/outreach/send", headers=headers, json={
        "channel": "whatsapp", "recipient": "9000000001",
        "text": "Site visit kal?", "opt_in": True,
        "idempotency_key": "drill-wa-2"})
    assert resp.status_code == 502, resp.text
    body = resp.json()
    assert body["status"] == "failed"
    assert body["delivery_state"] == "failed"  # not sent, not queued
    assert body["retryable"] is True
    assert body["provider_id"] is None
    assert body["attempts"] == 3 and len(calls) == 3  # bounded retries


# -------------------------------------------------------------- rate limit
def test_expensive_paths_have_tighter_rate_limit(client, monkeypatch):
    headers, _ = _tenant(client)
    agent_id = _agent_id(client, headers)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI", raising=False)
    monkeypatch.setenv("RATE_LIMIT_EXPENSIVE_PER_WINDOW", "2")
    monkeypatch.setenv("RATE_LIMIT_TOKEN_PER_WINDOW", "10000")
    monkeypatch.setenv("RATE_LIMIT_TENANT_PER_WINDOW", "10000")
    RateLimiter().reset()
    try:
        for _ in range(2):
            ok = client.post("/api/agents/%d/ask" % agent_id,
                             headers=headers, json={"text": "Haal?"})
            assert ok.status_code == 200, ok.text
        blocked = client.post("/api/agents/%d/ask" % agent_id,
                              headers=headers, json={"text": "Haal?"})
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1
        # Ordinary reads are not throttled by the expensive bucket.
        assert client.get("/api/tenants/me",
                          headers=headers).status_code == 200
        assert client.get("/healthz").status_code == 200
    finally:
        RateLimiter().reset()
