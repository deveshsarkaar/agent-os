"""LinkedIn user-generated posts via the versioned Posts API."""

import re

from .base import Adapter, AdapterResult, IntegrationError

_AUTHOR = r"urn:li:(?:person:[A-Za-z0-9_-]+|organization:[0-9]+)"


class LinkedInAdapter(Adapter):
    key = "linkedin"
    department = "content"
    auth = ("LINKEDIN_ACCESS_TOKEN",)
    base_url = "https://api.linkedin.com"

    def tools(self) -> list[dict]:
        return [{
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
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        author = params.get("author_urn")
        text = params.get("text")
        if not isinstance(author, str) or not re.fullmatch(_AUTHOR, author):
            raise IntegrationError(f"{self.key}: invalid author URN")
        if not isinstance(text, str) or not text.strip():
            raise IntegrationError(f"{self.key}: text is required")
        response = self.call(
            "POST", "/rest/posts",
            headers={
                "Authorization": f"Bearer {self.secret(self.auth[0])}",
                "Linkedin-Version": "202611",
                "X-Restli-Protocol-Version": "2.0.0",
            },
            json={
                "author": author,
                "commentary": text,
                "visibility": "PUBLIC",
                "distribution": {
                    "feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": [],
                },
                "lifecycleState": "PUBLISHED",
                "isReshareDisabledByAuthor": False,
            },
        )
        reference = response.headers.get("x-restli-id", "").strip()
        if response.status_code != 201 or not re.fullmatch(r"urn:li:(?:share|ugcPost):[0-9]+", reference):
            raise IntegrationError(f"{self.key}: provider did not confirm a LinkedIn post URN")
        return self.result(action, reference, {"id": reference})


ADAPTER = LinkedInAdapter()
