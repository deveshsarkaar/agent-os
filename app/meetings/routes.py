"""Meeting room routes.

The room is a real backend object: agents change status, every turn is stored, and the
dashboard reads the same rows. Nothing here invents a conversation.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, Header, HTTPException
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import bind_tenant, get_db
from ..leads import Lead
from ..models import (Agent, AgentPermission, Approval, EventOutbox, Meeting,
                      MeetingTurn, Tenant, Tool, ToolAction, User, WorkflowRun,
                      utcnow)
from ..connectors.google import GoogleError
from ..connectors.google_routes import router as google_router
from ..security import current_user, resolve_tenant
from .confirm import confirm_meeting

router = APIRouter(prefix="/api/meetings", tags=["meetings"])
# Google Calendar/Gmail OAuth routes (M-PROD-05). This router is the one
# app.main already mounts and the ticket fence forbids editing app.main,
# so the google routes (absolute /api/connectors/google paths) are mounted
# here the same way app.visits.routes mounts follow-up routes; the clean
# follow-up is one include_router line in main.py, after which this block
# can be deleted.
router.routes.extend(google_router.routes)


class StartMeeting(BaseModel):
    topic: str = "Daily review"


class AskAgent(BaseModel):
    agent_id: int
    question: str


class ConfirmMeeting(BaseModel):
    starts_at: datetime
    ends_at: datetime
    attendee_email: EmailStr
    attendee_name: str = ""
    title: str = ""
    description: str = ""


def _tenant(authorization: str = Header(default=""),
            x_tenant_id: str = Header(default=""),
            db: Session = Depends(get_db)) -> int:
    """Tenant for this request: authenticated membership when a bearer token
    is sent; the explicit demo tenant only in demo mode (the web room sends
    no token there). Outside demo mode a token is required."""
    if authorization.startswith("Bearer "):
        user: User = current_user(authorization, db)
        return resolve_tenant(user, db, x_tenant_id)
    if authorization:
        raise HTTPException(status_code=401, detail="invalid authorization")
    if not settings.demo_mode:
        raise HTTPException(status_code=401, detail="missing bearer token")
    row = db.scalar(select(Tenant).where(Tenant.slug == settings.demo_tenant_slug))
    if row is None:
        raise HTTPException(status_code=404, detail="demo tenant not found")
    return bind_tenant(db, row.id)


def _publish(db: Session, tenant_id: int, kind: str, payload: Dict[str, Any]) -> None:
    db.add(EventOutbox(tenant_id=tenant_id, kind=kind,
                       payload=json.dumps(payload, ensure_ascii=False)))


@router.post("")
def start(req: StartMeeting, tenant_id: int = Depends(_tenant),
          db: Session = Depends(get_db)) -> Dict[str, Any]:
    live = db.scalar(select(Meeting).where(Meeting.tenant_id == tenant_id,
                                           Meeting.status == "live"))
    if live is not None:
        raise HTTPException(status_code=409, detail="a meeting is already live")
    meeting = Meeting(tenant_id=tenant_id, topic=req.topic.strip() or "Daily review")
    db.add(meeting)
    db.flush()
    agents = db.scalars(select(Agent).where(Agent.tenant_id == tenant_id)).all()
    for agent in agents:
        agent.status = "meeting"
        agent.current_task = "In meeting: %s" % meeting.topic
    _publish(db, tenant_id, "meeting.started",
             {"meeting_id": meeting.id, "topic": meeting.topic, "agents": len(agents)})
    db.commit()
    return {"id": meeting.id, "topic": meeting.topic, "status": meeting.status,
            "agents": [{"id": a.id, "name": a.name, "department": a.department} for a in agents]}



def _meeting_payload(db: Session, meeting: Meeting) -> Dict[str, Any]:
    agents = db.scalars(select(Agent).where(Agent.tenant_id == meeting.tenant_id)
                        .order_by(Agent.id)).all()
    return {"id": meeting.id, "topic": meeting.topic, "status": meeting.status,
            "agents": [{"id": a.id, "name": a.name, "department": a.department,
                        "role": a.role} for a in agents]}


@router.get("/live")
def live(tenant_id: int = Depends(_tenant),
         db: Session = Depends(get_db)) -> Dict[str, Any]:
    meeting = db.scalar(select(Meeting).where(Meeting.tenant_id == tenant_id,
                                              Meeting.status == "live")
                        .order_by(Meeting.id.desc()))
    if meeting is None:
        raise HTTPException(status_code=404, detail="no live meeting")
    return _meeting_payload(db, meeting)

class BanterRequest(BaseModel):
    seed: str = ""


def _banter_payload(db: Session, tenant_id: int, seed: str) -> Dict[str, Any]:
    from .banter import generate_banter
    return generate_banter(db, tenant_id, seed)


@router.get("/banter")
def get_banter(seed: str = "", tenant_id: int = Depends(_tenant),
               db: Session = Depends(get_db)) -> Dict[str, Any]:
    return _banter_payload(db, tenant_id, seed)


@router.post("/banter")
def post_banter(req: BanterRequest, tenant_id: int = Depends(_tenant),
                db: Session = Depends(get_db)) -> Dict[str, Any]:
    return _banter_payload(db, tenant_id, req.seed)


@router.post("/director")
def director_turn(state: Dict[str, Any] = Body(...),
                  tenant_id: int = Depends(_tenant),
                  db: Session = Depends(get_db)) -> Dict[str, Any]:
    """One meeting event in, one validated audible turn out.

    Implements the Propvance meeting prompt contract: the director chooses at
    most one eligible, unmuted speaker; a stop, hold, partial transcript or
    listening-only flag returns silence; speech stays inside authorised facts.
    The response is exactly {speaker, intent, tone, text}. Voice playback
    remains the caller's Gemini Live layer and receives only the text.
    """
    from .director import public_turn, run_turn
    agents = db.scalars(select(Agent).where(Agent.tenant_id == tenant_id)
                        .order_by(Agent.id)).all()
    payload = dict(state or {})
    payload.setdefault("tenant_id", tenant_id)
    return public_turn(run_turn(payload, agents))


@router.get("/{meeting_id}")
def detail(meeting_id: int, tenant_id: int = Depends(_tenant),
           db: Session = Depends(get_db)) -> Dict[str, Any]:
    meeting = db.get(Meeting, meeting_id)
    if meeting is None or meeting.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="meeting not found")
    turns = db.scalars(select(MeetingTurn).where(MeetingTurn.meeting_id == meeting.id)
                       .order_by(MeetingTurn.id)).all()
    return {"id": meeting.id, "topic": meeting.topic, "status": meeting.status,
            "started_at": meeting.started_at.isoformat(),
            "turns": [{"speaker": t.speaker, "agent_id": t.agent_id, "text": t.text,
                       "at": t.created_at.isoformat()} for t in turns]}



@router.post("/{meeting_id}/confirm")
def confirm(meeting_id: int, req: ConfirmMeeting,
            tenant_id: int = Depends(_tenant),
            db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Confirm a meeting: one Google Calendar event + one Gmail email.

    Idempotent per meeting; ``dry_run`` (nothing sent) when the tenant has
    not connected Google. See app.meetings.confirm.
    """
    meeting = db.get(Meeting, meeting_id)
    if meeting is None or meeting.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="meeting not found")
    if req.ends_at <= req.starts_at:
        raise HTTPException(status_code=422,
                            detail="ends_at must be after starts_at")
    try:
        return confirm_meeting(
            db, meeting, title=req.title.strip() or meeting.topic,
            starts_at=req.starts_at, ends_at=req.ends_at,
            attendee_email=str(req.attendee_email),
            attendee_name=req.attendee_name.strip(),
            description=req.description.strip())
    except GoogleError as exc:
        status = 429 if exc.code == "quota_exceeded" else 502
        raise HTTPException(
            status_code=status,
            detail={"code": exc.code, "message": str(exc)}) from exc


def _today_count(db: Session, model: Any, tenant_id: int, start: datetime) -> int:
    return int(db.scalar(select(func.count()).select_from(model).where(
        model.tenant_id == tenant_id, model.created_at >= start)) or 0)


def _agent_tools(db: Session, tenant_id: int, agent_id: int) -> list:
    rows = db.execute(
        select(Tool.name, ToolAction.action)
        .join(ToolAction, ToolAction.tool_id == Tool.id)
        .join(AgentPermission, AgentPermission.action_id == ToolAction.id)
        .where(AgentPermission.tenant_id == tenant_id,
               AgentPermission.agent_id == agent_id)).all()
    return sorted({"%s (%s)" % (name, action) for name, action in rows})


_ROLE_WORDS = ("kaam", "role", "skill", "kya karte", "kya karta", "kya karti",
               "job", "responsibility", "zimmedari", "department", "kaun ho",
               "parichay", "intro", "expertise", "specialist")
_NUMBER_WORDS = ("lead", "run", "approval", "number", "count", "kitne", "kitna",
                 "aaj", "haal", "status", "report", "pending", "data", "batao")


def _honest_answer(db: Session, tenant_id: int, agent: Agent, question: str) -> str:
    """Short Hinglish answer to the question actually asked, from real rows.

    Role/kaam sawaal -> role + skills (+ tools). Numbers sawaal -> aaj ke
    counts. Dono -> dono. Kuch invent nahi hota; data na ho to saaf bolta hai.
    """
    q = (question or "").lower()
    wants_role = any(word in q for word in _ROLE_WORDS)
    wants_numbers = any(word in q for word in _NUMBER_WORDS)
    if not wants_role and not wants_numbers:
        wants_numbers = True
    role = agent.role or "specialist"
    parts = ["Main %s hoon, %s department me %s." % (agent.name, agent.department, role)]
    if wants_role:
        skills = [x.strip() for x in (agent.skills or "").split(",") if x.strip()]
        if skills:
            parts.append("Mera kaam aur skills: %s." % ", ".join(skills))
        else:
            parts.append("Meri skills record me nahi hain, ye saaf bol raha hoon.")
        tools = _agent_tools(db, tenant_id, agent.id)
        if tools:
            parts.append("Mere paas ye tools hain: %s." % ", ".join(tools[:5]))
        else:
            parts.append("Mere naam koi tool permission nahi hai.")
    if wants_numbers:
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0,
                                                   microsecond=0)
        leads = _today_count(db, Lead, tenant_id, today)
        runs = _today_count(db, WorkflowRun, tenant_id, today)
        approvals = _today_count(db, Approval, tenant_id, today)
        pending = int(db.scalar(select(func.count()).select_from(Approval).where(
            Approval.tenant_id == tenant_id, Approval.status == "pending")) or 0)
        if not leads and not runs and not approvals and not pending:
            parts.append("Numbers ki baat karein to sach ye hai ki aaj ka koi "
                         "data nahi hai — aaj 0 leads, 0 runs aur 0 approvals "
                         "aaye hain, isliye main kuch invent nahi karunga.")
        else:
            parts.append("Aaj ke asli numbers: %d leads, %d runs, %d approvals "
                         "(%d abhi pending)." % (leads, runs, approvals, pending))
    return " ".join(parts)


@router.post("/{meeting_id}/ask")
def ask(meeting_id: int, req: AskAgent, tenant_id: int = Depends(_tenant),
        db: Session = Depends(get_db)) -> Dict[str, Any]:
    meeting = db.get(Meeting, meeting_id)
    if meeting is None or meeting.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="meeting not found")
    if meeting.status != "live":
        raise HTTPException(status_code=409, detail="meeting already ended")
    agent = db.get(Agent, req.agent_id)
    if agent is None or agent.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="agent not found")
    db.add(MeetingTurn(meeting_id=meeting.id, tenant_id=tenant_id,
                       speaker="owner", text=req.question.strip()))
    answer = _honest_answer(db, tenant_id, agent, req.question)
    db.add(MeetingTurn(meeting_id=meeting.id, tenant_id=tenant_id, agent_id=agent.id,
                       speaker=agent.name, text=answer))
    agent.current_task = "Answering in meeting"
    _publish(db, tenant_id, "meeting.turn",
             {"meeting_id": meeting.id, "agent": agent.name, "question": req.question})
    db.commit()
    return {"agent": agent.name, "answer": answer}


@router.post("/{meeting_id}/end")
def end(meeting_id: int, tenant_id: int = Depends(_tenant),
        db: Session = Depends(get_db)) -> Dict[str, Any]:
    meeting = db.get(Meeting, meeting_id)
    if meeting is None or meeting.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="meeting not found")
    if meeting.status == "live":
        # Clear every live meeting of this tenant so a new one can start
        # even if a stale live row was left behind.
        stale = db.scalars(select(Meeting).where(
            Meeting.tenant_id == tenant_id, Meeting.status == "live")).all()
        for row in stale:
            row.status = "ended"
            row.ended_at = utcnow()
        agents = db.scalars(select(Agent).where(Agent.tenant_id == tenant_id)).all()
        for agent in agents:
            if agent.status == "meeting":
                agent.status = "idle"
                agent.current_task = "Waiting for work"
        turns = db.scalars(select(MeetingTurn).where(MeetingTurn.meeting_id == meeting.id)).all()
        _publish(db, tenant_id, "meeting.ended",
                 {"meeting_id": meeting.id, "turns": len(turns)})
        db.commit()
    return {"id": meeting.id, "status": meeting.status}
