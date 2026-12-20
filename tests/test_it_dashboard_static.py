"""Static contract for the Propvance IT company dashboard served at /."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def test_root_page_is_propvance_it_dashboard():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert "Propvance IT Solutions" in html
    assert "Calling Agents" not in html  # rendered from backend data
    assert "Agent OS" not in html
    assert "GharLeads" not in html
    assert "/it-company.js" in html and "/it-company.css" in html


def test_it_dashboard_assets_exist_and_assets_are_branded():
    for name in ("it-company.css", "it-company.js", "assets/propvance-logo.jpg", "assets/propvance-icon.png"):
        path = WEB / name
        assert path.exists() and path.stat().st_size > 500, name
    js = (WEB / "it-company.js").read_text(encoding="utf-8")
    assert "/api/company/overview" in js and "/api/bootstrap" in js
    assert "No leads yet" not in js


def test_old_dashboard_kept_as_classic():
    classic = (WEB / "classic.html").read_text(encoding="utf-8")
    assert "/app.js" in classic
