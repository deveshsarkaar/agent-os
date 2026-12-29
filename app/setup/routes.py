"""One-time secure page that stores the Gemini key on the server.

Why it exists: the demo VPS needs GEMINI_API_KEY in .env, and a key must
never travel through chat or live in the public repo. The page is bound to
one random setup code; only its SHA-256 is stored here, so the code itself
cannot be recovered from the repository. After the first accepted key a
marker file locks the endpoint permanently.

GET  /setup?t=<code>        tiny Hinglish form, key only
POST /api/setup/gemini      {token, key}

The key is validated against Google before it is written, goes to .env with
0600 permissions, and is exported into this process so speech starts working
without a restart. Nothing here logs, echoes or returns the key.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

router = APIRouter(tags=["setup"])

SETUP_TOKEN_SHA256 = "89977df122280ee30430ebc8407fce00c00414caabe0d0bd8bd9ac5b0ef0a7b5"
_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = Path(os.getenv("AGENT_OS_ENV_FILE", str(_ROOT / ".env")))
MARKER = Path(os.getenv("AGENT_OS_SETUP_MARKER", str(_ROOT / ".setup_gemini_done")))
_MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"
_KEY_RE = re.compile(r"^[A-Za-z0-9_.\-]{20,200}$")
_FAILS: Dict[str, List[float]] = {}
_WINDOW = 600.0
_MAX_FAILS = 5


class SetupKeyIn(BaseModel):
    token: str
    key: str


def verify_gemini_key(key: str) -> bool:
    """True when Google accepts the key; never raises."""
    try:
        response = httpx.get(
            _MODELS_URL, headers={"x-goog-api-key": key}, timeout=15.0
        )
        return response.status_code == 200
    except Exception:  # noqa: BLE001 - a network hiccup is just a bad try
        return False


def write_env_key(key: str) -> None:
    """Replace GEMINI_API_KEY/GEMINI in .env, keep every other line."""
    ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = []
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            name = line.split("=", 1)[0].strip()
            if name in ("GEMINI_API_KEY", "GEMINI"):
                continue
            lines.append(line)
    lines.append("GEMINI_API_KEY=" + key)
    ENV_FILE.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    try:
        os.chmod(ENV_FILE, 0o600)
    except OSError:
        pass


def _too_many(ip: str) -> bool:
    now = time.time()
    recent = [t for t in _FAILS.get(ip, []) if now - t < _WINDOW]
    _FAILS[ip] = recent
    return len(recent) >= _MAX_FAILS


@router.post("/api/setup/gemini")
def setup_gemini(body: SetupKeyIn, request: Request) -> Dict[str, object]:
    if MARKER.exists():
        raise HTTPException(status_code=410, detail="Key pehle hi set ho chuki hai.")
    ip = request.client.host if request.client else "?"
    if _too_many(ip):
        raise HTTPException(status_code=429, detail="Bahut zyada tries. 10 minute baad.")
    given = hashlib.sha256(body.token.strip().encode("utf-8")).hexdigest()
    if not hmac.compare_digest(given, SETUP_TOKEN_SHA256):
        _FAILS.setdefault(ip, []).append(time.time())
        raise HTTPException(status_code=403, detail="Code galat hai.")
    key = body.key.strip()
    if not _KEY_RE.match(key):
        raise HTTPException(status_code=400, detail="Key ka format sahi nahi.")
    if not verify_gemini_key(key):
        raise HTTPException(status_code=400, detail="Google ne key accept nahi ki.")
    write_env_key(key)
    os.environ["GEMINI_API_KEY"] = key
    try:
        MARKER.write_text(datetime.now(timezone.utc).isoformat(), encoding="utf-8")
    except OSError:
        pass
    return {"ok": True, "live": True}


_PAGE = """<!doctype html><html lang="hi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Agent OS setup</title>
<style>
body{background:#0b1220;color:#e8eefc;font-family:system-ui,sans-serif;margin:0;
display:flex;min-height:100vh;align-items:center;justify-content:center}
form{background:#121c31;padding:26px 22px;border-radius:16px;max-width:420px;width:92%}
h1{font-size:19px;margin:0 0 6px}p{color:#9fb0cc;font-size:14px;line-height:1.5}
input{width:100%;padding:13px;border-radius:10px;border:1px solid #2a3a58;
background:#0b1220;color:#e8eefc;font-size:15px;margin:10px 0}
button{width:100%;padding:13px;border:0;border-radius:10px;background:#2e6bff;
color:#fff;font-size:15px;font-weight:600}
#msg{font-size:14px;margin-top:12px}
</style>
<form id="f">
<h1>Gemini key set karein</h1>
<p>Key sirf is server ke .env mein jaayegi, na chat mein na GitHub par.
Page key save hone ke baad khud band ho jaayega.</p>
<input id="k" type="password" placeholder="Gemini API key paste karein" autocomplete="off">
<button id="b" type="submit">Save karein</button>
<div id="msg"></div>
</form>
<script>
var token = new URLSearchParams(location.search).get("t") || "";
document.getElementById("f").addEventListener("submit", async function (e) {
  e.preventDefault();
  var b = document.getElementById("b"), m = document.getElementById("msg");
  b.disabled = true; b.textContent = "Check ho raha hai...";
  try {
    var r = await fetch("/api/setup/gemini", {method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({token: token, key: document.getElementById("k").value})});
    var d = await r.json();
    if (r.ok) {
      m.textContent = "Ho gaya. Awaaz ab chal rahi hai.";
      document.getElementById("k").value = "";
      setTimeout(function () { location.replace("/"); }, 2500);
    } else {
      m.textContent = d.detail || "Kuch galat hua.";
      b.disabled = false; b.textContent = "Dobara try karein";
    }
  } catch (err) {
    m.textContent = "Network error. Dobara try karein.";
    b.disabled = false; b.textContent = "Dobara try karein";
  }
});
</script>
</html>"""


@router.get("/setup", response_class=HTMLResponse)
def setup_page() -> HTMLResponse:
    if MARKER.exists():
        return HTMLResponse("<p style='font-family:system-ui;padding:24px'>"
                            "Key pehle hi set ho chuki hai. Kuch karne ki zarurat nahi.</p>")
    return HTMLResponse(_PAGE)
