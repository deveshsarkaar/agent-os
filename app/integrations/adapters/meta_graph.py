"""Facebook Page feed posts using a Page access token."""

import re
from urllib.parse import urlsplit

from .base import Adapter, AdapterResult, IntegrationError


class MetaGraphAdapter(Adapter):
    key = "meta_graph"
    department = "content"
    auth = ("META_ACCESS_TOKEN",)
    base_url = "https://graph.facebook.com"

    def tools(self) -> list[dict]:
        return [{
            "name": "meta_graph_publish_page_post",
            "description": "Publish a text post with an optional link to a Facebook Page now.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "page_id": {"type": "string", "pattern": "^[0-9]+$"},
                    "message": {"type": "string", "minLength": 1},
                    "link": {"type": "string", "format": "uri"},
                },
                "required": ["page_id", "message"],
                "additionalProperties": False,
            },
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        page_id = params.get("page_id")
        message = params.get("message")
        if not isinstance(page_id, str) or not re.fullmatch(r"[0-9]+", page_id):
            raise IntegrationError(f"{self.key}: invalid page_id")
        if not isinstance(message, str) or not message.strip():
            raise IntegrationError(f"{self.key}: message is required")
        payload = {"message": message, "published": True}
        if "link" in params:
            link = params["link"]
            try:
                parsed = urlsplit(link) if isinstance(link, str) else None
            except ValueError:
                parsed = None
            if parsed is None or parsed.scheme not in {"http", "https"} or not parsed.hostname:
                raise IntegrationError(f"{self.key}: link must be an HTTP(S) URL")
            payload["link"] = link
        response = self.call(
            "POST", f"/v26.0/{page_id}/feed",
            headers={"Authorization": f"Bearer {self.secret(self.auth[0])}"}, json=payload,
        )
        raw = self.json(response)
        if raw.get("error") or not isinstance(raw.get("id"), str) or not raw["id"].strip():
            raise IntegrationError(f"{self.key}: provider did not confirm a Page post ID")
        return self.result(action, raw["id"], raw)


ADAPTER = MetaGraphAdapter()
