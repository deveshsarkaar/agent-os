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
        ] + [{
            "name": "serper_locality_keywords",
            "description": (
                "Collect Google keyword ideas for one locality: related searches, questions people ask, "
                "local businesses and ranking page titles."
            ),
            "input_schema": {
                "type": "object", "additionalProperties": False, "required": ["keyword", "locality"],
                "properties": {
                    "keyword": {"type": "string", "minLength": 1},
                    "locality": {"type": "string", "minLength": 1},
                    "country": {"type": "string", "pattern": "^[A-Za-z]{2}$"},
                    "language": {"type": "string", "pattern": "^[A-Za-z]{2}$"},
                },
            },
        }]

    @staticmethod
    def _locality_query(params: dict) -> str:
        keyword = params.get("keyword")
        locality = params.get("locality")
        if not isinstance(keyword, str) or not keyword.strip():
            raise IntegrationError("serper: keyword must not be empty")
        if not isinstance(locality, str) or not locality.strip():
            raise IntegrationError("serper: locality must not be empty")
        return f"{keyword.strip()} in {locality.strip()}"

    @staticmethod
    def _keyword_ideas(data: dict, query: str) -> dict:
        def rows(key: str) -> list[dict]:
            value = data.get(key)
            if value is None:
                return []
            if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
                raise IntegrationError(f"serper: invalid {key} in search response")
            return value

        def strings(key: str, field: str) -> list[str]:
            return [
                row[field] for row in rows(key)
                if isinstance(row.get(field), str) and row[field].strip()
            ]

        businesses = []
        for row in rows("places"):
            name = row.get("title")
            if isinstance(name, str) and name.strip():
                businesses.append({"name": name, "address": row.get("address")})
        return {
            "query": query,
            "related_searches": strings("relatedSearches", "query")[:20],
            "questions": strings("peopleAlsoAsk", "question")[:20],
            "local_businesses": businesses[:20],
            "page_titles": strings("organic", "title")[:20],
        }

    def _execute(self, action: str, params: dict) -> AdapterResult:
        if action == "serper_locality_keywords":
            query = self._locality_query(params)
            body = {"q": query}
            for field, provider_field in (("country", "gl"), ("language", "hl")):
                if field in params:
                    value = params[field]
                    if not isinstance(value, str) or len(value) != 2 or not value.isascii() or not value.isalpha():
                        raise IntegrationError(f"serper: invalid {field} code")
                    body[provider_field] = value.lower()
            data = self.json(self.call(
                "POST", "/search", json=body, headers={"X-API-KEY": self.secret("SERPER_API_KEY")},
            ))
            return self.result(action, "", self._keyword_ideas(data, query))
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
