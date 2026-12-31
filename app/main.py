"""FastAPI service.

The dashboard routes that already exist keep their contract; everything behind them is
now database backed and tenant scoped. New routes are additive.
"""
import json
import threading
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import settings
from .decisions.engine import DecisionEngine, DecisionValidationError
from .decisions.policies import DEFAULT_POLICIES
from .decisions.store import DecisionMetric, DecisionPolicy
from .db import SessionLocal, engine, get_db, init_db
from .demo.industries import (DEFAULT_PACK, UnknownPackError, known_pack_key,
                              load_known_pack, pack_payload,
                              resolve_requested_pack)
from .models import (Agent, AuditEvent, EventOutbox, Industry, Membership, TaskRun, Tenant,
                     User, WorkflowRun, utcnow)
from .orchestrator import APPROVAL_STEPS, decide, enqueue, claim, complete, fail, request_approval
from .runtime import get_provider
from .observability import HardeningMiddleware
from .security import (current_user, demo_read_tenant_id, hash_password,
                       issue_token, resolve_tenant, revoke_token,
                       verify_password)
from .taxonomy import preview, seed_taxonomy
from .tooling import grant_permissions, tools_for_agent
from .voice.profiles import resolve_voice_profile

PALETTE = ["#cdbcff", "#b9e2ff", "#ffd1e8", "#c8f0d9", "#ffe7b9", "#dcf3b9", "#c1eaff", "#ffcaca"]


# ---------------------------------------------------------------- schemas
class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    name: str = ""
    company: str
    industry: str = "marketing-agency"


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class AgentRequest(BaseModel):
    name: str
    department: str
    role: str = ""
    connector: str = ""


class DecideRequest(BaseModel):
    decision_type: str
    input: Any
    state: dict | None = None
    high_impact: bool = False
    workflow: str | None = None


class DecisionPolicyRequest(BaseModel):
    provider: str = "auto"
    threshold: float = 0.7
    enabled: bool = True


class RunRequest(BaseModel):
    lead: Dict[str, Any]
    thread_id: Optional[str] = None


class PreviewRequest(BaseModel):
    industry: str
    activities: List[str] = []


# ---------------------------------------------------------------- helpers
def audit(db: Session, tenant_id: int, actor: str, action: str, target: str = "", meta: Dict[str, Any] | None = None) -> None:
    db.add(AuditEvent(tenant_id=tenant_id, actor=actor, action=action, target=target,
                      meta=json.dumps(meta or {}, ensure_ascii=False)))


def ensure_demo(db: Session) -> None:
    if not settings.demo_mode:
        return
    tenant = db.scalar(select(Tenant).where(Tenant.slug == settings.demo_tenant_slug))
    if tenant is None:
        tenant = Tenant(slug=settings.demo_tenant_slug, name="Demo Company")
        db.add(tenant)
        db.flush()
        user = User(email="demo@agentos.local", name="Demo Owner", password_hash=hash_password("demo-pass-123"))
        db.add(user)
        db.flush()
        db.add(Membership(tenant_id=tenant.id, user_id=user.id, role="owner"))
    if db.scalar(select(Agent).where(Agent.tenant_id == tenant.id)) is None:
        seed = [("Neha", "leads", "Lead responder"),
                ("Divya", "outreach", "Outreach agent"),
                ("Pooja", "calling", "Calling agent"),
                ("Isha", "followup", "Follow-up agent"),
                ("Arjun", "crm", "CRM steward"), ("Deepak", "content", "Writer")]
        for name, dept, role in seed:
            gender, voice = resolve_voice_profile(name)
            db.add(Agent(tenant_id=tenant.id, name=name, department=dept, role=role,
                         skills="conversation, follow-up", gender=gender, voice=voice))
    db.commit()


def department_cards(db: Session, tenant_id: int) -> List[Dict[str, Any]]:
    agents = db.scalars(select(Agent).where(Agent.tenant_id == tenant_id)).all()
    seen: List[str] = []
    for agent in agents:
        if agent.department not in seen:
            seen.append(agent.department)
    counts = {slug: sum(1 for a in agents if a.department == slug) for slug in seen}
    return [{"id": slug, "key": slug, "name": slug.replace("_", " ").replace("-", " ").title(),
             "count": counts[slug], "color": PALETTE[i % len(PALETTE)],
             "x": i % 4, "y": i // 4} for i, slug in enumerate(seen)]


def agent_dict(agent: Agent, tools: List[str] | None = None) -> Dict[str, Any]:
    gender, voice = resolve_voice_profile(agent.name, agent.gender, agent.voice)
    return {"id": "ag_%d" % agent.id, "name": agent.name, "department": agent.department,
            "role": agent.role, "skills": [s for s in agent.skills.split(",") if s],
            "status": agent.status, "current_task": agent.current_task,
            "gender": gender, "voice": voice,
            "stats": {"done_today": 0, "failed_today": 0}, "tools": tools or []}


def requested_pack(query_pack: Optional[str], header_pack: str) -> Optional[str]:
    """Pack for this request: ?pack= wins over X-Pack; neither = legacy default.

    An explicitly requested but unknown pack is a clear 404, never a
    silent fall-back to another industry's demo.
    """
    key = resolve_requested_pack(query_pack, header_pack)
    if key is None:
        return None
    try:
        load_known_pack(key)
    except UnknownPackError:
        raise HTTPException(status_code=404,
                            detail="unknown pack: %s" % key) from None
    return key


def execute_task(db: Session, task: TaskRun) -> None:
    from .company.workforce import mark_idle, mark_working, pick_agent
    from .models import UsageRecord

    run = db.get(WorkflowRun, task.run_id)
    payload = json.loads(run.payload) if run else {}
    agent = pick_agent(db, task.tenant_id, task.step)
    if agent is None:
        complete(db, task, {"text": "no agent available"})
        return
    mark_working(db, agent, task.step, payload)
    if task.step in APPROVAL_STEPS:
        mark_idle(agent)
        request_approval(db, task, "Approval required before %s" % task.step)
        return
    try:
        result = get_provider().run(agent, task.step, payload)
        db.add(UsageRecord(
            tenant_id=task.tenant_id, agent_id=agent.id,
            provider=result.get("provider", "deterministic"),
            tokens_in=result.get("tokens_in", 0),
            tokens_out=result.get("tokens_out", 0),
            cost_micros=result.get("cost_micros", 0)))
        mark_idle(agent)
        complete(db, task, result)
    except Exception as exc:  # noqa: BLE001
        mark_idle(agent)
        fail(db, task, str(exc))


def worker_loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            with SessionLocal() as db:
                task = claim(db)
                if task is not None:
                    execute_task(db, task)
                    continue
        except Exception:  # noqa: BLE001 - the loop must survive a bad task
            time.sleep(1)
        time.sleep(0.5)


# ---------------------------------------------------------------- app
@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    from .migrations.agent_voice import apply as apply_agent_voice
    apply_agent_voice(engine)
    with SessionLocal() as db:
        seed_taxonomy(db)
        ensure_demo(db)
        from .migrations.lead_status import apply as apply_lead_status
        apply_lead_status(engine)
        from .demo.seed import seed_demo
        seed_demo(db, ["real_estate"])
        from .demo.real_estate import ensure_real_estate_demo
        ensure_real_estate_demo(db)
    from .workflows import it_workforce, lead_response, missed_call, real_estate_workforce
    lead_response.register()
    missed_call.register()
    it_workforce.register()
    real_estate_workforce.register()
    stop = threading.Event()
    thread = threading.Thread(target=worker_loop, args=(stop,), daemon=True)
    thread.start()
    yield
    stop.set()


def create_app() -> FastAPI:
    # Production never serves the API schema/docs publicly; other
    # environments keep them for local development.
    _prod = settings.environment.strip().lower() in ("production", "prod")
    app = FastAPI(title="AI Workforce OS", version=settings.app_version,
                  lifespan=lifespan,
                  openapi_url=None if _prod else "/openapi.json",
                  docs_url=None if _prod else "/docs",
                  redoc_url=None if _prod else "/redoc")
    # M-PROD-07: rate limits, security headers, X-Request-ID, JSON logs.
    app.add_middleware(HardeningMiddleware)
    from .tenants.routes import router as tenants_router
    app.include_router(tenants_router)
    try:  # voice is optional: it needs the livekit SDK, the API must boot without it
        from .voice.routes import router as voice_router
        app.include_router(voice_router)
    except ImportError:
        app.state.voice_available = False
    from .packs.routes import router as packs_router
    app.include_router(packs_router)
    from .meetings.routes import router as meeting_router
    app.include_router(meeting_router)
    from .agents.routes import router as agents_router
    app.include_router(agents_router)
    from .leads.routes import router as leads_router
    app.include_router(leads_router)

    from .budgets.routes import router as budgets_router
    from .budgets.service import BudgetExceededError, audit_exceeded
    app.include_router(budgets_router)

    @app.exception_handler(BudgetExceededError)
    def budget_exceeded(request: Request, exc: BudgetExceededError) -> JSONResponse:
        with SessionLocal() as audit_db:
            audit_exceeded(audit_db, exc, actor="api")
        return JSONResponse(status_code=402, content={"detail": exc.detail()})

    @app.get("/api/health")
    def health() -> Dict[str, Any]:
        return {"status": "ok", "version": settings.app_version, "environment": settings.environment}

    @app.get("/healthz")
    def healthz() -> Dict[str, Any]:
        # Liveness only: no auth, no DB, never rate limited.
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz(db: Session = Depends(get_db)) -> JSONResponse:
        # Readiness: the DB must answer. The body stays honest and bare:
        # no DSN, no exception text, nothing an unauthenticated probe
        # could learn from beyond ready / not ready.
        try:
            db.execute(select(1))
        except Exception:  # noqa: BLE001
            return JSONResponse(status_code=503,
                                content={"status": "not_ready", "database": "error"})
        return JSONResponse(status_code=200,
                            content={"status": "ready", "database": "ok"})

    from .properties.routes import router as property_router
    app.include_router(property_router)
    from .realestate.routes import router as realestate_router  # M4
    app.include_router(realestate_router)

    @app.get("/api/ready")
    def ready(db: Session = Depends(get_db)) -> Dict[str, Any]:
        db.execute(select(1))
        return {"status": "ready", "database": "ok"}

    from .reports.routes import router as reports_router
    app.include_router(reports_router)
    from .ops.routes import router as ops_router
    app.include_router(ops_router)
    from .company.routes import router as company_router
    app.include_router(company_router)
    from .integrations.routes import router as integrations_router
    app.include_router(integrations_router)
    from .tool_safety.routes import router as tool_safety_router
    app.include_router(tool_safety_router)
    # ---- auth
    from .visits.routes import router as visits_router
    app.include_router(visits_router)
    from .presales_nurturing.routes import router as presales_nurturing_router
    app.include_router(presales_nurturing_router)
    from .presales.routes import router as presales_router
    app.include_router(presales_router)

    @app.post("/api/auth/register")
    def register(req: RegisterRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
        if db.scalar(select(User).where(User.email == req.email)):
            raise HTTPException(status_code=409, detail="email already registered")
        industry = db.scalar(select(Industry).where(Industry.slug == req.industry))
        if industry is None:
            raise HTTPException(status_code=400, detail="unknown industry")
        tenant = Tenant(slug="t-" + uuid.uuid4().hex[:10], name=req.company, pack_key=req.industry)
        db.add(tenant)
        db.flush()
        user = User(email=req.email, name=req.name, password_hash=hash_password(req.password))
        db.add(user)
        db.flush()
        db.add(Membership(tenant_id=tenant.id, user_id=user.id, role="owner"))
        audit(db, tenant.id, req.email, "tenant.created", req.company, {"industry": req.industry})
        db.commit()
        return {"token": issue_token(user.id), "tenant_id": tenant.id}

    from .connectors.webhook import router as whatsapp_webhook_router
    app.include_router(whatsapp_webhook_router)

    @app.post("/api/auth/login")
    def login(req: LoginRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
        user = db.scalar(select(User).where(User.email == req.email))
        if user is None or not verify_password(req.password, user.password_hash):
            raise HTTPException(status_code=401, detail="invalid credentials")
        return {"token": issue_token(user.id)}

    @app.post("/api/auth/logout")
    def logout(authorization: str = Header(default=""),
               user: User = Depends(current_user)) -> Dict[str, Any]:
        # Revoke exactly the presented token; the user's other sessions
        # (different jti) keep working. See app/security.py revocation.
        revoke_token(authorization.split(" ", 1)[1])
        return {"ok": True, "revoked": True}

    @app.get("/api/me")
    def me(user: User = Depends(current_user), db: Session = Depends(get_db)) -> Dict[str, Any]:
        tenant_id = resolve_tenant(user, db)
        return {"id": user.id, "email": user.email, "name": user.name, "tenant_id": tenant_id}

    # ---- taxonomy
    @app.get("/api/industries")
    def industries(db: Session = Depends(get_db)) -> List[Dict[str, Any]]:
        # Public catalogue; pack_key links each industry to its demo pack
        # (null when no installed pack matches the industry slug).
        return [{"slug": i.slug, "name": i.name, "summary": i.summary,
                 "pack_key": known_pack_key(i.slug)}
                for i in db.scalars(select(Industry).order_by(Industry.name)).all()]

    @app.post("/api/onboarding/preview")
    def onboarding_preview(req: PreviewRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
        result = preview(db, req.industry, req.activities)
        if result["industry"] is None:
            raise HTTPException(status_code=404, detail="unknown industry")
        return result

    # ---- dashboard contract (kept for the existing UI)
    # Demo reads are behind demo_read_tenant_id: public only in DEMO_MODE
    # (explicit demo tenant), otherwise a bearer token is required (401)
    # and X-Tenant-Id can only select among the caller's memberships.
    # Pack-aware demo reads (M-PROD-02): optional ?pack=<slug> or X-Pack
    # header (query wins). No pack = the legacy real-estate demo response,
    # unchanged keys. A pack = that pack's demo profile, department
    # cards, agents and pack-specific KPI keys. Unknown pack = 404.
    @app.get("/api/bootstrap")
    def bootstrap(pack: Optional[str] = Query(default=None),
                  x_pack: str = Header(default="", alias="X-Pack"),
                  tenant_id: int = Depends(demo_read_tenant_id),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
        pack_key = requested_pack(pack, x_pack)
        if pack_key is not None:
            return pack_payload(db, pack_key)
        tenant_row = db.get(Tenant, tenant_id)
        agents = [agent_dict(a, tools_for_agent(db, a)) for a in db.scalars(select(Agent).where(Agent.tenant_id == tenant_id)).all()]
        pending = [{"thread_id": r.idempotency_key, "run_id": r.id,
                    "leads": json.loads(r.payload).get("lead", {}), "next": ["send"]}
                   for r in db.scalars(select(WorkflowRun).where(
                       WorkflowRun.tenant_id == tenant_id, WorkflowRun.status == "running")).all()]
        from .demo.real_estate import company_profile
        return {"company": company_profile(tenant_row),
                "departments": department_cards(db, tenant_id), "agents": agents,
                "connectors": [], "templates": {}, "pending": pending}

    @app.get("/api/kpis")
    def kpis(pack: Optional[str] = Query(default=None),
             x_pack: str = Header(default="", alias="X-Pack"),
             tenant_id: int = Depends(demo_read_tenant_id),
             db: Session = Depends(get_db)) -> Dict[str, Any]:
        """Numbers the office shows. Every value is counted from rows, never invented.

        With a pack, exactly that pack's KPI keys come back (DB counts or
        null where unrecorded); without one, the legacy keys are unchanged.
        """
        pack_key = requested_pack(pack, x_pack)
        if pack_key is not None:
            return pack_payload(db, pack_key)["kpis"]
        start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        runs = db.scalars(select(WorkflowRun).where(
            WorkflowRun.tenant_id == tenant_id, WorkflowRun.created_at >= start)).all()
        visits = [r for r in db.scalars(select(WorkflowRun).where(
            WorkflowRun.tenant_id == tenant_id)).all() if "visit" in (r.payload or "").lower()
            and "book" in (r.payload or "").lower()]
        pending = db.scalar(select(func.count()).select_from(TaskRun).where(
            TaskRun.tenant_id == tenant_id, TaskRun.step.in_(tuple(APPROVAL_STEPS))))
        queued = [r for r in runs if r.status in ("queued", "running")]
        foot = "waiting for work" if not runs else ("%d in pipeline" % len(queued))
        return {"leads_today": len(runs), "leads_foot": foot,
                "first_reply_seconds": None, "visits_booked": len(visits),
                "cost_per_lead": None, "approvals_waiting": int(pending or 0)}

    @app.get("/api/agents")
    def list_agents(pack: Optional[str] = Query(default=None),
                    x_pack: str = Header(default="", alias="X-Pack"),
                    tenant_id: int = Depends(demo_read_tenant_id),
                    db: Session = Depends(get_db)) -> List[Dict[str, Any]]:
        pack_key = requested_pack(pack, x_pack)
        if pack_key is not None:
            return pack_payload(db, pack_key)["agents"]
        return [agent_dict(a, tools_for_agent(db, a)) for a in db.scalars(select(Agent).where(Agent.tenant_id == tenant_id)).all()]

    @app.get("/api/departments")
    def list_departments(pack: Optional[str] = Query(default=None),
                         x_pack: str = Header(default="", alias="X-Pack"),
                         tenant_id: int = Depends(demo_read_tenant_id),
                    db: Session = Depends(get_db)) -> List[Dict[str, Any]]:
        pack_key = requested_pack(pack, x_pack)
        if pack_key is not None:
            return pack_payload(db, pack_key)["departments"]
        return department_cards(db, tenant_id)

    @app.get("/api/industry-demo")
    def industry_demo(pack: Optional[str] = Query(default=None),
                      x_pack: str = Header(default="", alias="X-Pack"),
                      tenant_id: int = Depends(demo_read_tenant_id),
                      db: Session = Depends(get_db)) -> Dict[str, Any]:
        """Combined pack demo: company + departments + agents + kpis.

        Same ?pack=/X-Pack precedence as the other demo reads; with
        neither, the default real-estate (Ghar Leads) demo is returned.
        """
        pack_key = requested_pack(pack, x_pack) or DEFAULT_PACK
        return pack_payload(db, pack_key)

    @app.post("/api/agents")
    def create_agent(req: AgentRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
        tenant_row = db.scalar(select(Tenant).where(Tenant.slug == settings.demo_tenant_slug))
        tenant_id = tenant_row.id if tenant_row else 1
        known = {d["id"] for d in department_cards(db, tenant_id)}
        if req.department not in known:
            raise HTTPException(status_code=400, detail="unknown department")
        gender, voice = resolve_voice_profile(req.name)
        agent = Agent(tenant_id=tenant_id, name=req.name, department=req.department,
                      role=req.role, gender=gender, voice=voice)
        db.add(agent)
        audit(db, tenant_id, "dashboard", "agent.created", req.name, {"department": req.department})
        db.add(EventOutbox(tenant_id=tenant_id, kind="agent.added", payload=json.dumps({"name": req.name})))
        db.commit()
        grant_permissions(db, tenant_id)
        return agent_dict(agent, tools_for_agent(db, agent))

    @app.get("/api/events")
    async def events(since: int = Query(default=0)) -> StreamingResponse:
        async def stream():
            last = since
            while True:
                with SessionLocal() as db:
                    rows = db.scalars(select(EventOutbox).where(EventOutbox.id > last)
                                      .order_by(EventOutbox.id).limit(50)).all()
                    for row in rows:
                        last = row.id
                        event = {"id": str(row.id), "ts": row.created_at.timestamp(), "kind": row.kind,
                                 "payload": json.loads(row.payload)}
                        yield "data: %s\n\n" % json.dumps(event)
                await __import__("asyncio").sleep(0.7)
        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ---- runs and approvals
    @app.post("/api/run")
    def run_outreach(req: RunRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
        tenant_row = db.scalar(select(Tenant).where(Tenant.slug == settings.demo_tenant_slug))
        tenant_id = tenant_row.id if tenant_row else 1
        key = req.thread_id or uuid.uuid4().hex
        run = enqueue(db, tenant_id, "outreach", {"lead": req.lead}, key)
        return {"thread_id": run.idempotency_key, "run_id": run.id, "status": run.status}

    @app.post("/api/approvals/{thread_id}")
    def approval(thread_id: str, decision: str = "approve", db: Session = Depends(get_db)) -> Dict[str, Any]:
        if decision not in ("approve", "reject"):
            raise HTTPException(status_code=400, detail="decision must be approve or reject")
        tenant_row = db.scalar(select(Tenant).where(Tenant.slug == settings.demo_tenant_slug))
        tenant_id = tenant_row.id if tenant_row else 1
        ok = decide(db, tenant_id, thread_id, decision == "approve", "dashboard")
        if not ok:
            raise HTTPException(status_code=404, detail="no pending approval")
        return {"ok": True, "decision": decision}

    @app.get("/api/runs/{run_id}")
    def run_detail(run_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Dict[str, Any]:
        tenant_id = resolve_tenant(user, db)
        run = db.get(WorkflowRun, run_id)
        if run is None or run.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail="run not found")
        tasks = db.scalars(select(TaskRun).where(TaskRun.run_id == run.id)).all()
        return {"id": run.id, "status": run.status, "workflow": run.workflow_key,
                "tasks": [{"step": t.step, "status": t.status, "attempts": t.attempts} for t in tasks]}

    # ---- decision layer (Jev optional, rules fallback)
    @app.post("/api/decide")
    def decide_endpoint(req: DecideRequest, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Dict[str, Any]:
        tenant_id = resolve_tenant(user, db)
        engine = DecisionEngine(db=db, tenant_id=tenant_id)
        try:
            result = engine.decide(__import__("app.decisions.types", fromlist=["DecisionRequest"]).DecisionRequest(
                decision_type=req.decision_type, input=req.input, questions=__import__("app.decisions.policies", fromlist=["QUESTION_SETS"]).QUESTION_SETS.get(req.decision_type, []), 
                state=req.state, high_impact=req.high_impact, tenant_id=tenant_id, workflow=req.workflow))
        except DecisionValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return {"decision_type": result.decision_type, "answers": result.answers, "provider": result.provider, "confidence": result.confidence, "human_review": result.human_review, "fallback_used": result.fallback_used, "latency_ms": result.latency_ms}

    @app.get("/api/admin/decisions")
    def decision_admin(user: User = Depends(current_user), db: Session = Depends(get_db)) -> Dict[str, Any]:
        tenant_id = resolve_tenant(user, db)
        overrides = {p.decision_type: p for p in db.scalars(select(DecisionPolicy).where(DecisionPolicy.tenant_id == tenant_id)).all()}
        policies = {k: {"threshold": v["threshold"], "high_impact": v["high_impact"], "provider": overrides[k].provider if k in overrides else "auto", "enabled": overrides[k].enabled if k in overrides else True} for k, v in DEFAULT_POLICIES.items()}
        metrics = db.scalars(select(DecisionMetric).where(DecisionMetric.tenant_id == tenant_id).order_by(DecisionMetric.id.desc()).limit(200)).all()
        summary = {"total": len(metrics), "fallback": sum(1 for m in metrics if m.fallback_used), "human_review": sum(1 for m in metrics if m.human_review), "avg_latency_ms": int(sum(m.latency_ms for m in metrics) / len(metrics)) if metrics else 0, "avg_confidence": round(sum(m.confidence for m in metrics) / len(metrics), 3) if metrics else 0}
        return {"policies": policies, "jev_configured": bool(__import__("os").getenv("JEV_API_KEY")), "metrics": summary}

    @app.put("/api/admin/decisions/{decision_type}")
    def decision_policy_update(decision_type: str, req: DecisionPolicyRequest, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Dict[str, Any]:
        tenant_id = resolve_tenant(user, db)
        if req.provider not in ("auto", "jev", "rules"):
            raise HTTPException(status_code=400, detail="provider must be auto, jev or rules")
        policy = db.scalar(select(DecisionPolicy).where(DecisionPolicy.tenant_id == tenant_id, DecisionPolicy.decision_type == decision_type))
        if policy is None:
            policy = DecisionPolicy(tenant_id=tenant_id, decision_type=decision_type)
            db.add(policy)
        policy.provider, policy.threshold, policy.enabled = req.provider, req.threshold, req.enabled
        audit(db, tenant_id, user.email, "decision.policy.updated", decision_type, req.model_dump())
        db.commit()
        return {"decision_type": decision_type, "provider": policy.provider, "threshold": policy.threshold, "enabled": policy.enabled}


    @app.get("/", include_in_schema=False)
    def dashboard():
        from pathlib import Path

        from fastapi.responses import FileResponse
        ghar_leads = Path("web/ghar-leads.html")
        return FileResponse(ghar_leads if ghar_leads.exists() else "web/index.html")

    from .setup.routes import router as setup_router
    app.include_router(setup_router)
    from .setup.livekit_routes import router as livekit_setup_router
    app.include_router(livekit_setup_router)
    from .setup.wabridge_routes import router as wabridge_setup_router
    app.include_router(wabridge_setup_router)

    app.mount("/", StaticFiles(directory="web", html=True), name="web")
    return app


app = create_app()
