"""Read public web pages and web search results via Firecrawl v2."""
import re
from urllib.parse import urlsplit

from .base import Adapter, AdapterResult, IntegrationError


class FirecrawlAdapter(Adapter):
    key = "firecrawl"
    department = "lead_research"
    auth = ("FIRECRAWL_API_KEY",)
    base_url = "https://api.firecrawl.dev"

    def tools(self) -> list[dict]:
        return [
            {
                "name": "firecrawl_scrape",
                "description": "Return markdown from a public HTTP or HTTPS page. No login or private targets.",
                "input_schema": {
                    "type": "object", "additionalProperties": False,
                    "properties": {"url": {"type": "string", "format": "uri", "minLength": 1}},
                    "required": ["url"],
                },
            },
            {
                "name": "firecrawl_search",
                "description": "Search the public web for titles, URLs and descriptions using Firecrawl's standard lane.",
                "input_schema": {
                    "type": "object", "additionalProperties": False, "required": ["query"],
                    "properties": {
                        "query": {"type": "string", "minLength": 1, "maxLength": 500},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                    },
                },
            },
        ]

    @staticmethod
    def _public_url(value: object) -> str:
        if not isinstance(value, str) or not value or "\\" in value or any(c.isspace() for c in value):
            raise IntegrationError("firecrawl: expected a public HTTP or HTTPS URL")
        try:
            target = urlsplit(value)
            host = (target.hostname or "").encode("idna").decode("ascii").rstrip(".")
            # Keep the hosted provider as the only HTTP destination and only
            # ask it to fetch regular domain names on default web ports.
            port = 443 if target.scheme == "https" else 80
            label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
            if (
                target.scheme not in ("https", "http") or target.port not in (None, port)
                or target.username is not None or target.password is not None
                or not re.fullmatch(rf"(?:{label}\.)+(?:[a-z]{{2,63}}|xn--[a-z0-9-]{{1,59}})", host, re.I)
                or host.rsplit(".", 1)[-1].lower() in {"local", "localhost", "internal", "onion", "invalid"}
            ):
                raise ValueError
        except (ValueError, UnicodeError):
            raise IntegrationError("firecrawl: expected a public HTTP or HTTPS URL") from None
        return value

    def _execute(self, action: str, params: dict) -> AdapterResult:
        scrape = action == "firecrawl_scrape"
        if scrape:
            path = "/v2/scrape"
            body = {"url": self._public_url(params["url"]), "formats": ["markdown"], "timeout": 12000}
        else:
            path = "/v2/search"
            query, limit = params["query"], params.get("limit", 10)
            if not isinstance(query, str) or not 1 <= len(query.strip()) <= 500:
                raise IntegrationError("firecrawl: query must contain 1 to 500 characters")
            if type(limit) is not int or not 1 <= limit <= 100:
                raise IntegrationError("firecrawl: invalid result limit")
            body = {"query": query.strip(), "limit": limit, "sources": ["web"], "lane": "instant"}
        payload = self.json(self.call(
            "POST", path, json=body, headers={"Authorization": f"Bearer {self.secret('FIRECRAWL_API_KEY')}"},
        ))
        data = payload.get("data")
        if payload.get("success") is not True or not isinstance(data, dict):
            raise IntegrationError("firecrawl: provider did not confirm success")
        if scrape:
            metadata = data.get("metadata")
            status = metadata.get("statusCode") if isinstance(metadata, dict) else None
            if type(status) is int and status >= 400:
                raise IntegrationError(f"firecrawl: target returned HTTP {status}")
            if not isinstance(data.get("markdown"), str):
                raise IntegrationError("firecrawl: missing scrape markdown")
        elif not isinstance(data.get("web"), list) or any(not isinstance(row, dict) for row in data["web"]):
            raise IntegrationError("firecrawl: invalid web results")
        reference = payload.get("id")
        return self.result(action, reference if isinstance(reference, str) else None, payload)


ADAPTER = FirecrawlAdapter()
