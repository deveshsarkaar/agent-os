"""Search the web using Tavily's Search API."""
from .base import Adapter, AdapterResult, IntegrationError


class TavilyAdapter(Adapter):
    key = "tavily"
    department = "lead_research"
    auth = ("TAVILY_API_KEY",)
    base_url = "https://api.tavily.com"

    def tools(self) -> list[dict]:
        return [{
            "name": "tavily_search",
            "description": "Search public sources with Tavily using basic search depth.",
            "input_schema": {
                "type": "object", "additionalProperties": False, "required": ["query"],
                "properties": {
                    "query": {"type": "string", "minLength": 1},
                    "max_results": {"type": "integer", "minimum": 1, "maximum": 20},
                },
            },
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        query, limit = params["query"], params.get("max_results", 10)
        if not isinstance(query, str) or not query.strip():
            raise IntegrationError("tavily: query must not be empty")
        if type(limit) is not int or not 1 <= limit <= 20:
            raise IntegrationError("tavily: invalid result limit")
        data = self.json(self.call(
            "POST", "/search", json={"query": query.strip(), "search_depth": "basic", "max_results": limit},
            headers={"Authorization": f"Bearer {self.secret('TAVILY_API_KEY')}"},
        ))
        results = data.get("results")
        if not isinstance(results, list) or any(not isinstance(row, dict) for row in results):
            raise IntegrationError("tavily: invalid search response")
        reference = data.get("request_id")
        return self.result(action, reference if isinstance(reference, str) else None, data)


ADAPTER = TavilyAdapter()
