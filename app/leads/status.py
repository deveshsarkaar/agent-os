"""Lead status pipeline: allowed transitions aur audited set_status helper.

Status flow ek hi direction me chalta hai; won/lost terminal hain.
set_status khud commit nahi karta — caller transaction ka malik hai.
"""
from __future__ import annotations

import json
from typing import Optional

from sqlalchemy.orm import Session

from ..models import AuditEvent, EventOutbox, utcnow
from . import Lead

STATUSES = (
    "new",
    "contacted",
    "qualified",
    "visit_booked",
    "negotiation",
    "won",
    "lost",
)

ALLOWED = {
    "new": frozenset({"contacted", "lost"}),
    "contacted": frozenset({"qualified", "lost"}),
    "qualified": frozenset({"visit_booked", "negotiation", "lost"}),
    "visit_booked": frozenset({"negotiation", "won", "lost"}),
    "negotiation": frozenset({"won", "lost"}),
    "won": frozenset(),
    "lost": frozenset(),
}


def is_valid(status: str) -> bool:
    return status in ALLOWED


def can_move(current: str, target: str) -> bool:
    return is_valid(current) and target in ALLOWED[current]


def set_status(db: Session, lead: Lead, target: str,
               note: Optional[str] = None) -> bool:
    """Lead ka status badlo; same target par False, invalid move par ValueError.

    Tenant scoped: session kisi tenant se bound hai to lead usi tenant ka
    hona chahiye, warna kuch nahi badalta. AuditEvent (action=lead_status,
    meta me kind/payload) aur EventOutbox (kind=lead_status) dono likhe
    jate hain taaki audit trail aur event stream dono me record rahe.
    Commit caller karega.
    """
    if not is_valid(target):
        raise ValueError("unknown lead status: %r" % (target,))
    current = lead.status or "new"
    if current == target:
        return False
    bound = db.info.get("tenant_id")
    if bound is not None and int(bound) != int(lead.tenant_id):
        raise ValueError("lead belongs to another tenant")
    if not can_move(current, target):
        raise ValueError(
            "lead status %s se %s nahi ja sakta" % (current, target))
    payload = {"from": current, "to": target, "note": note}
    lead.status = target
    lead.status_changed_at = utcnow()
    db.add(AuditEvent(
        tenant_id=lead.tenant_id,
        action="lead_status",
        target="lead:%s" % lead.id,
        meta=json.dumps({"kind": "lead_status", "payload": payload}),
    ))
    db.add(EventOutbox(
        tenant_id=lead.tenant_id,
        kind="lead_status",
        payload=json.dumps(payload),
    ))
    db.flush()
    return True
