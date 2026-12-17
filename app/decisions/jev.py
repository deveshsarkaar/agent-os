"""TypeSafe Jev adapter (System One).

Verified against https://docs.typesafe.ai : POST https://api.typesafe.ai/v1/systemone
with body {model, state, questions:{id:{type,instructions,criteria}}}. Noul answers
return a probability, Choice returns choice + probabilities + confidence, Score returns
a position + probabilities + confidence.
"""
import json
import os
import time
from typing import Any, Dict, List

import httpx

from .types import DecisionRequest, Question, QuestionType

DEFAULT_URL = "https://api.typesafe.ai/v1/systemone"
DEFAULT_MODEL = "jev-latest"


class JevError(RuntimeError):
    pass


class JevProvider:
    name = "jev"

    def __init__(self, api_key: str | None = None, url: str | None = None,
                 model: str | None = None, timeout: float = 12.0) -> None:
        self.api_key = api_key or os.getenv("JEV_API_KEY", "")
        self.url = url or os.getenv("JEV_API_URL", DEFAULT_URL)
        self.model = model or os.getenv("JEV_MODEL", DEFAULT_MODEL)
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def _question_payload(self, question: Question) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"type": question.type.value, "instructions": question.instructions}
        if question.criteria is not None:
            payload["criteria"] = question.criteria
        return payload

    def build_body(self, request: DecisionRequest) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "model": self.model,
            "state": request.input if not isinstance(request.input, (dict, list)) else request.input,
            "questions": {q.id: self._question_payload(q) for q in request.questions},
        }
        if request.state:
            # shared context travels as part of the state, never as free instructions
            body["state"] = {"state": body["state"], "context": request.state}
        return body

    def decide(self, request: DecisionRequest) -> Dict[str, Any]:
        if not self.configured:
            raise JevError("JEV_API_KEY is not configured")
        body = self.build_body(request)
        headers = {"Authorization": "Bearer " + self.api_key, "Content-Type": "application/json",
                   "Accept": "application/json"}
        last_error = None
        for attempt in range(3):
            try:
                response = httpx.post(self.url, headers=headers, json=body, timeout=self.timeout)
            except httpx.HTTPError as exc:
                last_error = "transport: %s" % exc
                time.sleep(0.4 * (2 ** attempt))
                continue
            if response.status_code == 429 or response.status_code >= 500:
                last_error = "http %s" % response.status_code
                retry_after = response.headers.get("retry-after")
                time.sleep(min(float(retry_after) if retry_after else 0.5 * (2 ** attempt), 5.0))
                continue
            if response.status_code >= 400:
                raise JevError("http %s: %s" % (response.status_code, response.text[:300]))
            return self._parse(response.json(), request)
        raise JevError(last_error or "jev request failed")

    def _parse(self, data: Dict[str, Any], request: DecisionRequest) -> Dict[str, Any]:
        answers_raw = data.get("answers")
        if not isinstance(answers_raw, dict):
            raise JevError("response has no answers object")
        answers: Dict[str, Dict[str, Any]] = {}
        for question in request.questions:
            raw = answers_raw.get(question.id)
            if raw is None:
                raise JevError("missing answer for %s" % question.id)
            answers[question.id] = self._parse_answer(question, raw)
        confidences = [a["confidence"] for a in answers.values() if a.get("confidence") is not None]
        return {"answers": answers, "confidence": min(confidences) if confidences else 0.0,
                "raw": data, "usage": data.get("usage", {})}

    def _parse_answer(self, question: Question, raw: Any) -> Dict[str, Any]:
        if not isinstance(raw, dict):
            raise JevError("answer for %s is not an object" % question.id)
        if question.type == QuestionType.NOUL:
            value = raw.get("noul")
            if not isinstance(value, (int, float)) or not 0.0 <= float(value) <= 1.0:
                raise JevError("invalid noul for %s" % question.id)
            return {"noul": float(value), "confidence": max(float(value), 1 - float(value))}
        if question.type == QuestionType.CHOICE:
            choice = raw.get("choice")
            probabilities = raw.get("probabilities") or {}
            if not choice:
                raise JevError("invalid choice for %s" % question.id)
            conf = raw.get("confidence")
            conf = float(conf) if conf is not None else float(probabilities.get(choice, 0.0))
            return {"choice": choice, "probabilities": probabilities, "confidence": conf}
        score = raw.get("score")
        if not isinstance(score, (int, float)):
            raise JevError("invalid score for %s" % question.id)
        conf = raw.get("confidence")
        conf = float(conf) if conf is not None else 0.0
        return {"score": float(score), "probabilities": raw.get("probabilities") or {}, "confidence": conf}
