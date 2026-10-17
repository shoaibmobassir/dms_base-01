"""The Word add-in's pages and manifest (plan 25): sign-in through a dialog, a bearer token, this server's addresses."""
from __future__ import annotations

import subprocess
import sys
import xml.dom.minidom
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_sign_in_dialog_is_served_with_its_own_policy(client):
    r = client.get("/ui/word-signin.html")
    assert r.status_code == 200 and "/api/auth/handoff/ticket" in r.text
    csp = r.headers["content-security-policy"]
    assert "https://appsforoffice.microsoft.com" in csp and "frame-ancestors 'none'" in csp and "'sha256-" in csp


def test_the_task_pane_sends_its_token_and_never_the_browser_cookie(client):
    r = client.get("/ui/word-taskpane.html")
    assert r.status_code == 200
    html = r.text
    assert "Authorization" in html and "Bearer" in html and "credentials: 'omit'" in html
    assert "displayDialogAsync" in html and "word-signin.html" in html
    assert "/api/auth/handoff/exchange" in html and "/api/addin/me" in html and "/api/word/search" in html
    assert "/api/retrieval" not in html and "/api/people/me" not in html  # an add-in session reaches add-in routes only
    assert "FirmOS" not in html
    assert "frame-ancestors 'self' https://*.office.com" in r.headers["content-security-policy"]


def test_the_manifest_names_this_server_and_refuses_plain_http(tmp_path):
    out = tmp_path / "manifest.xml"
    ok = subprocess.run([sys.executable, "scripts/word_manifest.py", "--base-url", "https://dms.example.org", "--out", str(out)],
                        cwd=ROOT, capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    doc = xml.dom.minidom.parse(str(out))
    source = doc.getElementsByTagName("SourceLocation")[0].getAttribute("DefaultValue")
    assert source == "https://dms.example.org/ui/word-taskpane.html"
    assert doc.getElementsByTagName("IconUrl")[0].getAttribute("DefaultValue").endswith("/ui/word-icon-32.png")
    again = tmp_path / "again.xml"
    subprocess.run([sys.executable, "scripts/word_manifest.py", "--base-url", "https://dms.example.org", "--out", str(again)], cwd=ROOT, check=True)
    assert again.read_text() == out.read_text()  # same address, same add-in id
    bad = subprocess.run([sys.executable, "scripts/word_manifest.py", "--base-url", "http://dms.example.org", "--out", str(tmp_path / "x.xml")],
                         cwd=ROOT, capture_output=True, text=True)
    assert bad.returncode != 0 and "https" in bad.stderr
    for size in (32, 64, 80):
        assert (ROOT / "static" / f"word-icon-{size}.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
