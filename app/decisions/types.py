"""Shared vocabulary for the decision layer.

The rest of the platform never imports a provider SDK. It asks the engine a question
in these types and receives a validated result, whatever provider answered it.
"""
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Protocol


class QuestionType(str, Enum):
    NOUL = "noul"      # yes/no, answered as a probability
    CHOICE = "choice"  # one option out of a fixed set
    SCORE = "score"    # position on ordered levels


@dataclass(frozen=True)
class Question:
    id: str
    type: QuestionType
    instructions: str
    criteria: Any = None  # noul: {"true":..,"false":..}; choice: {option: desc}; score: [levels]


@dataclass
class DecisionRequest:
    decision_type: str                 # e.g. lead.intent, task.route, risk.classify
    input: Any                         # the item being judged
    questions: List[Question]
    state: Optional[Dict[str, Any]] = None   # shared context (policy, ICP, rules)
    high_impact: bool = False          # payments, deletion, disclosure, permissions
    tenant_id: Optional[int] = None
    workflow: Optional[str] = None
    request_id: Optional[str] = None


@dataclass
class DecisionResult:
    decision_type: str
    answers: Dict[str, Dict[str, Any]]
    provider: str
    confidence: float
    human_review: bool
    fallback_used: bool = False
    latency_ms: int = 0
    error: Optional[str] = None
    raw: Optional[Dict[str, Any]] = None
    meta: Dict[str, Any] = field(default_factory=dict)

    @property
    def answer(self) -> Dict[str, Any]:
        return self.answers


class DecisionProvider(Protocol):
    name: str

    def decide(self, request: DecisionRequest) -> Dict[str, Any]:
        """Return {'answers': {...}, 'confidence': float, 'raw': {...}} or raise."""
