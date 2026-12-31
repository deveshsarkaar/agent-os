"""2F: flow observability (log/metric/queued alert/API) + outbound
tool approval policy (deny-by-default, blocked before executor)."""
import json
import logging

import pytest
from sqlalchemy import select

from app.models import ToolAction
from app.ops import alerts as alerts_mod
from app.ops import flow_observability as flow_mod
from app.ops import metrics as metrics_mod
from app.tool_safety.allowlist import (
    ToolDenied,
    authorize_tool,
    is_outbound_action,
)
from app.tool_safety.gateway import execute_tool
from app.tooling import TOOL_CATALOG, seed_tools
from tool_safety_helpers import (
    grant,
    make_session,
    seed_approval,
    seed_tenant_agent,
    seed_tool,
)


@pytest.fixture(autouse=True)
def _clean_ops_state():
    flow_mod.reset_flow_runs()
    metrics_mod.REGISTRY.reset()
    alerts_mod.ENGINE.reset()
    yield
    flow_mod.reset_flow_runs()
    metrics_mod.REGISTRY.reset()
    alerts_mod.ENGINE.reset()


def _counter(name, **labels):
    for row in metrics_mod.REGISTRY.snapshot()["counters"]:
        if row["name"] == name and row["labels"] == labels:
            return row["value"]
    return 0


# ------------------------------------------------------------ flow runs
def test_flow_success_logs_and_meters(caplog):
    with caplog.at_level(logging.INFO, logger="agentos.flow"):
        with flow_mod.observed_flow("realestate.builder.create_project"):
            pass
    assert _counter("flow_runs_total",
                    flow="realestate.builder.create_project",
                    outcome="success") == 1
    assert _counter("flow_failures_total",
                    flow="realestate.builder.create_project") == 0
    lines = [r.getMessage() for r in caplog.records
             if r.name == "agentos.flow"]
    assert lines and json.loads(lines[-1])["outcome"] == "success"
    view = flow_mod.recent_flow_runs()
    assert view["total"] == 1 and view["empty_reason"] is None
    assert view["runs"][0]["error_code"] == ""


def test_flow_failure_meters_alerts_and_stays_visible():
    class DomainError(Exception):
        status_code = 422

    with pytest.raises(DomainError):
        with flow_mod.observed_flow("presales_nurturing.service.enqueue"):
            raise DomainError("bad input, phone 9000000001")
    flow = "presales_nurturing.service.enqueue"
    assert _counter("flow_runs_total", flow=flow, outcome="failure") == 1
    assert _counter("flow_failures_total", flow=flow) == 1
    # Queued alert: fired into the engine's recent list (sinks deliver).
    recent = alerts_mod.ENGINE.recent()
    assert recent and recent[0]["rule"] == "flow_failure"
    assert recent[0]["key"] == flow
    assert recent[0]["detail"]["error_code"] == "http_422"
    # Failure visible in the view-model, codes only -- no payload/PII.
    view = flow_mod.recent_flow_runs(outcome="failure")
    assert view["total"] == 1
    assert view["runs"][0]["error_code"] == "http_422"
    assert "9000000001" not in json.dumps(view)
    assert flow_mod.recent_flow_runs(outcome="success")["empty_reason"] \
        == "no_flow_runs_recorded"


def test_flow_runs_api_honest_empty_then_failure(client):
    from test_ops_observability import register

    headers, _ = register(client)
    resp = client.get("/api/ops/flow-runs", headers=headers)
    assert resp.status_code == 200, resp.text
    # Other tests may have recorded runs in this process; the contract is
    # the shape + honest empty_reason, not a fabricated all-green.
    body = resp.json()
    assert set(body) == {"runs", "total", "empty_reason"}
    if body["total"] == 0:
        assert body["empty_reason"] == "no_flow_runs_recorded"
    bad = client.get("/api/ops/flow-runs?outcome=nope", headers=headers)
    assert bad.status_code == 422
    assert client.get("/api/ops/flow-runs").status_code == 401

    flow_mod.record_flow_run("realestate.builder.create_project",
                             "failure", 3.0, error_code="http_422")
    resp = client.get("/api/ops/flow-runs?outcome=failure", headers=headers)
    assert resp.status_code == 200
    assert any(run["flow"] == "realestate.builder.create_project"
               and run["error_code"] == "http_422"
               for run in resp.json()["runs"])
    alerts = client.get("/api/ops/alerts", headers=headers).json()
    assert "flow_failure" in {r["name"] for r in alerts["rules"]}
    assert any(a["rule"] == "flow_failure" for a in alerts["alerts"])


def test_realestate_and_presales_routes_record_flow_runs(client):
    from test_ops_observability import register

    headers, _ = register(client)
    flow_mod.reset_flow_runs()
    # Presales queue read (success) + real-estate bad project (failure).
    ok = client.get("/api/presales/queue", headers=headers)
    assert ok.status_code == 200, ok.text
    bad = client.post("/api/realestate/projects", headers=headers,
                      json={"name": ""})
    assert bad.status_code in (400, 422), bad.text
    runs = flow_mod.recent_flow_runs(limit=50)["runs"]
    flows = {(r["flow"], r["outcome"]) for r in runs}
    assert any(f.startswith("presales_nurturing.") and o == "success"
               for f, o in flows)
    assert any(f.startswith("realestate.") and o == "failure"
               for f, o in flows)


# -------------------------------------------------------- outbound tools
@pytest.mark.parametrize("action,is_write,expected", [
    ("message.send", True, True),
    ("email.send", True, True),
    ("post.publish", True, True),
    ("call.outbound", True, True),
    ("comment.reply", True, True),
    ("ticket.reply", True, True),
    ("message.receive", False, False),
    ("email.read", False, False),
    ("deal.update", True, False),
    ("stock.update", True, False),
    ("event.create", True, False),
])
def test_outbound_classification(action, is_write, expected):
    assert is_outbound_action(action, is_write) is expected


def test_catalog_declares_outbound_approval_and_seed_upgrades_stale():
    for spec in TOOL_CATALOG:
        for action, is_write, needs_approval in spec["actions"]:
            if is_outbound_action(action, is_write):
                assert needs_approval, (spec["key"], action)
    db = make_session()
    seed_tools(db)
    stale = db.scalar(select(ToolAction).where(
        ToolAction.action == "message.send"))
    stale.requires_approval = False  # pre-2F seeded row
    db.commit()
    seed_tools(db)  # reseeding tightens, never loosens
    db.refresh(stale)
    assert stale.requires_approval is True


def test_outbound_blocked_before_executor_without_approval():
    """Stale catalogue row (requires_approval=False) still cannot send."""
    db = make_session()
    tenant, agent = seed_tenant_agent(db)
    _, action = seed_tool(db, "whatsapp", "message.send",
                          requires_approval=False, is_write=True)
    grant(db, tenant.id, agent.id, action.id)
    decision = authorize_tool(db, tenant_id=tenant.id, agent_id=agent.id,
                              tool_key="whatsapp", action="message.send")
    assert decision.allowed is False
    assert decision.reason == "approval_required"
    assert decision.requires_approval is True and decision.outbound is True

    calls = []
    with pytest.raises(ToolDenied) as raised:
        execute_tool(db, tenant_id=tenant.id, agent_id=agent.id,
                     tool_key="whatsapp", action="message.send",
                     params={"text": "hi"},
                     executor=lambda p: calls.append(p) or {"ok": True})
    assert raised.value.reason == "approval_required"
    assert calls == []  # blocked before the executor, nothing sent

    approval = seed_approval(db, tenant.id, tool="whatsapp",
                             action="message.send", agent_id=agent.id)
    result = execute_tool(db, tenant_id=tenant.id, agent_id=agent.id,
                          tool_key="whatsapp", action="message.send",
                          params={"text": "hi"}, approval_id=approval.id,
                          executor=lambda p: calls.append(p)
                          or {"ok": True, "status": "sent"})
    assert result["status"] == "sent" and len(calls) == 1


def test_internal_write_keeps_declared_policy():
    db = make_session()
    tenant, agent = seed_tenant_agent(db)
    _, action = seed_tool(db, "crm", "deal.update",
                          requires_approval=False, is_write=True)
    grant(db, tenant.id, agent.id, action.id)
    decision = authorize_tool(db, tenant_id=tenant.id, agent_id=agent.id,
                              tool_key="crm", action="deal.update")
    assert decision.allowed is True and decision.outbound is False
