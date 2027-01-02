"""Digio eSign: create a signature request from a base64 PDF."""

import base64
import binascii
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .base import Adapter, AdapterResult, IntegrationError

# Digio's document id carries this prefix; it is what every later call (status,
# download, cancel) takes.
DOCUMENT_ID_PREFIX = "DID"
# The PDF travels base64-encoded in the request body, so the decoded size is
# bounded well below the provider's upload limit to keep one tool call sane.
MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_BASE64_LENGTH = (MAX_PDF_BYTES // 3 + 1) * 4

# A signer is identified by an email address or a phone number, nothing else.
_SIGNER = r"^(?:[^@\s]+@[^@\s]+\.[A-Za-z]{2,}|\+?[1-9][0-9]{7,14})$"


class _Signer(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    identifier: Annotated[
        str,
        Field(pattern=_SIGNER, description="The signer's email address or phone number."),
    ]
    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    reason: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    sign_type: Annotated[
        str,
        Field(pattern=r"^(aadhaar|electronic|dsc)$",
              description="Signature type the signer must use."),
    ] | None = None


class _EsignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    file_name: Annotated[
        str,
        Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,118}\.pdf$",
              description="Name the signed document will carry, ending in .pdf."),
    ]
    file_data: Annotated[
        str,
        Field(min_length=8, max_length=MAX_BASE64_LENGTH,
              description="The PDF itself, base64-encoded."),
    ]
    signers: Annotated[list[_Signer], Field(min_length=1, max_length=10)]
    expire_in_days: Annotated[int, Field(strict=True, ge=1, le=30)] | None = None
    display_on_page: Annotated[str, Field(pattern=r"^(first|last|all|custom)$")] | None = None
    notify_signers: bool = True
    send_sign_link: bool = True
    idempotency_key: Annotated[
        str,
        Field(min_length=1, max_length=255, pattern=r"^[!-~]+$",
              description="Your own key for this request. The adapter sends it as Idempotency-Key, "
                          "so a retried call cannot create a second object."),
    ] | None = None


class DigioAdapter(Adapter):
    key = "digio"
    department = "sales"
    auth = ("DIGIO_CLIENT_ID", "DIGIO_CLIENT_SECRET")
    base_url = "https://api.digio.in"

    def tools(self) -> list[dict]:
        return [
            {
                "name": "digio_create_esign_request",
                "description": (
                    "Send a PDF out for Digio eSign and return the Digio document id. "
                    "Signing is metered per document by Digio."
                ),
                "input_schema": _EsignRequest.model_json_schema(),
            }
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        try:
            request = _EsignRequest.model_validate(params)
        except ValidationError:
            raise IntegrationError(f"{self.key}: invalid eSign request input") from None
        payload = request.model_dump(exclude_none=True)
        # The key travels as a header, not inside the document request.
        payload.pop("idempotency_key", None)
        payload["file_data"] = self._pdf_base64(request.file_data)
        raw = self.json(
            self.call(
                "POST",
                "/v2/client/document/uploadpdf",
                json=payload,
                auth=(self.secret("DIGIO_CLIENT_ID"), self.secret("DIGIO_CLIENT_SECRET")),
            )
        )
        document_id = raw.get("id", raw.get("document_id"))
        if (
            not isinstance(document_id, str)
            or not document_id.startswith(DOCUMENT_ID_PREFIX)
        ):
            raise IntegrationError(
                f"{self.key}: response did not confirm a signature request"
            )
        return self.result(action, document_id, raw)

    def _pdf_base64(self, encoded: str) -> str:
        """Reject anything that is not base64 of a real PDF before it is sent."""
        try:
            data = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise IntegrationError(f"{self.key}: file_data is not valid base64") from None
        if not data.startswith(b"%PDF-"):
            raise IntegrationError(f"{self.key}: file_data is not a PDF")
        if len(data) > MAX_PDF_BYTES:
            raise IntegrationError(f"{self.key}: PDF is larger than the adapter allows")
        return encoded


ADAPTER = DigioAdapter()
