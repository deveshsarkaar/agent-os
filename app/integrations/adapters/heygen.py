"""Submit a script-based avatar render to HeyGen."""

import re

from .base import Adapter, AdapterResult, IntegrationError

_RATIOS = ("16:9", "9:16", "4:5", "5:4", "1:1", "auto")
_RETRY_KEY = r"[A-Za-z0-9_:\-.]{1,255}"


class HeyGenAdapter(Adapter):
    key = "heygen"
    department = "content"
    auth = ("HEYGEN_API_KEY",)
    base_url = "https://api.heygen.com"

    def tools(self) -> list[dict]:
        return [{
            "name": "heygen_create_avatar_video",
            "description": "Submit an avatar video render. Success confirms the render job, not a finished video.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "avatar_id": {"type": "string", "minLength": 1},
                    "voice_id": {"type": "string", "minLength": 1},
                    "script": {"type": "string", "minLength": 1},
                    "title": {"type": "string", "minLength": 1},
                    "aspect_ratio": {"type": "string", "enum": list(_RATIOS)},
                    "idempotency_key": {"type": "string", "pattern": f"^{_RETRY_KEY}$"},
                },
                "required": ["avatar_id", "voice_id", "script"],
                "additionalProperties": False,
            },
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        payload = {"type": "avatar"}
        for name in ("avatar_id", "voice_id", "script", "title"):
            if name in params:
                value = params[name]
                if not isinstance(value, str) or not value.strip():
                    raise IntegrationError(f"{self.key}: invalid {name}")
                payload[name] = value
        if "aspect_ratio" in params:
            ratio = params["aspect_ratio"]
            if ratio not in _RATIOS:
                raise IntegrationError(f"{self.key}: invalid aspect_ratio")
            payload["aspect_ratio"] = ratio
        headers = {"x-api-key": self.secret(self.auth[0])}
        if "idempotency_key" in params:
            retry_key = params["idempotency_key"]
            if not isinstance(retry_key, str) or not re.fullmatch(_RETRY_KEY, retry_key):
                raise IntegrationError(f"{self.key}: invalid idempotency_key")
            headers["Idempotency-Key"] = retry_key
        response = self.call("POST", "/v3/videos", headers=headers, json=payload)
        raw = self.json(response)
        data = raw.get("data")
        reference = data.get("video_id") if isinstance(data, dict) else None
        if raw.get("error") or not isinstance(reference, str) or not reference.strip():
            raise IntegrationError(f"{self.key}: provider did not confirm a HeyGen video job ID")
        return self.result(action, reference, raw)


ADAPTER = HeyGenAdapter()
