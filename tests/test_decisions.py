import pytest

from app.db import SessionLocal
from app.decisions.engine import DecisionEngine, DecisionValidationError
from app.decisions.rules import RuleProvider
from app.decisions.store import DecisionPolicy
from app.decisions.types import DecisionProvider, DecisionRequest, Question, QuestionType
from app.models import Tenant
from sqlalchemy import select


class FakeProvider:
    name = "fake"

    def __init__(self, answer, confidence=0.9):
        self.answer = answer
        self.confidence = confidence
        self.calls = 0

    def decide(self, request):
        self.calls += 1
        return {"answers": self.answer, "confidence": self.confidence, "raw": {}}


class UnavailableProvider:
    name = "jev"

    @property
    def configured(self):
        return True

    def decide(self, request):
        raise RuntimeError("provider down")


def request_for(decision_type="lead.intent", high_impact=False, text="Price kya hai, site visit kal?"):
    return DecisionRequest(decision_type=decision_type, input=text,
                           questions=[Question("is_lead", QuestionType.NOUL, "Real buying intent?",
                                               {"true": "wants to buy", "false": "not a buyer"})],
                           high_impact=high_impact)


def test_rules_provider_detects_intent():
    output = RuleProvider().decide(request_for())
    assert output["answers"]["is_lead"]["noul"] > 0.5


def test_high_impact_always_goes_to_human():
    engine = DecisionEngine(jev=FakeProvider({"is_lead": {"noul": 0.99, "confidence": 0.99}}))
    result = engine.decide(request_for(high_impact=True))
    assert result.human_review is True
    assert result.answers["is_lead"]["noul"] == 0.99


def test_low_confidence_goes_to_human():
    engine = DecisionEngine(jev=FakeProvider({"is_lead": {"noul": 0.55, "confidence": 0.55}}))
    result = engine.decide(request_for())
    assert result.human_review is True


def test_provider_failure_falls_back_to_rules():
    engine = DecisionEngine(jev=UnavailableProvider())
    result = engine.decide(request_for())
    assert result.fallback_used is True
    assert result.provider == "rules"
    assert result.error


def test_schema_validation_rejects_bad_answer():
    engine = DecisionEngine(jev=FakeProvider({"is_lead": {"noul": 1.7, "confidence": 0.9}}))
    with pytest.raises((DecisionValidationError, Exception)):
        engine.decide(request_for())


def test_tenant_can_disable_jev(client):
    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).limit(1))
        db.add(DecisionPolicy(tenant_id=tenant.id, decision_type="lead.intent",
                              provider="rules", threshold=0.9, enabled=True))
        db.commit()
        engine = DecisionEngine(db=db, tenant_id=tenant.id,
                                jev=FakeProvider({"is_lead": {"noul": 0.95, "confidence": 0.95}}))
        result = engine.decide(request_for())
        assert result.provider == "rules"


def test_metric_is_recorded(client):
    from app.decisions.store import DecisionMetric
    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).limit(1))
        engine = DecisionEngine(db=db, tenant_id=tenant.id,
                                jev=FakeProvider({"is_lead": {"noul": 0.95, "confidence": 0.95}}))
        engine.decide(request_for())
        rows = db.scalars(select(DecisionMetric).where(DecisionMetric.tenant_id == tenant.id)).all()
        assert rows
