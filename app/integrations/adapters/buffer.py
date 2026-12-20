"""Buffer text updates through the current GraphQL API."""

from .base import Adapter, AdapterResult, IntegrationError

_CREATE_POST = """
mutation CreateBufferPost($input: CreatePostInput!) {
  createPost(input: $input) {
    __typename
    ... on PostActionSuccess { post { id } }
  }
}
"""
_MODES = ("addToQueue", "shareNow", "shareNext")
_SCHEDULING_TYPES = ("automatic", "notification")


class BufferAdapter(Adapter):
    key = "buffer"
    department = "content"
    auth = ("BUFFER_ACCESS_TOKEN",)
    base_url = "https://api.buffer.com"

    def tools(self) -> list[dict]:
        return [{
            "name": "buffer_create_update",
            "description": "Create a text update for one Buffer channel, with explicit scheduling mode and type.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "channel_id": {"type": "string", "minLength": 1},
                    "text": {"type": "string", "minLength": 1},
                    "mode": {"type": "string", "enum": list(_MODES)},
                    "scheduling_type": {"type": "string", "enum": list(_SCHEDULING_TYPES)},
                    "save_to_draft": {"type": "boolean", "default": False},
                },
                "required": ["channel_id", "text", "mode", "scheduling_type"],
                "additionalProperties": False,
            },
        }]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        channel, text = params["channel_id"], params["text"]
        mode, scheduling_type = params["mode"], params["scheduling_type"]
        save_to_draft = params.get("save_to_draft", False)
        if not all(isinstance(value, str) and value.strip() for value in (channel, text)):
            raise IntegrationError(f"{self.key}: channel_id and text are required")
        if mode not in _MODES or scheduling_type not in _SCHEDULING_TYPES or type(save_to_draft) is not bool:
            raise IntegrationError(f"{self.key}: invalid scheduling settings")
        response = self.call(
            "POST", "", headers={"Authorization": f"Bearer {self.secret(self.auth[0])}"},
            json={
                "query": _CREATE_POST,
                "variables": {"input": {
                    "channelId": channel, "text": text, "mode": mode,
                    "schedulingType": scheduling_type, "assets": [],
                    "needsApproval": False, "saveToDraft": save_to_draft,
                }},
            },
        )
        raw = self.json(response)
        data = raw.get("data")
        mutation = data.get("createPost") if isinstance(data, dict) else None
        post = mutation.get("post") if isinstance(mutation, dict) else None
        reference = post.get("id") if isinstance(post, dict) else None
        if (
            raw.get("errors") or not isinstance(mutation, dict) or mutation.get("__typename") != "PostActionSuccess"
            or not isinstance(reference, str) or not reference.strip()
        ):
            raise IntegrationError(f"{self.key}: provider did not confirm a Buffer update ID")
        return self.result(action, reference, raw)


ADAPTER = BufferAdapter()
