"""One-time secure page that stores the LiveKit credentials on the server.

The demo VPS needs LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET in
.env so the voice channel can mint tokens. The page is bound to one random
setup code; only its SHA-256 is stored here. After the first accepted save a
marker file locks the endpoint permanently.

GET  /setup/livekit?t=<code>        tiny Hinglish form
POST /api/setup/livekit             {token, url, api_key, api_secret}

Values are format-checked before they are written to .env (0600) and
exported into this process, so voice starts working without a restart.
Nothing here logs, echoes or returns the secret.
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

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

router = APIRouter(tags=["setup"])

TOKEN_SHA256 = "1b2f7065b151f1fd9f5386aedbce8e6bb99963a8c0d3595257c41d5b1d4e78ae"
_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = Path(os.getenv("AGENT_OS_ENV_FILE", str(_ROOT / ".env")))
MARKER = Path(os.getenv("AGENT_OS_SETUP_LIVEKIT_MARKER", str(_ROOT / ".setup_livekit_done")))
_NAMES = ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")
_URL_RE = re.compile(r"^wss://[a-z0-9](?:[a-z0-9-]{0,60}[a-z0-9])?\.livekit\.cloud$")
_KEY_RE = re.compile(r"^API[A-Za-z0-9]{8,60}$")
_SECRET_RE = re.compile(r"^[A-Za-z0-9_+/=-]{20,200}$")
_FAILS: Dict[str, List[float]] = {}
_WINDOW = 600.0
_MAX_FAILS = 5


class LivekitKeyIn(BaseModel):
    token: str
    url: str
    api_key: str
    api_secret: str


def write_env(values: Dict[str, str]) -> None:
    """Replace the LiveKit lines in .env, keep every other line."""
    ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = []
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            name = line.split("=", 1)[0].strip()
            if name in _NAMES:
                continue
            lines.append(line)
    for name in _NAMES:
        lines.append(name + "=" + values[name])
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


@router.post("/api/setup/livekit")
def setup_livekit(body: LivekitKeyIn, request: Request) -> Dict[str, object]:
    if MARKER.exists():
        raise HTTPException(status_code=410, detail="LiveKit keys pehle hi set ho chuki hain.")
    ip = request.client.host if request.client else "?"
    if _too_many(ip):
        raise HTTPException(status_code=429, detail="Bahut zyada tries. 10 minute baad.")
    given = hashlib.sha256(body.token.strip().encode("utf-8")).hexdigest()
    if not hmac.compare_digest(given, TOKEN_SHA256):
        _FAILS.setdefault(ip, []).append(time.time())
        raise HTTPException(status_code=403, detail="Code galat hai.")
    url = body.url.strip().rstrip("/")
    if url.startswith("https://"):
        url = "wss://" + url[len("https://"):]
    key = body.api_key.strip()
    secret = body.api_secret.strip()
    if not _URL_RE.match(url):
        raise HTTPException(status_code=400, detail="URL wss://<project>.livekit.cloud jaisa hona chahiye.")
    if not _KEY_RE.match(key):
        raise HTTPException(status_code=400, detail="API key ka format sahi nahi.")
    if not _SECRET_RE.match(secret):
        raise HTTPException(status_code=400, detail="API secret ka format sahi nahi.")
    values = {"LIVEKIT_URL": url, "LIVEKIT_API_KEY": key, "LIVEKIT_API_SECRET": secret}
    write_env(values)
    for name, value in values.items():
        os.environ[name] = value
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
<h1>LiveKit keys set karein</h1>
<p>Ye seedha server ke .env mein jaayengi, na chat mein na GitHub par. Save ke baad page lock ho jaayega.</p>
<input id="u" placeholder="wss://softwarehub-xxxx.livekit.cloud" autocomplete="off">
<input id="k" placeholder="API key" autocomplete="off">
<input id="s" type="password" placeholder="API secret" autocomplete="off">
<button id="b" type="submit">Save karein</button>
<div id="msg"></div>
</form>
<script>
var token = new URLSearchParams(location.search).get("t") || "";
document.getElementById("f").addEventListener("submit", async function (e) {
  e.preventDefault();
  var b = document.getElementById("b"), m = document.getElementById("msg");
  b.disabled = true; b.textContent = "Save ho raha hai...";
  try {
    var r = await fetch("/api/setup/livekit", {method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({token: token, url: document.getElementById("u").value,
        api_key: document.getElementById("k").value, api_secret: document.getElementById("s").value})});
    var d = await r.json();
    if (r.ok) {
      m.textContent = "Ho gaya. Voice channel chalu hai.";
      document.getElementById("s").value = "";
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


@router.get("/setup/livekit", response_class=HTMLResponse)
def setup_livekit_page() -> HTMLResponse:
    if MARKER.exists():
        return HTMLResponse("<p style='font-family:system-ui;padding:24px'>"
                            "LiveKit keys pehle hi set ho chuki hain. Kuch karne ki zarurat nahi.</p>")
    return HTMLResponse(_PAGE)
