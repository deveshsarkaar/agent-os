"""Instagram professional-account publishing via Facebook Login."""

import re
from urllib.parse import urlsplit

from .base import Adapter, AdapterResult, IntegrationError

_ID = {"type": "string", "pattern": "^[0-9]+$"}


class InstagramGraphAdapter(Adapter):
    key = "instagram_graph"
    department = "content"
    auth = ("INSTAGRAM_ACCESS_TOKEN",)
    base_url = "https://graph.facebook.com"

    def tools(self) -> list[dict]:
        return [
            {
                "name": "instagram_graph_create_media",
                "description": "Create an unpublished single-image or Reel container from a hosted HTTPS URL.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "ig_user_id": dict(_ID),
                        "media_type": {"type": "string", "enum": ["IMAGE", "REELS"]},
                        "media_url": {"type": "string", "format": "uri"},
                        "caption": {"type": "string", "maxLength": 2200},
                    },
                    "required": ["ig_user_id", "media_type", "media_url"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "instagram_graph_get_media_status",
                "description": "Read an Instagram container's status. Publish only when FINISHED.",
                "input_schema": {
                    "type": "object", "properties": {"creation_id": dict(_ID)},
                    "required": ["creation_id"], "additionalProperties": False,
                },
            },
            {
                "name": "instagram_graph_publish_media",
                "description": "Publish an existing Instagram container once its status is FINISHED.",
                "input_schema": {
                    "type": "object", "properties": {"ig_user_id": dict(_ID), "creation_id": dict(_ID)},
                    "required": ["ig_user_id", "creation_id"], "additionalProperties": False,
                },
            },
        ]

    def _id(self, params: dict, name: str) -> str:
        value = params.get(name)
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]+", value):
            raise IntegrationError(f"{self.key}: invalid {name}")
        return value

    def _media_payload(self, params: dict) -> dict:
        media_type = params.get("media_type")
        url = params.get("media_url")
        try:
            parsed = urlsplit(url) if isinstance(url, str) else None
        except ValueError:
            parsed = None
        if parsed is None or parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
            raise IntegrationError(f"{self.key}: media_url must be a hosted HTTPS URL without user info")
        if media_type == "IMAGE":
            payload = {"image_url": url}
        elif media_type == "REELS":
            payload = {"media_type": "REELS", "video_url": url}
        else:
            raise IntegrationError(f"{self.key}: media_type must be IMAGE or REELS")
        if "caption" in params:
            caption = params["caption"]
            if not isinstance(caption, str) or len(caption) > 2200:
                raise IntegrationError(f"{self.key}: invalid caption")
            payload["caption"] = caption
        return payload

    def _execute(self, action: str, params: dict) -> AdapterResult:
        headers = {"Authorization": f"Bearer {self.secret(self.auth[0])}"}
        if action == "instagram_graph_get_media_status":
            creation_id = self._id(params, "creation_id")
            response = self.call("GET", f"/v26.0/{creation_id}", headers=headers, params={"fields": "status_code"})
            raw = self.json(response)
            code = raw.get("status_code")
            reference = raw.get("id")
            if (
                raw.get("error") or code not in ("IN_PROGRESS", "FINISHED", "PUBLISHED", "ERROR", "EXPIRED")
                or (reference is not None and reference != creation_id)
            ):
                raise IntegrationError(f"{self.key}: provider did not confirm this container's status")
            status = {"status_code": code}
            if reference is not None:
                status["id"] = reference
            return self.result(action, reference, status)

        account = self._id(params, "ig_user_id")
        if action == "instagram_graph_create_media":
            endpoint, payload = "media", self._media_payload(params)
        else:
            endpoint, payload = "media_publish", {"creation_id": self._id(params, "creation_id")}
        response = self.call("POST", f"/v26.0/{account}/{endpoint}", headers=headers, json=payload)
        raw = self.json(response)
        if raw.get("error") or not isinstance(raw.get("id"), str) or not raw["id"].strip():
            raise IntegrationError(f"{self.key}: provider did not confirm an ID for {endpoint}")
        return self.result(action, raw["id"], raw)


ADAPTER = InstagramGraphAdapter()
