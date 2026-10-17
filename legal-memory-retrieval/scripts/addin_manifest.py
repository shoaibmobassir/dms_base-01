#!/usr/bin/env python3
"""Write the Outlook add-in manifest for one Precentis host (plan 25, part C).

    python scripts/addin_manifest.py --host https://dms.firm.example > precentis-outlook.xml

The host must be the HTTPS address people use for Precentis: Outlook loads the task pane from it. For a local test,
https://localhost:<port> served with a trusted development certificate works with Outlook on the web's sideloading.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from urllib.parse import urlparse
from xml.dom import minidom

TEMPLATE = Path(__file__).resolve().parents[1] / "office-addins" / "outlook-manifest.template.xml"


def render(host: str) -> str:
    parts = urlparse(host)
    if parts.scheme != "https" or not parts.netloc or parts.path not in ("", "/"):
        raise SystemExit("--host must be an https:// origin with no path, e.g. https://dms.firm.example")
    xml = TEMPLATE.read_text(encoding="utf-8").replace("{{HOST}}", f"https://{parts.netloc}")
    minidom.parseString(xml.encode())  # fail here, not in the administrator's upload, if the result is not XML
    return xml


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", required=True)
    sys.stdout.write(render(ap.parse_args().host))


if __name__ == "__main__":
    main()
