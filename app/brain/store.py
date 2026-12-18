
"""Business Brain storage: tenant-scoped documents, token-overlap ranking."""
import re
from datetime import datetime, timezone
from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint, select
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base

def _now(): return datetime.now(timezone.utc)
def _norm(s): return " ".join(re.findall(r"[a-z0-9]+",(s or "").lower()))

class BrainDocument(Base):
    __tablename__="brain_documents"
    __table_args__=(UniqueConstraint("tenant_id","kind","title",name="uq_brain_doc"),)
    id:Mapped[int]=mapped_column(primary_key=True)
    tenant_id:Mapped[int]=mapped_column(Integer,index=True)
    kind:Mapped[str]=mapped_column(String(80),index=True)
    title:Mapped[str]=mapped_column(String(300))
    body:Mapped[str]=mapped_column(Text,default="")
    source:Mapped[str|None]=mapped_column(String(500),nullable=True)
    search_text:Mapped[str]=mapped_column(Text,default="")
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=_now)
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=_now,onupdate=_now)

def _ensure(db): BrainDocument.__table__.create(bind=db.get_bind(),checkfirst=True)
def upsert_document(db,tenant_id,kind,title,body,source=None):
    _ensure(db)
    doc=db.scalar(select(BrainDocument).where(BrainDocument.tenant_id==tenant_id,BrainDocument.kind==kind,BrainDocument.title==title))
    if doc is None:
        doc=BrainDocument(tenant_id=tenant_id,kind=kind,title=title)
        db.add(doc)
    doc.body=body
    doc.source=source
    doc.search_text=_norm(title+" "+body)
    doc.updated_at=_now()
    db.commit()
    db.refresh(doc)
    return str(doc.id)
def search(db,tenant_id,query,limit=5):
    _ensure(db)
    tokens=set(_norm(query).split())
    if not tokens:
        return []
    docs=db.scalars(select(BrainDocument).where(BrainDocument.tenant_id==tenant_id)).all()
    out=[]
    for d in docs:
        title_tokens=set(_norm(d.title).split())
        body_tokens=set(_norm(d.body).split())
        score=3*len(tokens&title_tokens)+len(tokens&body_tokens)
        if score:
            out.append((score,d.updated_at or d.created_at,{"id":str(d.id),"kind":d.kind,"title":d.title,"snippet":(d.body or "")[:200],"score":score}))
    out.sort(key=lambda x:(x[0],x[1]),reverse=True)
    return [x[2] for x in out[:limit]]
def context_block(db,tenant_id,query,limit=5,max_chars=2000):
    hits=search(db,tenant_id,query,limit=limit)
    if not hits:
        return ""
    parts=[]
    for h in hits:
        doc=db.get(BrainDocument,int(h["id"]))
        if doc and doc.tenant_id==tenant_id:
            parts.append(f"[{doc.kind}] {doc.title}: {doc.body}")
    return "\n".join(parts)[:max_chars]
def delete_document(db,tenant_id,document_id):
    _ensure(db)
    try:
        doc=db.get(BrainDocument,int(document_id))
    except (TypeError,ValueError):
        return False
    if doc is None or doc.tenant_id!=tenant_id:
        return False
    db.delete(doc)
    db.commit()
    return True
