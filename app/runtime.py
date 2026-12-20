"""Model gateway. Provider-neutral: Gemini, OpenAI, or a deterministic local fallback.

The orchestrator only calls `get_provider().run(agent, step, payload)`, so switching
vendors is configuration, never a code change in the workflow.
"""
import json
import os
from typing import Any, Dict

from .models import Agent


class DeterministicProvider:
    """Development and test provider: stable output without any external call."""
    name = "deterministic"

    def run(self, agent: Agent, step: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        lead = payload.get("lead", {})
        if step == "research":
            text = "%s in %s, contact %s, source %s." % (
                lead.get("company", "unknown company"), lead.get("city", "unknown city"),
                lead.get("name", "unknown"), lead.get("source", "manual"))
        elif step == "qualify":
            text = "Lead score %s" % lead.get("score", 70)
        elif step == "draft":
            text = "Hi %s, I can send two options that fit %s. Shall I?" % (
                lead.get("name", "there"), lead.get("interest", "your requirement"))
        elif step == "call":
            text = "Call script for %s: %s" % (
                lead.get("name", "the lead"),
                payload.get("instruction") or "introduce Propvance IT services")
        elif step == "proposal":
            text = "Proposal outline for %s: %s" % (
                lead.get("company", lead.get("name", "the lead")),
                payload.get("instruction") or "scope, timeline and pricing")
        elif step == "content":
            text = "Content draft: %s" % (
                payload.get("instruction") or "Propvance IT services overview")
        else:
            text = "Completed %s" % step
        return {"text": text, "provider": self.name, "tokens_in": 0, "tokens_out": 0, "cost_micros": 0}


def _system_prompt(agent: Agent) -> str:
    return "You are %s, a %s in the %s department. Be brief, factual and helpful." % (
        agent.name, agent.role or "specialist", agent.department)


class GeminiProvider:
    """Google Gemini through the public Generative Language API."""
    name = "gemini"

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "")
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

    def run(self, agent: Agent, step: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        import httpx

        url = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % self.model
        body = {
            "systemInstruction": {"parts": [{"text": _system_prompt(agent)}]},
            "contents": [{"role": "user", "parts": [{"text": json.dumps(
                {"step": step, "payload": payload}, ensure_ascii=False)}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 800},
        }
        response = httpx.post(url, params={"key": self.api_key}, json=body, timeout=45)
        response.raise_for_status()
        data = response.json()
        candidates = data.get("candidates") or []
        parts = ((candidates[0] if candidates else {}).get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts).strip()
        usage = data.get("usageMetadata", {})
        return {"text": text, "provider": self.name,
                "tokens_in": usage.get("promptTokenCount", 0),
                "tokens_out": usage.get("candidatesTokenCount", 0), "cost_micros": 0}


class OpenAIProvider:
    name = "openai"

    def __init__(self, model: str = "gpt-4o-mini") -> None:
        self.model = model

    def run(self, agent: Agent, step: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        import httpx

        response = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": "Bearer " + os.getenv("OPENAI_API_KEY", "")},
            json={"model": self.model, "messages": [
                {"role": "system", "content": _system_prompt(agent)},
                {"role": "user", "content": json.dumps({"step": step, "payload": payload}, ensure_ascii=False)}],
                "temperature": 0.2},
            timeout=45,
        )
        response.raise_for_status()
        data = response.json()
        usage = data.get("usage", {})
        return {"text": data["choices"][0]["message"]["content"], "provider": self.name,
                "tokens_in": usage.get("prompt_tokens", 0),
                "tokens_out": usage.get("completion_tokens", 0), "cost_micros": 0}


def get_provider() -> Any:
    if os.getenv("GEMINI_API_KEY"):
        return GeminiProvider()
    if os.getenv("OPENAI_API_KEY"):
        return OpenAIProvider()
    return DeterministicProvider()
