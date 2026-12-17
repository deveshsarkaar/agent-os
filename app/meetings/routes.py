"""Meeting room routes.

The room is a real backend object: agents change status, every turn is stored, and the
dashboard reads the same rows. Nothing here invents a conversation.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import Agent, EventOutbox, Meeting, MeetingTurn, Tenant, utcnow
from ..runtime import get_provider

router = APIRouter(prefix="/api/meetings", tags=["meetings"])


class StartMeeting(BaseModel):
    topic: str = "Daily review"


class AskAgent(BaseModel):
    agent_id: int
    question: str


def _tenant(db: Session) -> int:
    row = db.scalar(select(Tenant).where(Tenant.slug == settings.demo_tenant_slug))
    return row.id if row else 1


def _publish(db: Session, tenant_id: int, kind: str, payload: Dict[str, Any]) -> None:
    db.add(EventOutbox(tenant_id=tenant_id, kind=kind,
                       payload=json.dumps(payload, ensure_ascii=False)))


@router.post("")
def start(req: StartMeeting, db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(db)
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


@router.get("/{meeting_id}")
def detail(meeting_id: int, db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(db)
    meeting = db.get(Meeting, meeting_id)
    if meeting is None or meeting.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="meeting not found")
    turns = db.scalars(select(MeetingTurn).where(MeetingTurn.meeting_id == meeting.id)
                       .order_by(MeetingTurn.id)).all()
    return {"id": meeting.id, "topic": meeting.topic, "status": meeting.status,
            "started_at": meeting.started_at.isoformat(),
            "turns": [{"speaker": t.speaker, "agent_id": t.agent_id, "text": t.text,
                       "at": t.created_at.isoformat()} for t in turns]}


@router.post("/{meeting_id}/ask")
def ask(meeting_id: int, req: AskAgent, db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(db)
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
    try:
        result = get_provider().run(agent, "meeting", {"question": req.question,
                                                       "topic": meeting.topic})
        answer = (result or {}).get("text", "").strip() or "No answer produced."
    except Exception as exc:  # noqa: BLE001 - the room must not crash mid conversation
        answer = "I could not answer that right now: %s" % exc
    db.add(MeetingTurn(meeting_id=meeting.id, tenant_id=tenant_id, agent_id=agent.id,
                       speaker=agent.name, text=answer))
    agent.current_task = "Answering in meeting"
    _publish(db, tenant_id, "meeting.turn",
             {"meeting_id": meeting.id, "agent": agent.name, "question": req.question})
    db.commit()
    return {"agent": agent.name, "answer": answer}


@router.post("/{meeting_id}/end")
def end(meeting_id: int, db: Session = Depends(get_db)) -> Dict[str, Any]:
    tenant_id = _tenant(db)
    meeting = db.get(Meeting, meeting_id)
    if meeting is None or meeting.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="meeting not found")
    if meeting.status == "live":
        meeting.status = "ended"
        meeting.ended_at = utcnow()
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
