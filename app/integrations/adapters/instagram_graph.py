"""Instagram professional-account publishing via Facebook Login."""

import re
from urllib.parse import urlsplit

from .base import Adapter, AdapterResult, IntegrationError

_ID = {"type": "string", "pattern": "^[0-9]+$"}
_MAX_CAPTION = 2200
_MAX_CAROUSEL_ITEMS = 20
_MAX_ALT_TEXT = 1000


def _hosted_url(value: object, field: str) -> str:
    try:
        parsed = urlsplit(value) if isinstance(value, str) else None
    except ValueError:
        parsed = None
    if parsed is None or parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
        raise IntegrationError(f"instagram_graph: {field} must be a hosted HTTPS URL without user info")
    return value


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
                        "caption": {"type": "string", "maxLength": _MAX_CAPTION},
                        "alt_text": {
                            "type": "string",
                            "maxLength": _MAX_ALT_TEXT,
                            "description": (
                                "Alt text for an image post, up to 1000 characters. "
                                "Image posts only: Meta does not accept it for Reels."
                            ),
                        },
                    },
                    "required": ["ig_user_id", "media_type", "media_url"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "instagram_graph_create_carousel",
                "description": (
                    "Create an unpublished carousel container from two to twenty hosted HTTPS image URLs. "
                    "Item containers are created first; publish the carousel container only once it is FINISHED."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "ig_user_id": dict(_ID),
                        "image_urls": {
                            "type": "array",
                            "items": {"type": "string", "format": "uri"},
                            "minItems": 2,
                            "maxItems": _MAX_CAROUSEL_ITEMS,
                        },
                        "caption": {"type": "string", "maxLength": _MAX_CAPTION},
                    },
                    "required": ["ig_user_id", "image_urls"],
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
            {
                "name": "instagram_graph_get_publishing_limit",
                "description": (
                    "Read how much of this account's 24-hour publishing quota is used. Publishing "
                    "stops at the quota, so check it before a batch of listing posts."
                ),
                "input_schema": {
                    "type": "object", "properties": {"ig_user_id": dict(_ID)},
                    "required": ["ig_user_id"], "additionalProperties": False,
                },
            },
        ]

    def _id(self, params: dict, name: str) -> str:
        value = params.get(name)
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]+", value):
            raise IntegrationError(f"{self.key}: invalid {name}")
        return value

    def _caption(self, params: dict) -> str | None:
        if "caption" not in params:
            return None
        caption = params["caption"]
        if not isinstance(caption, str) or len(caption) > _MAX_CAPTION:
            raise IntegrationError(f"{self.key}: invalid caption")
        return caption

    def _media_payload(self, params: dict) -> dict:
        media_type = params.get("media_type")
        url = _hosted_url(params.get("media_url"), "media_url")
        if media_type == "IMAGE":
            payload = {"image_url": url}
        elif media_type == "REELS":
            payload = {"media_type": "REELS", "video_url": url}
        else:
            raise IntegrationError(f"{self.key}: media_type must be IMAGE or REELS")
        caption = self._caption(params)
        if caption is not None:
            payload["caption"] = caption
        if "alt_text" in params:
            payload["alt_text"] = self._alt_text(params["alt_text"], media_type)
        return payload

    def _alt_text(self, value: object, media_type: object) -> str:
        if media_type != "IMAGE":
            raise IntegrationError(f"{self.key}: alt_text is only for image posts")
        if not isinstance(value, str) or not value.strip() or len(value) > _MAX_ALT_TEXT:
            raise IntegrationError(f"{self.key}: alt_text must be 1 to {_MAX_ALT_TEXT} characters")
        return value

    def _carousel_children(self, account: str, headers: dict, params: dict) -> list[str]:
        urls = params.get("image_urls")
        if not isinstance(urls, list) or not 2 <= len(urls) <= _MAX_CAROUSEL_ITEMS:
            raise IntegrationError(f"{self.key}: image_urls must list 2 to {_MAX_CAROUSEL_ITEMS} hosted HTTPS URLs")
        hosted = [_hosted_url(url, "image_urls") for url in urls]
        children: list[str] = []
        for url in hosted:
            payload = {"image_url": url, "is_carousel_item": True}
            raw = self.json(self.call("POST", f"/v26.0/{account}/media", headers=headers, json=payload))
            child = raw.get("id")
            if raw.get("error") or not isinstance(child, str) or not child.strip():
                raise IntegrationError(f"{self.key}: provider did not confirm a carousel item container")
            children.append(child)
        return children

    def _execute(self, action: str, params: dict) -> AdapterResult:
        headers = {"Authorization": f"Bearer {self.secret(self.auth[0])}"}
        if action == "instagram_graph_get_publishing_limit":
            return self._publishing_limit(action, params, headers)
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
        if action == "instagram_graph_create_carousel":
            children = self._carousel_children(account, headers, params)
            payload = {"media_type": "CAROUSEL", "children": ",".join(children)}
            caption = self._caption(params)
            if caption is not None:
                payload["caption"] = caption
            raw = self.json(self.call("POST", f"/v26.0/{account}/media", headers=headers, json=payload))
            container = raw.get("id")
            if raw.get("error") or not isinstance(container, str) or not container.strip():
                raise IntegrationError(f"{self.key}: provider did not confirm a carousel container ID")
            return self.result(action, container, {"id": container, "children": children})

        if action == "instagram_graph_create_media":
            endpoint, payload = "media", self._media_payload(params)
        else:
            endpoint, payload = "media_publish", {"creation_id": self._id(params, "creation_id")}
        response = self.call("POST", f"/v26.0/{account}/{endpoint}", headers=headers, json=payload)
        raw = self.json(response)
        if raw.get("error") or not isinstance(raw.get("id"), str) or not raw["id"].strip():
            raise IntegrationError(f"{self.key}: provider did not confirm an ID for {endpoint}")
        return self.result(action, raw["id"], raw)

    def _publishing_limit(self, action: str, params: dict, headers: dict) -> AdapterResult:
        account = self._id(params, "ig_user_id")
        raw = self.json(
            self.call("GET", f"/v26.0/{account}/content_publishing_limit", headers=headers,
                      params={"fields": "quota_usage,config"})
        )
        data = raw.get("data")
        entry = data[0] if isinstance(data, list) and data else None
        usage = entry.get("quota_usage") if isinstance(entry, dict) else None
        if raw.get("error") or type(usage) is not int or usage < 0:
            raise IntegrationError(f"{self.key}: provider did not report a publishing quota")
        limit = {"ig_user_id": account, "quota_usage": usage}
        config = entry.get("config")
        if isinstance(config, dict):
            for field in ("quota_total", "quota_duration"):
                value = config.get(field)
                if type(value) is int and value > 0:
                    limit[field] = value
        return self.result(action, None, limit)


ADAPTER = InstagramGraphAdapter()
