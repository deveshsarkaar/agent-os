"""Persistence for decision policies and metrics (per tenant)."""
from datetime import datetime, timezone
from typing import Any, List

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class DecisionPolicy(Base):
    __tablename__ = "decision_policies"
    __table_args__ = (UniqueConstraint("tenant_id", "decision_type", name="uq_decision_policy"),)
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    decision_type = Column(String(64), nullable=False)
    provider = Column(String(16), nullable=False, default="auto")  # auto | jev | rules
    threshold = Column(Float, nullable=False, default=0.7)
    enabled = Column(Boolean, nullable=False, default=True)
    updated_at = Column(DateTime(timezone=True), default=_now, onupdate=_now)


class DecisionMetric(Base):
    __tablename__ = "decision_metrics"
    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    decision_type = Column(String(64), nullable=False, index=True)
    workflow = Column(String(64), nullable=True)
    provider = Column(String(16), nullable=False)
    confidence = Column(Float, nullable=False, default=0.0)
    latency_ms = Column(Integer, nullable=False, default=0)
    human_review = Column(Boolean, nullable=False, default=False)
    fallback_used = Column(Boolean, nullable=False, default=False)
    success = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=_now, index=True)


def load_tenant_policies(db: Session, tenant_id: int) -> List[DecisionPolicy]:
    return list(db.scalars(select(DecisionPolicy).where(DecisionPolicy.tenant_id == tenant_id)).all())


def record_metric(db: Session, tenant_id: int, result: Any, request: Any) -> None:
    db.add(DecisionMetric(
        tenant_id=tenant_id, decision_type=result.decision_type,
        workflow=getattr(request, "workflow", None), provider=result.provider,
        confidence=float(result.confidence or 0.0), latency_ms=int(result.latency_ms or 0),
        human_review=bool(result.human_review), fallback_used=bool(result.fallback_used),
        success=result.error is None))
    db.commit()
