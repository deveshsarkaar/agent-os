"""Generic industry-pack engine: one runner, any pack JSON, no hardcoding.

The two example packs below are deliberately different industries written
in the canonical schema; the same PackRunner executes both, and the engine
source is asserted free of either industry's vocabulary.
"""
import asyncio
import copy
import json
import os

import pytest

from app.packs import PACK_DIR, PackError, PackRunError, PackRunner
from app.packs.engine import load_pack_file, load_pack_json, load_runner_pack
from app.packs.engine import KpiCollector, normalize_pack, validate_engine_pack

REAL_ESTATE_PACK = {
    "pack_id": "example_property",
    "industry": "Property Sales",
    "version": "1.0.0",
    "agents": [
        {"id": "responder", "name": "Neha", "role": "Lead responder",
         "tools": ["messaging", "crm"], "kpis": ["leads_replied"]},
        {"id": "scheduler", "name": "Rohan", "role": "Visit scheduler",
         "tools": ["calendar"], "kpis": ["visits_booked"]},
    ],
    "tools": [
        {"id": "messaging", "name": "Messaging", "description": "Reply to leads"},
        {"id": "crm", "name": "CRM", "description": "Record the lead"},
        {"id": "calendar", "name": "Calendar", "description": "Book a visit"},
    ],
    "kpis": [
        {"id": "leads_replied", "name": "Leads replied", "target": 1},
        {"id": "visits_booked", "name": "Visits booked", "target": 1},
    ],
    # Steps are intentionally NOT in list order: sequencing must follow
    # the `next` pointers (reply -> record -> book), not list position.
    "workflows": [
        {"id": "lead_intake", "name": "Lead intake", "steps": [
            {"id": "reply", "agent": "responder", "tool": "messaging",
             "next": "record"},
            {"id": "book", "agent": "scheduler", "tool": "calendar",
             "next": None},
            {"id": "record", "agent": "responder", "tool": "crm",
             "next": "book"},
        ]},
    ],
}

CLINIC_PACK = {
    "pack_id": "example_clinic",
    "industry": "Clinics",
    "version": "2.1.0",
    "agents": [
        {"id": "reception", "name": "Asha", "role": "Reception agent",
         "tools": ["helpdesk"], "kpis": ["enquiries_answered"]},
        {"id": "coordinator", "name": "Neel", "role": "Appointment coordinator",
         "tools": ["calendar", "messaging"], "kpis": ["appointments_booked"]},
    ],
    "tools": [
        {"id": "helpdesk", "name": "Helpdesk", "description": "Answer enquiries"},
        {"id": "calendar", "name": "Calendar", "description": "Book slots"},
        {"id": "messaging", "name": "Messaging", "description": "Send reminders"},
    ],
    "kpis": [
        {"id": "enquiries_answered", "name": "Enquiries answered", "target": 5},
        {"id": "appointments_booked", "name": "Appointments booked",
         "target": 1},
    ],
    "workflows": [
        {"id": "appointment", "name": "Appointment booking", "steps": [
            {"id": "answer", "agent": "reception", "tool": "helpdesk",
             "next": "schedule"},
            {"id": "schedule", "agent": "coordinator", "tool": "calendar",
             "next": "remind"},
            {"id": "remind", "agent": "coordinator", "tool": "messaging",
             "next": None},
        ]},
    ],
}


def recording_handlers(calls, kpi_by_tool):
    def make(tool_id):
        def handler(ctx):
            calls.append((ctx["step"]["id"], ctx["agent"]["id"], tool_id))
            return {"last_step": ctx["step"]["id"],
                    "kpis": {kpi_by_tool[tool_id]: 1}}
        return handler
    return {tool_id: make(tool_id) for tool_id in kpi_by_tool}


# --------------------------------------------------------------------------
# Genericity: the same engine runs both industries
# --------------------------------------------------------------------------

def test_same_runner_executes_property_pack():
    calls = []
    runner = PackRunner(REAL_ESTATE_PACK, tool_handlers=recording_handlers(
        calls, {"messaging": "leads_replied", "crm": "leads_replied",
                "calendar": "visits_booked"}))
    result = runner.run("lead_intake", {"lead": "portal enquiry"})
    assert result["status"] == "completed"
    assert result["pack_id"] == "example_property"
    # next-pointer order, not list order
    assert [c[0] for c in calls] == ["reply", "record", "book"]
    assert [s["step"] for s in result["steps"]] == ["reply", "record", "book"]
    assert result["state"]["lead"] == "portal enquiry"
    assert result["state"]["last_step"] == "book"
    # KPI collection: numeric reports summed, target judged
    assert result["kpis"]["leads_replied"] == {
        "name": "Leads replied", "value": 2, "target": 1, "met": True}
    assert result["kpis"]["visits_booked"]["value"] == 1
    assert result["kpis"]["visits_booked"]["met"] is True


def test_same_runner_executes_clinic_pack():
    calls = []
    runner = PackRunner(CLINIC_PACK, tool_handlers=recording_handlers(
        calls, {"helpdesk": "enquiries_answered",
                "calendar": "appointments_booked",
                "messaging": "appointments_booked"}))
    result = runner.run("appointment", {"patient": "walk-in"})
    assert result["status"] == "completed"
    assert result["industry"] == "Clinics"
    assert [c[0] for c in calls] == ["answer", "schedule", "remind"]
    assert result["kpis"]["enquiries_answered"]["value"] == 1
    assert result["kpis"]["enquiries_answered"]["met"] is False  # target 5
    assert result["kpis"]["appointments_booked"]["value"] == 2


def test_engine_source_has_no_industry_vocabulary():
    source = open(os.path.join(PACK_DIR, "engine.py"), encoding="utf-8").read()
    lowered = source.lower()
    for word in ("real_estate", "real estate", "clinic", "example_property",
                 "patient", "lead_intake", "visits_booked"):
        assert word not in lowered, word


def test_agent_and_default_handler_dispatch_fallbacks():
    seen = []

    def agent_handler(ctx):
        seen.append(("agent", ctx["step"]["id"]))
        return {}

    def default_handler(ctx):
        seen.append(("default", ctx["step"]["id"]))
        return {}

    runner = PackRunner(CLINIC_PACK,
                        agent_handlers={"reception": agent_handler},
                        default_handler=default_handler)
    result = runner.run("appointment")
    assert result["status"] == "completed"
    assert seen == [("agent", "answer"), ("default", "schedule"),
                    ("default", "remind")]


def test_async_handlers_via_arun():
    async def handler(ctx):
        return {"done": ctx["step"]["id"], "kpis": {"appointments_booked": 1}}

    runner = PackRunner(CLINIC_PACK, default_handler=handler)
    result = asyncio.run(runner.arun("appointment"))
    assert result["status"] == "completed"
    assert result["state"]["done"] == "remind"
    assert result["kpis"]["appointments_booked"]["value"] == 3


def test_sync_run_rejects_async_handler_with_clear_error():
    async def handler(ctx):
        return {}

    runner = PackRunner(CLINIC_PACK, default_handler=handler)
    with pytest.raises(PackRunError, match="ainvoke"):
        runner.run("appointment")


def test_graph_interface_compile_and_invoke():
    runner = PackRunner(REAL_ESTATE_PACK,
                        default_handler=lambda ctx: {"ran": ctx["step"]["id"]})
    graph = runner.build_graph("lead_intake")
    compiled = graph.compile()
    run_state = {"state": {}, "result": {"steps": []},
                 "collector": KpiCollector(runner.pack["kpis"])}
    compiled.invoke(run_state)
    assert [s["step"] for s in run_state["result"]["steps"]] == [
        "reply", "record", "book"]


# --------------------------------------------------------------------------
# Run failures are explicit, never faked
# --------------------------------------------------------------------------

def test_missing_handler_fails_naming_step():
    runner = PackRunner(CLINIC_PACK)  # no handlers at all
    with pytest.raises(PackRunError, match="no handler") as excinfo:
        runner.run("appointment")
    assert excinfo.value.result["status"] == "failed"
    assert excinfo.value.result["steps"][0]["step"] == "answer"


def test_handler_exception_fails_run_with_partial_record():
    def boom(ctx):
        if ctx["step"]["id"] == "schedule":
            raise ValueError("calendar down")
        return {"kpis": {"enquiries_answered": 1}}

    runner = PackRunner(CLINIC_PACK, default_handler=boom)
    with pytest.raises(PackRunError, match="calendar down") as excinfo:
        runner.run("appointment")
    result = excinfo.value.result
    assert result["status"] == "failed"
    assert [s["status"] for s in result["steps"]] == ["completed", "failed"]
    assert result["kpis"]["enquiries_answered"]["value"] == 1


def test_unknown_workflow_and_undeclared_kpi_report():
    runner = PackRunner(CLINIC_PACK, default_handler=lambda ctx: {})
    with pytest.raises(PackRunError, match="no workflow"):
        runner.run("nope")

    bad = PackRunner(CLINIC_PACK,
                     default_handler=lambda ctx: {"kpis": {"invented": 1}})
    with pytest.raises(PackRunError, match="undeclared kpi"):
        bad.run("appointment")


# --------------------------------------------------------------------------
# Loader + validation errors
# --------------------------------------------------------------------------

def test_load_from_json_text_and_file(tmp_path):
    pack = load_pack_json(json.dumps(CLINIC_PACK))
    assert pack["pack_id"] == "example_clinic"
    path = tmp_path / "pack.json"
    path.write_text(json.dumps(REAL_ESTATE_PACK), encoding="utf-8")
    assert load_pack_file(str(path))["pack_id"] == "example_property"
    with pytest.raises(PackError, match="invalid JSON"):
        load_pack_json("{not json")
    with pytest.raises(PackError, match="not found"):
        load_pack_file(str(tmp_path / "missing.json"))


@pytest.mark.parametrize("mutate,match", [
    (lambda p: p.pop("pack_id"), "unrecognized pack shape"),
    (lambda p: p.update(industry=""), "pack.industry"),
    (lambda p: p.update(agents=[]), "at least one agent"),
    (lambda p: p["agents"].append(dict(p["agents"][0])), "duplicate id"),
    (lambda p: p["agents"][0].update(tools=["nope"]), "unknown tool id"),
    (lambda p: p["agents"][0].update(kpis=["nope"]), "unknown kpi id"),
    (lambda p: p["tools"].append(dict(p["tools"][0])), "duplicate id"),
    (lambda p: p["kpis"][0].update(target="soon"), "must be a number"),
    (lambda p: p["workflows"][0]["steps"][0].update(agent="ghost"),
     "unknown agent id"),
    (lambda p: p["workflows"][0]["steps"][0].update(tool="ghost"),
     "unknown tool id"),
    # reception does not declare the calendar tool
    (lambda p: p["workflows"][0]["steps"][0].update(tool="calendar"),
     "does not declare tool"),
    (lambda p: p["workflows"][0]["steps"][0].update(next="ghost"),
     "unknown step id"),
    (lambda p: p["workflows"][0]["steps"][2].update(next="answer"),
     "cycle"),
    (lambda p: p["workflows"][0]["steps"][0].update(next="remind"),
     "unreachable"),
    (lambda p: p["workflows"][0].update(steps=[]), "at least one step"),
])
def test_validation_errors_name_the_path(mutate, match):
    pack = copy.deepcopy(CLINIC_PACK)
    mutate(pack)
    with pytest.raises(PackError, match=match):
        validate_engine_pack(pack) if "pack_id" in pack else normalize_pack(pack)


def test_optional_fields_default():
    pack = copy.deepcopy(CLINIC_PACK)
    del pack["tools"][0]["description"]
    del pack["kpis"][0]["target"]
    del pack["workflows"][0]["steps"][2]["next"]
    pack["workflows"][0]["steps"][0]["tool"] = None  # agent-only step
    validated = validate_engine_pack(pack)
    assert validated["tools"][0]["description"] == ""
    assert validated["kpis"][0]["target"] is None
    assert validated["workflows"][0]["steps"][2]["next"] is None
    runner = PackRunner(validated, default_handler=lambda ctx: {})
    assert runner.run("appointment")["status"] == "completed"


# --------------------------------------------------------------------------
# Shipped legacy packs normalize into the same schema and run
# --------------------------------------------------------------------------

def test_every_shipped_pack_normalizes():
    keys = sorted(f[:-5] for f in os.listdir(PACK_DIR) if f.endswith(".json"))
    assert len(keys) >= 20
    for key in keys:
        pack = load_runner_pack(key)
        assert pack["pack_id"] == key
        assert pack["agents"], key
        agent_ids = {a["id"] for a in pack["agents"]}
        assert len(agent_ids) == len(pack["agents"]), key
        tool_ids = {t["id"] for t in pack["tools"]}
        for agent in pack["agents"]:
            assert set(agent["tools"]) <= tool_ids, key


def test_shipped_property_and_clinic_packs_run_through_engine():
    seen = []
    runner = PackRunner(load_runner_pack("real_estate"),
                        default_handler=lambda ctx: seen.append(
                            ctx["step"]["id"]) or {})
    result = runner.run("lead_response")
    assert result["status"] == "completed"
    assert seen == ["validate", "decide", "reply", "qualify", "book",
                    "notify_human"]
    assert set(result["kpis"]) == {"leads_new", "first_reply_seconds",
                                   "visits_booked", "cost_per_lead"}

    clinic = load_runner_pack("clinic")
    assert clinic["industry"] == "Clinics"
    assert {a["id"] for a in clinic["agents"]} >= {"clinic_reception"}
    assert "appointments_booked" in {k["id"] for k in clinic["kpis"]}
