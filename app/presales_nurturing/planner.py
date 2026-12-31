"""Presales nurturing / cold outreach / lead recycling planner (P2 items 3+5+6).

Pure, deterministic planning only.  Nothing in this module sends a
message, places a call, or contacts a customer: every touch it produces
is a *queued, approval-gated* item (``approval_status="pending"``,
``send_mode="queued_only"``) for a human to approve through the existing
consent/approval path before any channel adapter is touched.

Item 3 -- 90-day follow-up/nurturing across call, WhatsApp and email
until a site visit is booked, with explicit stop conditions.
Item 5 -- cold-lead outreach: an old database re-contacted only with a
fresh, named reason to talk (a hook), never a bare "checking in".
Item 6 -- lead recycling: lost / no-response leads brought back when a
new launch matches their recorded preferences, with cooldown + dedupe.

Deviation note: LangGraph is not a declared dependency of this repo
(``requirements.txt`` carries ``google-genai`` only -- Gemini, no
OpenAI), so this module does not import it.  ``NurtureGraph`` below
mirrors the graph-interface pattern of PR #174 (``add_node`` /
``add_edge`` / ``set_entry_point`` / ``compile`` / ``invoke``) so the
planner can be swapped onto a real LangGraph ``StateGraph`` later
without changing callers.  No LLM is called here at all: template
selection is deterministic, so no API key is needed or read.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional

CHANNELS = ("call", "whatsapp", "email")

# Lead-pipeline words come from app.leads.status; "closed"/"no_response"
# are kept for callers that still use the older stage vocabulary.
STOP_STATUSES = {
    "visit_booked": "visit_booked",
    "won": "won",
    "lost": "lost",
    "closed": "lost",
}
STOP_EVENTS = ("visit_booked", "opted_out", "lost", "won", "max_attempts")
# Hard cap on touches per lead across the cadence (item 3 stop rule).
DEFAULT_MAX_ATTEMPTS = 13

# ---------------------------------------------------------------- cadence
# Day offsets from enrolment.  Every touch carries the fresh reason it
# exists (``reason``) and a stable ``template_key`` a channel adapter or
# a human caller can render; the goal of every touch is a booked visit.
CADENCE: List[Dict[str, Any]] = [
    {"day": 1, "channel": "whatsapp", "template_key": "nurture_welcome_value",
     "reason": "first useful option matched to the enquiry, not a greeting"},
    {"day": 2, "channel": "call", "template_key": "nurture_intro_call",
     "reason": "introduce the advisor and confirm budget/locality on voice"},
    {"day": 4, "channel": "whatsapp", "template_key": "nurture_matched_options",
     "reason": "two or three options that fit the confirmed requirement"},
    {"day": 7, "channel": "email", "template_key": "nurture_options_summary",
     "reason": "one-page summary of shortlisted options with prices"},
    {"day": 10, "channel": "call", "template_key": "nurture_check_in_call",
     "reason": "ask what did not fit so the shortlist can be corrected"},
    {"day": 14, "channel": "whatsapp", "template_key": "nurture_new_inventory",
     "reason": "new inventory in the preferred locality since last touch"},
    {"day": 21, "channel": "email", "template_key": "nurture_area_price_update",
     "reason": "locality price movement the buyer can verify"},
    {"day": 30, "channel": "call", "template_key": "nurture_requalify_call",
     "reason": "30-day re-qualification: budget, timeline, decision maker"},
    {"day": 40, "channel": "whatsapp", "template_key": "nurture_visit_invite",
     "reason": "concrete site-visit slots for the best-fit option"},
    {"day": 50, "channel": "email", "template_key": "nurture_visit_proof",
     "reason": "what a visit covers: sample flat, payment plan, possession"},
    {"day": 60, "channel": "call", "template_key": "nurture_fresh_options_call",
     "reason": "fresh options or a price change since the 30-day call"},
    {"day": 75, "channel": "whatsapp", "template_key": "nurture_last_options",
     "reason": "remaining units / closing inventory in the shortlist"},
    {"day": 90, "channel": "call", "template_key": "nurture_close_or_recycle",
     "reason": "final call: book a visit, or move the lead to recycling"},
]
CADENCE_DAYS = 90

# Fresh-reason hooks for cold outreach (item 5).  A campaign must name
# one hook and supply the concrete reason text; there is deliberately
# no generic "just checking in" hook.
COLD_HOOKS = {
    "new_launch": "a new launch matches the locality/budget on record",
    "price_drop": "a price drop on a project the lead enquired about",
    "new_inventory_match": "new inventory matching the old requirement",
    "ready_to_move": "ready-to-move units now available in the locality",
    "payment_plan": "a new payment plan / subvention offer",
    "site_visit_weekend": "a site-visit weekend with confirmed slots",
    "area_price_update": "a verifiable price update for the locality",
}
DEFAULT_COLD_AFTER_DAYS = 90
DEFAULT_RECYCLE_COOLDOWN_DAYS = 45
RECYCLABLE_STAGES = ("lost", "closed", "no_response")


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _lead_key(lead: Dict[str, Any]) -> str:
    """Dedupe identity: phone digits, else email, else lead id."""
    phone = _digits(lead.get("phone"))
    if phone:
        return "phone:" + phone[-10:]
    email = str(lead.get("email") or "").strip().lower()
    if email:
        return "email:" + email
    return "id:%s" % lead.get("id")


def stop_reason(lead: Dict[str, Any], attempts: Optional[int] = None,
                max_attempts: Optional[int] = None) -> Optional[str]:
    """Why nurturing must not touch this lead, or None if it may.

    Stop conditions (item 3): visit booked, opt-out, lost (and won --
    a closed deal needs no nurturing) and max attempts reached.
    Checked before every plan, again before every queued touch is
    approved, and again at dispatch-plan time
    (app.presales_dispatch), because a lead can book/opt out/be lost
    or exhaust attempts between queueing and dispatch.
    """
    if lead.get("opted_out"):
        return "opted_out"
    if lead.get("visit_booked"):
        return "visit_booked"
    status = str(lead.get("status") or lead.get("stage") or "").strip().lower()
    reason = STOP_STATUSES.get(status)
    if reason is not None:
        return reason
    cap = DEFAULT_MAX_ATTEMPTS if max_attempts is None else max_attempts
    used = lead.get("attempts") if attempts is None else attempts
    if used is not None and cap is not None and int(used) >= int(cap):
        return "max_attempts"
    return None


def plan_nurturing(lead: Dict[str, Any],
                   start_at: Optional[datetime] = None,
                   attempts: int = 0,
                   max_attempts: int = DEFAULT_MAX_ATTEMPTS
                   ) -> Dict[str, Any]:
    """The 90-day cadence for one lead, or an honest stopped/empty plan.

    ``attempts`` already made count against ``max_attempts``: the plan
    never queues more touches than the remaining allowance.
    """
    start = _aware(start_at) or datetime.now(timezone.utc)
    reason = stop_reason(lead, attempts=attempts, max_attempts=max_attempts)
    if reason is not None:
        return {"lead_id": lead.get("id"), "status": "stopped",
                "stop_reason": reason, "cadence_days": CADENCE_DAYS,
                "touches": [], "empty_reason": "stopped:%s" % reason}
    remaining = max(0, int(max_attempts) - int(attempts))
    touches = []
    for step, item in enumerate(CADENCE[:remaining], start=1):
        touches.append({
            "step": step,
            "day": item["day"],
            "channel": item["channel"],
            "template_key": item["template_key"],
            "reason": item["reason"],
            "goal": "visit_booked",
            "due_at": (start + timedelta(days=item["day"])).isoformat(),
            "approval_status": "pending",
            "send_mode": "queued_only",
        })
    return {"lead_id": lead.get("id"), "status": "active",
            "stop_reason": None, "cadence_days": CADENCE_DAYS,
            "started_at": start.isoformat(), "touches": touches,
            "empty_reason": None}


def next_due_touch(plan: Dict[str, Any], now: Optional[datetime] = None,
                   completed_steps: Iterable[int] = ()) -> Optional[Dict[str, Any]]:
    """Earliest uncompleted touch due at/before ``now``; None if none.

    A stopped plan never yields a touch, even if one was due earlier.
    """
    if plan.get("status") != "active":
        return None
    moment = _aware(now) or datetime.now(timezone.utc)
    done = set(completed_steps)
    for touch in plan.get("touches", []):
        if touch["step"] in done:
            continue
        due = _aware(datetime.fromisoformat(touch["due_at"]))
        if due is not None and due <= moment:
            return touch
        return None  # touches are day-ordered; later ones are not due yet
    return None


def apply_stop_event(plan: Dict[str, Any], event: str) -> Dict[str, Any]:
    """Cancel every pending touch when a stop event lands mid-cadence."""
    if event not in STOP_EVENTS:
        raise ValueError("unknown stop event: %r" % (event,))
    cancelled = [dict(t, approval_status="cancelled", cancelled_reason=event)
                 for t in plan.get("touches", [])
                 if t.get("approval_status") == "pending"]
    return {**plan, "status": "stopped", "stop_reason": event,
            "touches": cancelled, "empty_reason": "stopped:%s" % event}


# ------------------------------------------------------------ cold outreach
def _channel_reachable(lead: Dict[str, Any], channel: str) -> bool:
    if channel == "email":
        return bool(str(lead.get("email") or "").strip())
    return len(_digits(lead.get("phone"))) >= 10


def build_cold_campaign(leads: Iterable[Dict[str, Any]], hook: str,
                        fresh_reason: str, channel: str = "whatsapp",
                        now: Optional[datetime] = None,
                        cold_after_days: int = DEFAULT_COLD_AFTER_DAYS,
                        limit: int = 100) -> Dict[str, Any]:
    """Queue an old-database re-contact, gated on a fresh reason (item 5).

    A lead qualifies only if it has been untouched for at least
    ``cold_after_days`` (or was never contacted), has not opted out, is
    not already visit-booked/won, and is reachable on ``channel``.
    Duplicates (same phone/email) are queued once.  Skipped leads are
    reported with reasons -- never silently dropped, never faked.
    """
    if hook not in COLD_HOOKS:
        raise ValueError("unknown cold-outreach hook: %r (known: %s)"
                         % (hook, ", ".join(sorted(COLD_HOOKS))))
    if not str(fresh_reason or "").strip():
        raise ValueError("cold outreach needs a fresh reason to talk")
    if channel not in CHANNELS:
        raise ValueError("unknown channel: %r" % (channel,))
    if limit < 1:
        raise ValueError("limit must be at least 1")
    moment = _aware(now) or datetime.now(timezone.utc)
    cutoff = moment - timedelta(days=cold_after_days)
    queue: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    seen = set()
    for lead in leads:
        key = _lead_key(lead)
        if key in seen:
            skipped.append({"lead_id": lead.get("id"), "reason": "duplicate"})
            continue
        seen.add(key)
        reason = stop_reason(lead)
        # Lost leads belong to recycling (item 6), not cold outreach.
        if reason is not None:
            skipped.append({"lead_id": lead.get("id"),
                            "reason": "stopped:%s" % reason})
            continue
        last = _aware(lead.get("last_contact_at") or lead.get("created_at"))
        if last is not None and last > cutoff:
            skipped.append({"lead_id": lead.get("id"), "reason": "not_cold_yet"})
            continue
        if not _channel_reachable(lead, channel):
            skipped.append({"lead_id": lead.get("id"),
                            "reason": "unreachable_on_%s" % channel})
            continue
        if len(queue) >= limit:
            skipped.append({"lead_id": lead.get("id"), "reason": "over_limit"})
            continue
        queue.append({
            "lead_id": lead.get("id"), "channel": channel, "hook": hook,
            "template_key": "cold_%s" % hook,
            "reason": str(fresh_reason).strip(),
            "goal": "visit_booked",
            "approval_status": "pending", "send_mode": "queued_only",
        })
    return {"hook": hook, "channel": channel, "queue": queue,
            "skipped": skipped,
            "empty_reason": None if queue else "no_eligible_cold_leads"}


# ---------------------------------------------------------------- recycling
def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def match_launch(lead: Dict[str, Any], launch: Dict[str, Any]) -> Dict[str, Any]:
    """Score one launch against a lead's recorded preferences.

    Only recorded preferences count -- a lead with no preference on
    record scores 0 and is not recycled on a guess.
    """
    reasons: List[str] = []
    score = 0
    if _norm(lead.get("locality")) and \
            _norm(lead.get("locality")) == _norm(launch.get("locality")):
        score += 40
        reasons.append("locality:%s" % launch.get("locality"))
    if lead.get("bhk") is not None and launch.get("bhk") is not None \
            and int(lead["bhk"]) == int(launch["bhk"]):
        score += 25
        reasons.append("bhk:%s" % launch.get("bhk"))
    budget = lead.get("budget")
    low, high = launch.get("budget_min"), launch.get("budget_max")
    if budget is not None and low is not None and high is not None \
            and int(low) <= int(budget) <= int(high):
        score += 25
        reasons.append("budget_in_range")
    if _norm(lead.get("property_type")) and \
            _norm(lead.get("property_type")) == _norm(launch.get("property_type")):
        score += 10
        reasons.append("property_type:%s" % launch.get("property_type"))
    return {"score": score, "match_reasons": reasons}


def build_recycling_pool(leads: Iterable[Dict[str, Any]],
                         launch: Dict[str, Any],
                         now: Optional[datetime] = None,
                         cooldown_days: int = DEFAULT_RECYCLE_COOLDOWN_DAYS,
                         min_score: int = 40,
                         limit: int = 100) -> Dict[str, Any]:
    """Lost/no-response leads matched to a new launch (item 6).

    Cooldown: a lead recycled or contacted inside ``cooldown_days`` is
    skipped, so recycling cannot become weekly spam.  Dedupe by
    phone/email.  Opted-out, visit-booked and won leads never enter
    the pool.  Queueing a recycled lead does not change its pipeline
    status -- ``lost`` is terminal in app.leads.status, so a human
    must explicitly reopen it; this planner only queues the touch.
    """
    if not str(launch.get("name") or "").strip():
        raise ValueError("recycling needs a named launch to match against")
    if limit < 1:
        raise ValueError("limit must be at least 1")
    moment = _aware(now) or datetime.now(timezone.utc)
    cooldown_cutoff = moment - timedelta(days=cooldown_days)
    queue: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    seen = set()
    for lead in leads:
        key = _lead_key(lead)
        if key in seen:
            skipped.append({"lead_id": lead.get("id"), "reason": "duplicate"})
            continue
        seen.add(key)
        if lead.get("opted_out"):
            skipped.append({"lead_id": lead.get("id"),
                            "reason": "stopped:opted_out"})
            continue
        status = _norm(lead.get("status") or lead.get("stage"))
        if status not in RECYCLABLE_STAGES:
            skipped.append({"lead_id": lead.get("id"),
                            "reason": "not_recyclable:%s" % (status or "unknown")})
            continue
        last = _aware(lead.get("last_recycled_at")
                      or lead.get("last_contact_at"))
        if last is not None and last > cooldown_cutoff:
            skipped.append({"lead_id": lead.get("id"), "reason": "in_cooldown"})
            continue
        match = match_launch(lead, launch)
        if match["score"] < min_score:
            skipped.append({"lead_id": lead.get("id"),
                            "reason": "launch_mismatch",
                            "score": match["score"]})
            continue
        if len(queue) >= limit:
            skipped.append({"lead_id": lead.get("id"), "reason": "over_limit"})
            continue
        queue.append({
            "lead_id": lead.get("id"), "channel": "whatsapp",
            "template_key": "recycle_new_launch",
            "reason": "new launch %s matches the old requirement (%s)"
                      % (launch["name"], ", ".join(match["match_reasons"])),
            "launch_id": launch.get("id"), "launch_name": launch["name"],
            "score": match["score"], "match_reasons": match["match_reasons"],
            "goal": "visit_booked",
            "approval_status": "pending", "send_mode": "queued_only",
        })
    queue.sort(key=lambda item: -item["score"])
    return {"launch": {"id": launch.get("id"), "name": launch["name"]},
            "queue": queue, "skipped": skipped,
            "empty_reason": None if queue else "no_recyclable_leads_matched"}


# ------------------------------------------------------------- graph shape
class GraphError(ValueError):
    """Bad graph wiring (duplicate node, unknown edge target, cycle)."""


class NurtureGraph:
    """add_node/add_edge/set_entry_point/compile, mirroring PR #174.

    LangGraph is not a declared dependency (see module docstring), so
    this is the same interface without the import; the compiled graph
    exposes ``invoke(state)`` exactly like #174's compiled pack graph.
    """

    def __init__(self) -> None:
        self._nodes: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {}
        self._edges: Dict[str, Optional[str]] = {}
        self._entry: Optional[str] = None

    def add_node(self, name: str,
                 fn: Callable[[Dict[str, Any]], Dict[str, Any]]) -> None:
        if name in self._nodes:
            raise GraphError("graph: duplicate node %r" % name)
        self._nodes[name] = fn

    def add_edge(self, source: str, target: Optional[str]) -> None:
        self._edges[source] = target

    def set_entry_point(self, name: str) -> None:
        self._entry = name

    def compile(self) -> "CompiledNurtureGraph":
        if self._entry is None or self._entry not in self._nodes:
            raise GraphError("graph: entry point %r is not a node"
                             % (self._entry,))
        for source, target in self._edges.items():
            if source not in self._nodes:
                raise GraphError("graph: edge from unknown node %r" % source)
            if target is not None and target not in self._nodes:
                raise GraphError("graph: edge to unknown node %r" % target)
        return CompiledNurtureGraph(dict(self._nodes), dict(self._edges),
                                    self._entry)


class CompiledNurtureGraph:
    def __init__(self, nodes: Dict[str, Callable], edges: Dict[str, Optional[str]],
                 entry: str) -> None:
        self._nodes, self._edges, self._entry = nodes, edges, entry

    def invoke(self, state: Dict[str, Any]) -> Dict[str, Any]:
        order: List[str] = []
        seen = set()
        current: Optional[str] = self._entry
        while current is not None:
            if current in seen:
                raise GraphError("graph: cycle at node %r" % current)
            seen.add(current)
            order.append(current)
            current = self._edges.get(current)
        for name in order:
            update = self._nodes[name](state)
            if update:
                state.update(update)
        return state


def build_presales_graph() -> CompiledNurtureGraph:
    """assess_stop -> plan_cadence -> queue_preview (never sends)."""

    def assess_stop(state: Dict[str, Any]) -> Dict[str, Any]:
        return {"stop_reason": stop_reason(state.get("lead") or {})}

    def plan_cadence(state: Dict[str, Any]) -> Dict[str, Any]:
        return {"plan": plan_nurturing(state.get("lead") or {},
                                       state.get("start_at"))}

    def queue_preview(state: Dict[str, Any]) -> Dict[str, Any]:
        plan = state.get("plan") or {}
        return {"queue": [t for t in plan.get("touches", [])
                          if t.get("approval_status") == "pending"],
                "send_mode": "queued_only"}

    graph = NurtureGraph()
    graph.add_node("assess_stop", assess_stop)
    graph.add_node("plan_cadence", plan_cadence)
    graph.add_node("queue_preview", queue_preview)
    graph.set_entry_point("assess_stop")
    graph.add_edge("assess_stop", "plan_cadence")
    graph.add_edge("plan_cadence", "queue_preview")
    graph.add_edge("queue_preview", None)
    return graph.compile()
