"""Search Exa's web index using the documented neural mode."""
from .base import Adapter, AdapterResult, IntegrationError


class ExaAdapter(Adapter):
    key = "exa"
    department = "lead_research"
    auth = ("EXA_API_KEY",)
    base_url = "https://api.exa.ai"

    def tools(self) -> list[dict]:
        return [{
            "name": "exa_search",
            "description": "Search the web semantically with Exa's neural mode.",
            "input_schema": {
                "type": "object", "additionalProperties": False, "required": ["query"],
                "properties": {
                    "query": {"type": "string", "minLength": 1},
                    "num_results": {"type": "integer", "minimum": 1, "maximum": 100},
                },
            },
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        query, limit = params["query"], params.get("num_results", 10)
        if not isinstance(query, str) or not query.strip():
            raise IntegrationError("exa: query must not be empty")
        if type(limit) is not int or not 1 <= limit <= 100:
            raise IntegrationError("exa: invalid result limit")
        data = self.json(self.call(
            "POST", "/search", json={"query": query.strip(), "type": "neural", "numResults": limit},
            headers={"x-api-key": self.secret("EXA_API_KEY")},
        ))
        results = data.get("results")
        if not isinstance(results, list) or any(not isinstance(row, dict) for row in results):
            raise IntegrationError("exa: invalid search response")
        reference = data.get("requestId")
        return self.result(action, reference if isinstance(reference, str) else None, data)


ADAPTER = ExaAdapter()
