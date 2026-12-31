"""Provider behaviour for the Digio eSign adapter.

``test_integrations_matrix.py`` proves the uniform contract. This module covers
what is specific to Digio: Basic authentication, the base64 PDF that has to be a
real PDF before it is sent, the signer list, and the document id the response
must carry.
"""
from __future__ import annotations

import base64
import json
from types import SimpleNamespace

import httpx
import pytest

from app.integrations.adapters import base as base_module
from app.integrations.adapters.base import IntegrationError
from app.integrations.adapters.digio import ADAPTER as DIGIO

_FAKE = "example-credential-only"
_PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
_SIGNERS = [{"identifier": "vendor@example.com", "name": "Vendor"}]


@pytest.fixture
def http(monkeypatch):
    state = SimpleNamespace(requests=[], replies=[])

    def handle(_transport, request):
        state.requests.append(request)
        reply = state.replies.pop(0) if state.replies else httpx.Response(200, json={})
        return reply(request) if callable(reply) else reply

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setattr(base_module, "sleep", lambda _seconds: None)
    for env in DIGIO.auth:
        monkeypatch.setenv(env, _FAKE)
    return state


def _request(**overrides):
    params = {
        "file_name": "vendor-agreement.pdf",
        "file_data": base64.b64encode(_PDF).decode(),
        "signers": _SIGNERS,
        "expire_in_days": 7,
    }
    params.update(overrides)
    return params


def test_digio_posts_the_pdf_with_basic_auth(http):
    http.replies = [httpx.Response(200, json={"id": "DID-1234567890"})]
    result = DIGIO.execute("digio_create_esign_request", _request())
    request = http.requests[0]
    assert request.url == "https://api.digio.in/v2/client/document/uploadpdf"
    assert request.headers["Authorization"].startswith("Basic ")
    body = json.loads(request.content)
    assert base64.b64decode(body["file_data"]) == _PDF
    assert body["file_name"] == "vendor-agreement.pdf"
    assert body["signers"] == [{"identifier": "vendor@example.com", "name": "Vendor"}]
    assert body["expire_in_days"] == 7
    assert result.reference == "DID-1234567890"


def test_digio_rejects_data_that_is_not_a_pdf(http):
    with pytest.raises(IntegrationError, match="^digio: file_data is not a PDF$"):
        DIGIO.execute("digio_create_esign_request",
                      _request(file_data=base64.b64encode(b"PK\x03\x04 not a pdf").decode()))
    assert http.requests == []


def test_digio_rejects_data_that_is_not_base64(http):
    with pytest.raises(IntegrationError, match="^digio: file_data is not valid base64$"):
        DIGIO.execute("digio_create_esign_request", _request(file_data="not base64 at all!"))
    assert http.requests == []


def test_digio_requires_at_least_one_signer(http):
    with pytest.raises(IntegrationError, match="^digio: invalid eSign request input$"):
        DIGIO.execute("digio_create_esign_request", _request(signers=[]))
    assert http.requests == []


def test_digio_refuses_a_response_without_a_document_id(http):
    http.replies = [httpx.Response(200, json={"agreement_status": "requested"})]
    with pytest.raises(IntegrationError, match="^digio: response did not confirm a signature request$"):
        DIGIO.execute("digio_create_esign_request", _request())


def test_the_smoke_check_exits_zero_and_skips_without_credentials(monkeypatch):
    """The operator script must report SKIP, not fail, on an unset connector."""
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    monkeypatch.delenv("DIGIO_CLIENT_ID", raising=False)
    monkeypatch.delenv("DIGIO_CLIENT_SECRET", raising=False)
    result = subprocess.run([sys.executable, str(root / "scripts" / "check_digio.py")],
                            cwd=root, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "SKIP digio:" in result.stdout, result.stdout
