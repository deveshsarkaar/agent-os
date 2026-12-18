"""The engine the rest of the platform talks to.

Incoming event -> deterministic validation -> Jev classification -> confidence gate ->
rules -> generative model only when needed -> permission check -> human approval -> audit.
This module owns the decision part of that chain and never authorises high-impact acts.
"""
import time
from typing import Any, Dict, List, Optional

from .jev import JevError, JevProvider
from .policies import DEFAULT_POLICIES, NEVER_AUTONOMOUS
from .rules import RuleProvider
from .store import load_tenant_policies, record_metric
from .types import DecisionRequest, DecisionResult, Question, QuestionType


class DecisionValidationError(ValueError):
    pass


def validate_request(request: DecisionRequest) -> None:
    if not request.decision_type:
        raise DecisionValidationError("decision_type is required")
    if request.input is None or (isinstance(request.input, str) and not request.input.strip()):
        raise DecisionValidationError("input is required")
    if not request.questions:
        raise DecisionValidationError("at least one question is required")
    ids = [q.id for q in request.questions]
    if len(ids) != len(set(ids)):
        raise DecisionValidationError("question ids must be unique")
    for q in request.questions:
        if q.type == QuestionType.CHOICE:
            if not isinstance(q.criteria, dict) or len(q.criteria) < 2:
                raise DecisionValidationError("choice %s needs at least two criteria" % q.id)
        if q.type == QuestionType.SCORE:
            if not isinstance(q.criteria, list) or len(q.criteria) < 2:
                raise DecisionValidationError("score %s needs at least two levels" % q.id)
        if not q.instructions:
            raise DecisionValidationError("question %s needs instructions" % q.id)


def validate_answers(request: DecisionRequest, answers: Dict[str, Any]) -> None:
    for q in request.questions:
        answer = answers.get(q.id)
        if not isinstance(answer, dict):
            raise DecisionValidationError("missing answer for %s" % q.id)
        if q.type == QuestionType.NOUL:
            value = answer.get("noul")
            if not isinstance(value, (int, float)) or not 0.0 <= float(value) <= 1.0:
                raise DecisionValidationError("bad noul for %s" % q.id)
        elif q.type == QuestionType.CHOICE:
            if answer.get("choice") not in (q.criteria or {}):
                raise DecisionValidationError("choice %s outside criteria" % q.id)
            probs = answer.get("probabilities") or {}
            if probs and abs(sum(float(v) for v in probs.values()) - 1.0) > 0.05:
                raise DecisionValidationError("probabilities for %s do not sum to 1" % q.id)
        elif q.type == QuestionType.SCORE:
            if not isinstance(answer.get("score"), (int, float)):
                raise DecisionValidationError("bad score for %s" % q.id)


def _confidence(answers: Dict[str, Any]) -> float:
    values = [float(a.get("confidence", 0.0)) for a in answers.values()]
    return min(values) if values else 0.0


class DecisionEngine:
    def __init__(self, db=None, tenant_id: Optional[int] = None,
                 jev: Optional[JevProvider] = None, fallback=None) -> None:
        self.db = db
        self.tenant_id = tenant_id
        self.jev = jev or JevProvider()
        self.fallback = fallback or RuleProvider()

    def policies(self) -> Dict[str, Dict[str, Any]]:
        merged = {k: dict(v) for k, v in DEFAULT_POLICIES.items()}
        if self.db is not None and self.tenant_id is not None:
            for override in load_tenant_policies(self.db, self.tenant_id):
                base = merged.get(override.decision_type, {})
                merged[override.decision_type] = {**base, "threshold": override.threshold,
                                                  "provider": override.provider,
                                                  "enabled": override.enabled}
        return merged

    def _provider_for(self, decision_type: str):
        policy = self.policies().get(decision_type, {})
        provider = policy.get("provider", "auto")
        if provider == "rules" or policy.get("enabled") is False:
            return self.fallback, False
        if provider in ("auto", "jev") and getattr(self.jev, "configured", True):
            return self.jev, False
        return self.fallback, provider == "jev"

    def decide(self, request: DecisionRequest) -> DecisionResult:
        validate_request(request)
        policy = self.policies().get(request.decision_type, {"threshold": 0.7, "high_impact": False})
        provider, wanted_but_unavailable = self._provider_for(request.decision_type)
        started = time.monotonic()
        fallback_used = False
        error = None
        try:
            output = provider.decide(request)  # type: ignore[attr-defined]
        except (JevError, Exception) as exc:  # noqa: BLE001 - fallback must be total
            error = str(exc)
            fallback_used = True
            provider = self.fallback
            output = provider.decide(request)  # type: ignore[attr-defined]
        answers = output.get("answers", {})
        validate_answers(request, answers)
        confidence = min(float(output.get("confidence") or 1.0), _confidence(answers) or 1.0)
        threshold = float(policy.get("threshold", 0.7))
        high_impact = bool(request.high_impact or policy.get("high_impact")
                           or request.decision_type in NEVER_AUTONOMOUS)
        human_review = high_impact or confidence < threshold
        result = DecisionResult(
            decision_type=request.decision_type, answers=answers, provider=provider.name,
            confidence=confidence, human_review=human_review, fallback_used=fallback_used,
            latency_ms=int((time.monotonic() - started) * 1000), error=error,
            raw=output.get("raw"), meta={"threshold": threshold, "high_impact": high_impact,
                                         "provider_unavailable": wanted_but_unavailable})
        if self.db is not None and self.tenant_id is not None:
            record_metric(self.db, self.tenant_id, result, request)
        return result


def decide(db, tenant_id: int, decision_type: str, input: Any,
           questions: Optional[List[Question]] = None, state: Optional[Dict[str, Any]] = None,
           high_impact: bool = False, workflow: Optional[str] = None) -> DecisionResult:
    from .policies import QUESTION_SETS
    engine = DecisionEngine(db=db, tenant_id=tenant_id)
    return engine.decide(DecisionRequest(decision_type=decision_type, input=input,
                                         questions=questions or QUESTION_SETS.get(decision_type, []),
                                         state=state, high_impact=high_impact,
                                         tenant_id=tenant_id, workflow=workflow))
