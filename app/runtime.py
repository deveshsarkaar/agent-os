"""Model gateway. Provider-neutral, deterministic by default, no secrets in prompts."""
import json
import os
from typing import Any, Dict

from .models import Agent


class DeterministicProvider:
    """Used in development and tests: produces stable structured output without an LLM."""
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
        else:
            text = "Completed %s" % step
        return {"text": text, "provider": self.name, "tokens_in": 0, "tokens_out": 0, "cost_micros": 0}


class OpenAIProvider:
    """Thin wrapper; only used when OPENAI_API_KEY is present and the tenant allows it."""
    name = "openai"

    def __init__(self, model: str = "gpt-4o-mini") -> None:
        self.model = model

    def run(self, agent: Agent, step: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        key = os.getenv("OPENAI_API_KEY", "")
        if not key:
            return DeterministicProvider().run(agent, step, payload)
        import httpx  # imported lazily so the app runs without the dependency

        system = "You are %s, a %s in the %s department. Be brief and factual." % (
            agent.name, agent.role or "specialist", agent.department)
        user = json.dumps({"step": step, "payload": payload}, ensure_ascii=False)
        response = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": "Bearer " + key},
            json={"model": self.model, "messages": [
                {"role": "system", "content": system}, {"role": "user", "content": user}],
                "temperature": 0.2},
            timeout=45,
        )
        response.raise_for_status()
        data = response.json()
        usage = data.get("usage", {})
        return {
            "text": data["choices"][0]["message"]["content"],
            "provider": self.name,
            "tokens_in": usage.get("prompt_tokens", 0),
            "tokens_out": usage.get("completion_tokens", 0),
            "cost_micros": 0,
        }


def get_provider() -> Any:
    if os.getenv("OPENAI_API_KEY"):
        return OpenAIProvider()
    return DeterministicProvider()
