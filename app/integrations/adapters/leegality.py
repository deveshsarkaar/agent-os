"""Leegality v3 eSigning requests and document status.

A request runs a published workflow, so the caller supplies the workflow ID
from the Leegality dashboard, the PDF as base64, and the invitees. Sending a
document starts a metered e-signing run, which is why the tool is a paid
approval class in the adapter manifest.
"""

import os
import re
from typing import Annotated, Callable
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    ValidationError,
    model_validator,
)

from .base import Adapter, AdapterResult, IntegrationError

_BASE_URL = "https://app1.leegality.com"
_ALLOWED_HOSTS = frozenset({"app1.leegality.com", "sandbox.leegality.com"})
_PROFILE_ID = r"^[A-Za-z0-9_-]{4,64}$"
_DOCUMENT_ID = r"^[A-Za-z0-9]{10,40}$"
_DOCUMENT_NAME = r"^[A-Za-z0-9 +|:,_.\[\]&/@()-]{1,255}$"
_BASE64_PDF = r"^[A-Za-z0-9+/\r\n]+={0,2}$"
_IRN = r"^[A-Za-z0-9 +|:,_.\[\]&/@()-]{1,255}$"
_PHONE = r"^[0-9]{10}$"


class _Invitee(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Annotated[str, Field(min_length=1, max_length=255)]
    email: EmailStr | None = None
    phone: Annotated[
        str, Field(pattern=_PHONE, description="10-digit Indian mobile number.")
    ] | None = None

    @model_validator(mode="after")
    def _reachable(self) -> "_Invitee":
        if self.email is None and self.phone is None:
            raise ValueError("provide an email or a phone for each invitee")
        return self


class _SignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    profile_id: Annotated[str, Field(pattern=_PROFILE_ID)]
    document_name: Annotated[str, Field(pattern=_DOCUMENT_NAME)]
    document_base64: Annotated[
        str,
        Field(pattern=_BASE64_PDF, max_length=40_000_000, description="Base64-encoded PDF."),
    ]
    invitees: Annotated[list[_Invitee], Field(min_length=1, max_length=20)]
    irn: Annotated[str, Field(pattern=_IRN)] | None = None


class _DocumentLookup(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    document_id: Annotated[str, Field(pattern=_DOCUMENT_ID)]


_ACTIONS: dict[str, tuple[type[BaseModel], str, str]] = {
    "leegality_create_sign_request": (
        _SignRequest,
        "Send a PDF for eSigning through a published Leegality workflow.",
        "_create_sign_request",
    ),
    "leegality_get_document_status": (
        _DocumentLookup,
        "Read the current status of one Leegality document by document ID.",
        "_get_document_status",
    ),
}


class LeegalityAdapter(Adapter):
    key = "leegality"
    department = "sales"
    auth = ("LEEGALITY_AUTH_TOKEN",)
    base_url = _BASE_URL

    def tools(self) -> list[dict]:
        return [
            {
                "name": name,
                "description": description,
                "input_schema": model.model_json_schema(),
            }
            for name, (model, description, _handler) in _ACTIONS.items()
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        model, _description, handler_name = _ACTIONS[action]
        try:
            args = model.model_validate(params)
        except ValidationError:
            raise IntegrationError(f"{self.key}: invalid input for {action}") from None
        handler: Callable[[str, BaseModel], AdapterResult] = getattr(self, handler_name)
        return handler(action, args)

    def _root(self) -> str:
        """Production by default, sandbox only when the account is configured for it."""
        root = os.getenv("LEEGALITY_BASE_URL", "").strip().lower().rstrip("/")
        if not root:
            return _BASE_URL
        parsed = urlsplit(root)
        if (
            parsed.scheme != "https"
            or parsed.path or parsed.query or parsed.fragment
            or parsed.username is not None or parsed.password is not None
            or parsed.hostname not in _ALLOWED_HOSTS
        ):
            raise IntegrationError(f"{self.key}: unsupported base URL")
        return root

    def _headers(self) -> dict:
        # v3 APIs authenticate with X-Auth-Token only; an Authorization bearer
        # header alongside it makes Leegality reject the request.
        return {"X-Auth-Token": self.secret("LEEGALITY_AUTH_TOKEN")}

    def _create_sign_request(self, action: str, args: _SignRequest) -> AdapterResult:
        body: dict = {
            "profileId": args.profile_id,
            "file": {"name": args.document_name, "file": args.document_base64},
            "invitees": [
                invitee.model_dump(exclude_none=True) for invitee in args.invitees
            ],
        }
        if args.irn is not None:
            body["irn"] = args.irn
        raw = self.json(self.call(
            "POST", "/api/v3.0/sign/request", base_url=self._root(),
            headers=self._headers(), json=body,
        ))
        if raw.get("status") != 1:
            raise IntegrationError(f"{self.key}: provider rejected the signing request")
        data = raw.get("data")
        document_id = data.get("documentId") if isinstance(data, dict) else None
        if not isinstance(document_id, str) or not re.fullmatch(_DOCUMENT_ID, document_id):
            raise IntegrationError(f"{self.key}: response did not confirm a document ID")
        return self.result(action, document_id, data)

    def _get_document_status(self, action: str, args: _DocumentLookup) -> AdapterResult:
        raw = self.json(self.call(
            "GET", "/api/v3.3/document/details", base_url=self._root(),
            headers=self._headers(), params={"documentId": args.document_id},
        ))
        return self.result(action, args.document_id, raw)


ADAPTER = LeegalityAdapter()
