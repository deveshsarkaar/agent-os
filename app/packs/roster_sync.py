"""In-place rename of the seeded real_estate roster (M-PROD-14).

The pack roster moved to common Indian names slot by slot. Tenants
seeded from the old roster (demo/QA and already-activated customers)
must keep their agent rows -- ids are referenced by runs/tasks -- so
this sync renames the seeded row in each slot instead of letting the
seeding paths add a second, new-named row beside the old one.

A row counts as the seeded slot row only on an exact
(department, old name, role) match, so user-created agents with a
different role/department are never renamed. Several old names are
another slot's new name (Amit, Neha, Sana, Priya, Tina, Pooja, Meera,
Divya, Arjun, Riya, Karan); matching on role plus a two-phase rename
(temp name, then final) inside one transaction keeps every row on
its own slot. Idempotent: after the rename no old-slot row matches,
and a slot whose new row already exists is left alone rather than
creating a duplicate. Nothing is ever deleted.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Agent
from ..voice.profiles import resolve_voice_profile

# (department, old name, role, new name, gender) per roster slot, in
# pack order. Roles/genders are the slot's, unchanged by the rename.
REAL_ESTATE_RENAMES: List[Tuple[str, str, str, str, str]] = [
    ("leads", "Nia", "Lead responder", "Neha", "female"),
    ("leads", "Kabir", "Qualifier", "Amit", "male"),
    ("leads", "Amit", "Senior Lead Responder", "Mohit", "male"),
    ("leads", "Neha", "Lead Qualifier", "Priya", "female"),
    ("leads", "Tina", "Portal Lead Responder", "Sana", "female"),
    ("calling", "Sana", "Calling agent", "Pooja", "female"),
    ("calling", "Ravi", "Calling agent", "Ram", "male"),
    ("calling", "Priya", "Calling Agent", "Riya", "female"),
    ("calling", "Kunal", "Calling Agent", "Ravi", "male"),
    ("calling", "Vikram", "Senior Calling Agent", "Raj", "male"),
    ("followup", "Isha", "Follow-up agent", "Isha", "female"),
    ("followup", "Rohan", "Follow-up Agent", "Rohan", "male"),
    ("followup", "Sneha", "Site Visit Coordinator", "Kavya", "female"),
    ("followup", "Manish", "Follow-up Agent", "Rahul", "male"),
    ("followup", "Kavya", "Reminder Agent", "Meera", "female"),
    ("crm", "Dev", "CRM steward", "Arjun", "male"),
    ("crm", "Anjali", "CRM Data Steward", "Anjali", "female"),
    ("crm", "Nikhil", "CRM Integration Agent", "Nitin", "male"),
    ("crm", "Pooja", "Lead Data Specialist", "Nisha", "female"),
    ("crm", "Sameer", "CRM Reporting Agent", "Suresh", "male"),
    ("outreach", "Meera", "Outreach agent", "Divya", "female"),
    ("outreach", "Aarav", "Outreach Specialist", "Karan", "male"),
    ("outreach", "Zoya", "Outreach Agent", "Tina", "female"),
    ("outreach", "Harsh", "Campaign Outreach Agent", "Manoj", "male"),
    ("outreach", "Divya", "NRI Outreach Agent", "Rekha", "female"),
    ("content", "Arjun", "Writer", "Deepak", "male"),
    ("content", "Riya", "Content Creator", "Shilpa", "female"),
    ("content", "Yash", "Video Script Writer", "Sunil", "male"),
    ("content", "Ananya", "Social Media Content Agent", "Ritu", "female"),
    ("content", "Karan", "Content Designer", "Ajay", "male"),
]


def sync_real_estate_roster(db: Session, tenant_id: int,
                            pack: Dict[str, Any]) -> int:
    """Rename old-roster rows of one tenant in place; returns count.

    No-op for other packs. Caller owns the transaction/commit.
    """
    if pack.get("key") != "real_estate":
        return 0
    agents = list(db.scalars(select(Agent).where(
        Agent.tenant_id == tenant_id).order_by(Agent.id)))
    by_slot: Dict[Tuple[str, str, str], Agent] = {}
    for agent in agents:
        by_slot.setdefault((agent.department, agent.name, agent.role), agent)
    pending: List[Tuple[Agent, str, str]] = []
    for department, old, role, new, gender in REAL_ESTATE_RENAMES:
        row = by_slot.get((department, old, role))
        if row is None:
            continue
        if old != new and (department, new, role) in by_slot:
            continue  # new row already there; never duplicate the slot
        pending.append((row, new, gender))
    # Two-phase: temp names first so a new name that is another slot's
    # old name can never be mistaken for that slot's row mid-rename.
    for row, _new, _gender in pending:
        row.name = "__rename_%d__" % row.id
    db.flush()
    for row, new, gender in pending:
        row.name = new
        row.gender, row.voice = resolve_voice_profile(new, gender, "")
    db.flush()
    return len(pending)
