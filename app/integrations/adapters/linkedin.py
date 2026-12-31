"""LinkedIn user-generated posts via the versioned Posts API."""

import re
from urllib.parse import urlsplit

from .base import Adapter, AdapterResult, IntegrationError

_AUTHOR = r"urn:li:(?:person:[A-Za-z0-9_-]+|organization:[0-9]+)"
_THUMBNAIL = r"urn:li:image:[A-Za-z0-9_-]+"


class LinkedInAdapter(Adapter):
    key = "linkedin"
    department = "content"
    auth = ("LINKEDIN_ACCESS_TOKEN",)
    base_url = "https://api.linkedin.com"

    def tools(self) -> list[dict]:
        return [
            {
                "name": "linkedin_create_post",
                "description": "Publish a public text-only LinkedIn post using a person or organization author URN.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "author_urn": {"type": "string", "pattern": f"^{_AUTHOR}$"},
                        "text": {"type": "string", "minLength": 1},
                    },
                    "required": ["author_urn", "text"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "linkedin_create_article_post",
                "description": (
                    "Publish a public LinkedIn post with an article card pointing at a listing page. "
                    "LinkedIn does not scrape the page: send the title, and the description and thumbnail you want shown."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "author_urn": {"type": "string", "pattern": f"^{_AUTHOR}$"},
                        "text": {"type": "string", "minLength": 1},
                        "source": {"type": "string", "format": "uri"},
                        "title": {"type": "string", "minLength": 1, "maxLength": 200},
                        "description": {"type": "string", "maxLength": 1000},
                        "thumbnail_urn": {"type": "string", "pattern": f"^{_THUMBNAIL}$"},
                    },
                    "required": ["author_urn", "text", "source", "title"],
                    "additionalProperties": False,
                },
            },
        ]

    def _commentary(self, params: dict) -> tuple[str, str]:
        author = params.get("author_urn")
        text = params.get("text")
        if not isinstance(author, str) or not re.fullmatch(_AUTHOR, author):
            raise IntegrationError(f"{self.key}: invalid author URN")
        if not isinstance(text, str) or not text.strip():
            raise IntegrationError(f"{self.key}: text is required")
        return author, text

    def _article(self, params: dict) -> dict:
        source = params.get("source")
        try:
            parsed = urlsplit(source) if isinstance(source, str) else None
        except ValueError:
            parsed = None
        if parsed is None or parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
            raise IntegrationError(f"{self.key}: source must be an HTTPS URL without user info")
        title = params.get("title")
        if not isinstance(title, str) or not title.strip() or len(title) > 200:
            raise IntegrationError(f"{self.key}: title is required and limited to 200 characters")
        article = {"source": source, "title": title}
        if "description" in params:
            description = params["description"]
            if not isinstance(description, str) or len(description) > 1000:
                raise IntegrationError(f"{self.key}: invalid description")
            article["description"] = description
        if "thumbnail_urn" in params:
            thumbnail = params["thumbnail_urn"]
            if not isinstance(thumbnail, str) or not re.fullmatch(_THUMBNAIL, thumbnail):
                raise IntegrationError(f"{self.key}: invalid thumbnail URN")
            article["thumbnail"] = thumbnail
        return article

    def _execute(self, action: str, params: dict) -> AdapterResult:
        author, text = self._commentary(params)
        body = {
            "author": author,
            "commentary": text,
            "visibility": "PUBLIC",
            "distribution": {
                "feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": [],
            },
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }
        if action == "linkedin_create_article_post":
            body["content"] = {"article": self._article(params)}
        response = self.call(
            "POST", "/rest/posts",
            headers={
                "Authorization": f"Bearer {self.secret(self.auth[0])}",
                "Linkedin-Version": "202611",
                "X-Restli-Protocol-Version": "2.0.0",
            },
            json=body,
        )
        reference = response.headers.get("x-restli-id", "").strip()
        if response.status_code != 201 or not re.fullmatch(r"urn:li:(?:share|ugcPost):[0-9]+", reference):
            raise IntegrationError(f"{self.key}: provider did not confirm a LinkedIn post URN")
        return self.result(action, reference, {"id": reference})


ADAPTER = LinkedInAdapter()
