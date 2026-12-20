"""Search Apollo's people and company indexes without an OAuth connector."""
from .base import Adapter, AdapterResult, IntegrationError


class ApolloAdapter(Adapter):
    key = "apollo"
    department = "lead_research"
    auth = ("APOLLO_API_KEY",)
    base_url = "https://api.apollo.io"

    def tools(self) -> list[dict]:
        text = {"type": "string", "minLength": 1}
        texts = {"type": "array", "minItems": 1, "items": text}
        paging = {
            "page": {"type": "integer", "minimum": 1, "maximum": 500},
            "per_page": {"type": "integer", "minimum": 1, "maximum": 100},
        }
        return [
            {
                "name": "apollo_people_search",
                "description": "Search people by job title, location, or employer domain. No emails or phone numbers.",
                "input_schema": {
                    "type": "object", "additionalProperties": False,
                    "properties": {
                        "person_titles": texts, "person_locations": texts, "organization_domains": texts, **paging,
                    },
                    "anyOf": [{"required": [key]} for key in
                              ("person_titles", "person_locations", "organization_domains")],
                },
            },
            {
                "name": "apollo_company_search",
                "description": "Search companies by name, headquarters location, or domain. Uses one credit per page.",
                "input_schema": {
                    "type": "object", "additionalProperties": False,
                    "properties": {
                        "company_name": text, "organization_locations": texts, "organization_domains": texts, **paging,
                    },
                    "anyOf": [{"required": [key]} for key in
                              ("company_name", "organization_locations", "organization_domains")],
                },
            },
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        if action == "apollo_people_search":
            path, result_key = "/api/v1/mixed_people/api_search", "people"
            fields = {"person_titles": "person_titles[]", "person_locations": "person_locations[]"}
        else:
            path, result_key = "/api/v1/mixed_companies/search", "organizations"
            fields = {"organization_locations": "organization_locations[]"}
        fields["organization_domains"] = "q_organization_domains_list[]"
        query: dict[str, str | int | list[str]] = {}
        for name, provider_name in fields.items():
            if name in params:
                values = params[name]
                if not isinstance(values, list) or not values or any(
                    not isinstance(value, str) or not value.strip() for value in values
                ):
                    raise IntegrationError(f"apollo: {name} must contain non-empty strings")
                query[provider_name] = [value.strip() for value in values]
        if result_key == "organizations" and "company_name" in params:
            name = params["company_name"]
            if not isinstance(name, str) or not name.strip():
                raise IntegrationError("apollo: company_name must not be empty")
            query["q_organization_name"] = name.strip()
        if not query:
            raise IntegrationError("apollo: at least one search filter is required")
        for name, maximum in (("page", 500), ("per_page", 100)):
            if name in params:
                value = params[name]
                if type(value) is not int or not 1 <= value <= maximum:
                    raise IntegrationError(f"apollo: invalid {name}")
                query[name] = value
        payload = self.json(self.call(
            "POST", path, params=query,
            headers={"x-api-key": self.secret("APOLLO_API_KEY"), "accept": "application/json",
                     "content-type": "application/json", "cache-control": "no-cache"},
        ))
        results = payload.get(result_key)
        if not isinstance(results, list) or any(not isinstance(row, dict) for row in results):
            raise IntegrationError("apollo: invalid search response")
        reference = results[0].get("id") if results else None
        return self.result(action, reference if isinstance(reference, str) else None, payload)


ADAPTER = ApolloAdapter()
