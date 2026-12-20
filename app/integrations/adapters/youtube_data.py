"""Metadata-only initiation of a YouTube resumable upload."""

import re
from urllib.parse import parse_qs, urlsplit

from .base import Adapter, AdapterResult, IntegrationError


class YouTubeDataAdapter(Adapter):
    key = "youtube_data"
    department = "content"
    auth = ("YOUTUBE_ACCESS_TOKEN",)
    base_url = "https://www.googleapis.com"

    def tools(self) -> list[dict]:
        return [{
            "name": "youtube_data_init_upload",
            "description": "Open a YouTube resumable upload session with video metadata; does not upload or publish video.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "minLength": 1, "maxLength": 100},
                    "description": {"type": "string"},
                    "category_id": {"type": "string", "pattern": "^[0-9]+$"},
                    "privacy_status": {"type": "string", "enum": ["private", "unlisted", "public"], "default": "private"},
                    "made_for_kids": {"type": "boolean"},
                    "content_length": {"type": "integer", "minimum": 1},
                    "content_type": {"type": "string", "pattern": "^(video/[A-Za-z0-9.+_-]+|application/octet-stream)$"},
                },
                "required": ["title", "made_for_kids", "content_length", "content_type"],
                "additionalProperties": False,
            },
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        title = params["title"]
        length, mime = params["content_length"], params["content_type"]
        privacy, made_for_kids = params.get("privacy_status", "private"), params["made_for_kids"]
        if not isinstance(title, str) or not title.strip() or len(title) > 100:
            raise IntegrationError(f"{self.key}: invalid title")
        if type(length) is not int or length < 1:
            raise IntegrationError(f"{self.key}: invalid content_length")
        if not isinstance(mime, str) or not re.fullmatch(r"video/[A-Za-z0-9.+_-]+|application/octet-stream", mime):
            raise IntegrationError(f"{self.key}: invalid content_type")
        if privacy not in ("private", "unlisted", "public") or type(made_for_kids) is not bool:
            raise IntegrationError(f"{self.key}: invalid video privacy or audience setting")
        snippet = {"title": title}
        if "description" in params:
            description = params["description"]
            if not isinstance(description, str):
                raise IntegrationError(f"{self.key}: invalid description")
            snippet["description"] = description
        if "category_id" in params:
            category = params["category_id"]
            if not isinstance(category, str) or not re.fullmatch(r"[0-9]+", category):
                raise IntegrationError(f"{self.key}: invalid category_id")
            snippet["categoryId"] = category
        response = self.call(
            "POST", "/upload/youtube/v3/videos", params={"uploadType": "resumable", "part": "snippet,status"},
            headers={
                "Authorization": f"Bearer {self.secret(self.auth[0])}",
                "X-Upload-Content-Length": str(length), "X-Upload-Content-Type": mime,
            },
            json={"snippet": snippet, "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": made_for_kids}},
        )
        location = response.headers.get("Location", "")
        try:
            parsed = urlsplit(location)
            session_ids = parse_qs(parsed.query).get("upload_id", [])
            valid = (
                parsed.scheme == "https" and parsed.netloc == "www.googleapis.com"
                and parsed.path == "/upload/youtube/v3/videos" and not parsed.fragment
                and len(session_ids) == 1
            )
        except ValueError:
            valid = False
        if response.status_code != 200 or not valid:
            raise IntegrationError(f"{self.key}: provider did not confirm a YouTube upload session")
        # The session URI grants upload access. Keep it in the caller-only raw
        # payload; it is not a public reference or a video ID.
        return self.result(action, None, {"upload_url": location})


ADAPTER = YouTubeDataAdapter()
