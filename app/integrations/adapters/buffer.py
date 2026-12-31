"""Buffer publishing through the current GraphQL API.

Buffer takes every call as one POST to ``https://api.buffer.com``: queries read
the account's organizations and channels, and the ``createPost`` mutation
schedules a post. GraphQL answers 200 even when it refuses, so a refusal is
read from the body: typed errors arrive in ``data`` (``MutationError`` and its
subtypes) and unrecoverable ones in ``errors``. Only the typed message is
reported back - it is the one Buffer writes for the caller - and the shared
layer still scrubs any credential from it.
"""

from datetime import datetime

from .base import Adapter, AdapterResult, IntegrationError

_CREATE_POST = """
mutation CreateBufferPost($input: CreatePostInput!) {
  createPost(input: $input) {
    __typename
    ... on PostActionSuccess { post { id } }
    ... on MutationError { message }
  }
}
"""
_ORGANIZATIONS = """
query BufferOrganizations {
  account {
    organizations { id name }
  }
}
"""
_CHANNELS = """
query BufferChannels($organizationId: OrganizationId!) {
  channels(input: { organizationId: $organizationId }) {
    id
    name
    descriptor
    displayName
    service
    type
    hasActiveMemberDevice
    isDisconnected
    isLocked
    isQueuePaused
  }
}
"""
#: ``customScheduled`` is the only mode that takes an exact time; the other
#: three let Buffer place the post (next slot, now, or next).
_MODES = ("addToQueue", "shareNow", "shareNext", "customScheduled")
_SCHEDULING_TYPES = ("automatic", "notification")


class BufferAdapter(Adapter):
    key = "buffer"
    department = "content"
    auth = ("BUFFER_ACCESS_TOKEN",)
    base_url = "https://api.buffer.com"

    def tools(self) -> list[dict]:
        return [
            {
                "name": "buffer_create_update",
                "description": (
                    "Create a text update for one Buffer channel, with explicit scheduling mode "
                    "and type. Use mode customScheduled with due_at for an exact publish time."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "channel_id": {"type": "string", "minLength": 1},
                        "text": {"type": "string", "minLength": 1},
                        "mode": {"type": "string", "enum": list(_MODES)},
                        "scheduling_type": {"type": "string", "enum": list(_SCHEDULING_TYPES)},
                        "save_to_draft": {"type": "boolean", "default": False},
                        "due_at": {
                            "type": "string",
                            "description": (
                                "ISO 8601 publish time with a UTC offset. Required for "
                                "customScheduled and refused for every other mode."
                            ),
                        },
                    },
                    "required": ["channel_id", "text", "mode", "scheduling_type"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "buffer_list_organizations",
                "description": "List the Buffer organizations this API key can post for, with their IDs.",
                "input_schema": {
                    "type": "object", "properties": {}, "required": [],
                    "additionalProperties": False,
                },
            },
            {
                "name": "buffer_list_channels",
                "description": (
                    "List one organization's connected channels: id, network, name and whether "
                    "the channel is connected, locked, paused, or able to publish automatically."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"organization_id": {"type": "string", "minLength": 1}},
                    "required": ["organization_id"],
                    "additionalProperties": False,
                },
            },
        ]

    def _due_at(self, value: object) -> str:
        if not isinstance(value, str) or not value.strip():
            raise IntegrationError(f"{self.key}: invalid due_at")
        try:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise IntegrationError(f"{self.key}: invalid due_at") from None
        if moment.tzinfo is None:
            raise IntegrationError(f"{self.key}: due_at needs a UTC offset")
        return value

    def _graphql(self, query: str, variables: dict) -> dict:
        response = self.call(
            "POST", "",
            headers={"Authorization": f"Bearer {self.secret(self.auth[0])}"},
            json={"query": query, "variables": variables},
        )
        return self.json(response)

    def _execute(self, action: str, params: dict) -> AdapterResult:
        if action == "buffer_list_organizations":
            return self._organizations(action)
        if action == "buffer_list_channels":
            return self._channels(action, params)
        return self._create(action, params)

    def _create(self, action: str, params: dict) -> AdapterResult:
        channel, text = params["channel_id"], params["text"]
        mode, scheduling_type = params["mode"], params["scheduling_type"]
        save_to_draft = params.get("save_to_draft", False)
        if not all(isinstance(value, str) and value.strip() for value in (channel, text)):
            raise IntegrationError(f"{self.key}: channel_id and text are required")
        if mode not in _MODES or scheduling_type not in _SCHEDULING_TYPES or type(save_to_draft) is not bool:
            raise IntegrationError(f"{self.key}: invalid scheduling settings")
        payload = {
            "channelId": channel, "text": text, "mode": mode,
            "schedulingType": scheduling_type, "assets": [],
            "needsApproval": False, "saveToDraft": save_to_draft,
        }
        if mode == "customScheduled":
            payload["dueAt"] = self._due_at(params.get("due_at"))
        elif "due_at" in params:
            raise IntegrationError(f"{self.key}: due_at is only for customScheduled")
        raw = self._graphql(_CREATE_POST, {"input": payload})
        data = raw.get("data")
        mutation = data.get("createPost") if isinstance(data, dict) else None
        post = mutation.get("post") if isinstance(mutation, dict) else None
        reference = post.get("id") if isinstance(post, dict) else None
        if (
            raw.get("errors") or not isinstance(mutation, dict) or mutation.get("__typename") != "PostActionSuccess"
            or not isinstance(reference, str) or not reference.strip()
        ):
            raise IntegrationError(self._refusal(mutation))
        return self.result(action, reference, raw)

    def _refusal(self, mutation: object) -> str:
        """Buffer's own typed reason, on one bounded line, or a plain refusal."""
        if isinstance(mutation, dict):
            message = mutation.get("message")
            typename = mutation.get("__typename")
            if isinstance(message, str) and message.strip():
                reason = " ".join(message.split())[:200]
                if isinstance(typename, str) and typename.strip():
                    return f"{self.key}: {typename.strip()} - {reason}"
                return f"{self.key}: {reason}"
            if isinstance(typename, str) and typename.strip():
                return f"{self.key}: provider refused the post ({typename.strip()})"
        return f"{self.key}: provider did not confirm a Buffer update ID"

    def _organizations(self, action: str) -> AdapterResult:
        raw = self._graphql(_ORGANIZATIONS, {})
        data = raw.get("data")
        account = data.get("account") if isinstance(data, dict) else None
        listed = account.get("organizations") if isinstance(account, dict) else None
        if raw.get("errors") or not isinstance(listed, list):
            raise IntegrationError(f"{self.key}: provider did not return the organizations")
        organizations = []
        for organization in listed:
            identifier = organization.get("id") if isinstance(organization, dict) else None
            if not isinstance(identifier, str) or not identifier.strip():
                raise IntegrationError(f"{self.key}: provider returned an organization without an ID")
            name = organization.get("name")
            organizations.append({
                "organization_id": identifier,
                "name": name if isinstance(name, str) else "",
            })
        return self.result(action, None, {"organizations": organizations})

    def _channels(self, action: str, params: dict) -> AdapterResult:
        organization = params.get("organization_id")
        if not isinstance(organization, str) or not organization.strip():
            raise IntegrationError(f"{self.key}: organization_id is required")
        raw = self._graphql(_CHANNELS, {"organizationId": organization})
        data = raw.get("data")
        listed = data.get("channels") if isinstance(data, dict) else None
        if raw.get("errors") or not isinstance(listed, list):
            raise IntegrationError(f"{self.key}: provider did not return the channels")
        channels = []
        for channel in listed:
            identifier = channel.get("id") if isinstance(channel, dict) else None
            if not isinstance(identifier, str) or not identifier.strip():
                raise IntegrationError(f"{self.key}: provider returned a channel without an ID")
            entry = {"channel_id": identifier}
            for field in ("name", "descriptor", "displayName", "service", "type"):
                value = channel.get(field)
                entry[field] = value if isinstance(value, str) else ""
            for field in ("hasActiveMemberDevice", "isDisconnected", "isLocked", "isQueuePaused"):
                entry[field] = channel.get(field) is True
            channels.append(entry)
        return self.result(action, None, {"organization_id": organization, "channels": channels})


ADAPTER = BufferAdapter()
