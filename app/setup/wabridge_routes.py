"""One-time secure page that stores the WA Bridge (wabridge.com) keys.

The demo VPS needs WABRIDGE_APP_KEY, WABRIDGE_AUTH_KEY and WABRIDGE_DEVICE_ID
in .env so the WhatsApp connector can send through WA Bridge instead of Meta
Cloud. Bound to one random setup code; only its SHA-256 is stored here. A
marker file locks the endpoint after the first accepted save.

GET  /setup/wabridge?t=<code>       tiny Hinglish form
POST /api/setup/wabridge            {token, app_key, auth_key, device_id, template_id}

Nothing here logs, echoes or returns a key.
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

TOKEN_SHA256 = "64fde32660c7675542b6b6e3da09c736783e8ef7b6f73b33e88571ba914271cd"
_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = Path(os.getenv("AGENT_OS_ENV_FILE", str(_ROOT / ".env")))
MARKER = Path(os.getenv("AGENT_OS_SETUP_WABRIDGE_MARKER", str(_ROOT / ".setup_wabridge_done")))
_NAMES = ("WABRIDGE_APP_KEY", "WABRIDGE_AUTH_KEY", "WABRIDGE_DEVICE_ID", "WABRIDGE_TEMPLATE_ID")
_APP_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_AUTH_RE = re.compile(r"^[A-Za-z0-9]{16,128}$")
_DEV_RE = re.compile(r"^[A-Za-z0-9]{8,64}$")
_TPL_RE = re.compile(r"^[A-Za-z0-9_-]{0,64}$")
_FAILS: Dict[str, List[float]] = {}
_WINDOW = 600.0
_MAX_FAILS = 5


class WabridgeKeyIn(BaseModel):
    token: str
    app_key: str
    auth_key: str
    device_id: str
    template_id: str = ""


def write_env(values: Dict[str, str]) -> None:
    """Replace the WA Bridge lines in .env, keep every other line."""
    ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = []
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            name = line.split("=", 1)[0].strip()
            if name in _NAMES:
                continue
            lines.append(line)
    for name in _NAMES:
        if values.get(name):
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


@router.post("/api/setup/wabridge")
def setup_wabridge(body: WabridgeKeyIn, request: Request) -> Dict[str, object]:
    if MARKER.exists():
        raise HTTPException(status_code=410, detail="WA Bridge keys pehle hi set ho chuki hain.")
    ip = request.client.host if request.client else "?"
    if _too_many(ip):
        raise HTTPException(status_code=429, detail="Bahut zyada tries. 10 minute baad.")
    given = hashlib.sha256(body.token.strip().encode("utf-8")).hexdigest()
    if not hmac.compare_digest(given, TOKEN_SHA256):
        _FAILS.setdefault(ip, []).append(time.time())
        raise HTTPException(status_code=403, detail="Code galat hai.")
    app_key = body.app_key.strip()
    auth_key = body.auth_key.strip()
    device_id = body.device_id.strip()
    template_id = (body.template_id or "").strip()
    if not _APP_RE.match(app_key) or len(app_key) < 32:
        raise HTTPException(status_code=400, detail="App key ka format sahi nahi.")
    if not _AUTH_RE.match(auth_key):
        raise HTTPException(status_code=400, detail="Auth key ka format sahi nahi.")
    if not _DEV_RE.match(device_id):
        raise HTTPException(status_code=400, detail="Device ID ka format sahi nahi.")
    if not _TPL_RE.match(template_id):
        raise HTTPException(status_code=400, detail="Template ID ka format sahi nahi.")
    values = {"WABRIDGE_APP_KEY": app_key, "WABRIDGE_AUTH_KEY": auth_key,
              "WABRIDGE_DEVICE_ID": device_id, "WABRIDGE_TEMPLATE_ID": template_id}
    write_env(values)
    for name, value in values.items():
        if value:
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
form{background:#121c31;padding:26px 22px;border-radius:16px;max-width:440px;width:92%}
h1{font-size:19px;margin:0 0 6px}p{color:#9fb0cc;font-size:14px;line-height:1.5}
input{width:100%;padding:13px;border-radius:10px;border:1px solid #2a3a58;
background:#0b1220;color:#e8eefc;font-size:15px;margin:10px 0;box-sizing:border-box}
button{width:100%;padding:13px;border:0;border-radius:10px;background:#2e6bff;
color:#fff;font-size:15px;font-weight:600}
#msg{font-size:14px;margin-top:12px}
</style>
<form id="f">
<h1>WA Bridge keys set karein</h1>
<p>Ye seedha server ke .env mein jaayengi, na chat mein na GitHub par. Save ke baad page lock ho jaayega.</p>
<input id="a" placeholder="App Key" autocomplete="off">
<input id="b" type="password" placeholder="Auth Key" autocomplete="off">
<input id="c" placeholder="Device ID (Propvance IT Solutions)" autocomplete="off">
<input id="d" placeholder="Template ID (optional)" autocomplete="off">
<button id="s" type="submit">Save karein</button>
<div id="msg"></div>
</form>
<script>
var token = new URLSearchParams(location.search).get("t") || "";
document.getElementById("f").addEventListener("submit", async function (e) {
  e.preventDefault();
  var b = document.getElementById("s"), m = document.getElementById("msg");
  b.disabled = true; b.textContent = "Save ho raha hai...";
  try {
    var r = await fetch("/api/setup/wabridge", {method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({token: token, app_key: document.getElementById("a").value,
        auth_key: document.getElementById("b").value, device_id: document.getElementById("c").value,
        template_id: document.getElementById("d").value})});
    var d = await r.json();
    if (r.ok) {
      m.textContent = "Ho gaya. WhatsApp bridge jud gaya.";
      document.getElementById("b").value = "";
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


@router.get("/setup/wabridge", response_class=HTMLResponse)
def setup_wabridge_page() -> HTMLResponse:
    if MARKER.exists():
        return HTMLResponse("<p style='font-family:system-ui;padding:24px'>"
                            "WA Bridge keys pehle hi set ho chuki hain. Kuch karne ki zarurat nahi.</p>")
    return HTMLResponse(_PAGE)
