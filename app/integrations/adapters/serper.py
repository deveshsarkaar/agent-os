"""Search Google web and local places results via Serper."""
from .base import Adapter, AdapterResult, IntegrationError


class SerperAdapter(Adapter):
    key = "serper"
    department = "lead_research"
    auth = ("SERPER_API_KEY",)
    base_url = "https://google.serper.dev"

    def tools(self) -> list[dict]:
        return [
            {
                "name": name, "description": description,
                "input_schema": {
                    "type": "object", "additionalProperties": False, "required": ["query"],
                    "properties": {
                        "query": {"type": "string", "minLength": 1},
                        "country": {"type": "string", "pattern": "^[A-Za-z]{2}$"},
                        "language": {"type": "string", "pattern": "^[A-Za-z]{2}$"},
                    },
                },
            }
            for name, description in (
                ("serper_search", "Find Google web results for a query."),
                ("serper_places", "Find local business and place results. Include a city in the query when relevant."),
            )
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        query = params["query"]
        if not isinstance(query, str) or not query.strip():
            raise IntegrationError("serper: query must not be empty")
        body = {"q": query.strip()}
        for field, provider_field in (("country", "gl"), ("language", "hl")):
            if field in params:
                value = params[field]
                if not isinstance(value, str) or len(value) != 2 or not value.isascii() or not value.isalpha():
                    raise IntegrationError(f"serper: invalid {field} code")
                body[provider_field] = value.lower()
        places = action == "serper_places"
        data = self.json(self.call(
            "POST", "/places" if places else "/search", json=body,
            headers={"X-API-KEY": self.secret("SERPER_API_KEY")},
        ))
        rows = data.get("places" if places else "organic")
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise IntegrationError("serper: invalid search response")
        reference = (rows[0].get("placeId") or rows[0].get("cid")) if places and rows else None
        return self.result(action, reference if isinstance(reference, str) else None, data)


ADAPTER = SerperAdapter()
