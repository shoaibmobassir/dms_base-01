#!/usr/bin/env python3
"""Write the Word pane's manifest for one deployment (plan 38, phase 6.5).

Office loads the pane from the addresses in the manifest, so they must be this server's (https). Give the file to the
firm's Microsoft 365 administrator (Integrated apps -> Upload custom app), or sideload it to try it:
- Word on the web: Insert -> Add-ins -> My add-ins -> Upload my add-in;
- Word for Mac: copy it into ~/Library/Containers/com.microsoft.Word/Data/Documents/wef/ and restart Word;
- Word for Windows: a shared-folder catalog (Trust Center -> Trusted Add-in Catalogs).

    python scripts/word_manifest.py --base-url https://dms.firm.example --out word-pane.xml

The pane is part of the Assistant (FEATURE_ASSISTANT); switch it on for the deployment first.
"""
from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

# A fixed id per deployment address, so writing it again updates the same add-in rather than adding another.
# (Not the plan 25 add-in's namespace: this is a different add-in and must not replace it where both are installed.)
NAMESPACE = uuid.UUID("0b6f0f1e-4d0a-4f7b-9a59-2b8c8f8d3a27")


def manifest(base: str, name: str) -> str:
    app_id = uuid.uuid5(NAMESPACE, base)
    e = lambda v: escape(v, {'"': "&quot;"})  # noqa: E731
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<OfficeApp xmlns="http://schemas.microsoft.com/office/appforoffice/1.1"
           xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
           xsi:type="TaskPaneApp">
  <Id>{app_id}</Id>
  <Version>1.0.0.0</Version>
  <ProviderName>{e(name)}</ProviderName>
  <DefaultLocale>en-US</DefaultLocale>
  <DisplayName DefaultValue="{e(name)}"/>
  <Description DefaultValue="Ask about this document and the firm's records, get changes as tracked revisions, and save it back to the right matter."/>
  <IconUrl DefaultValue="{e(base)}/ui/addin/icon-32.png"/>
  <HighResolutionIconUrl DefaultValue="{e(base)}/ui/addin/icon-64.png"/>
  <SupportUrl DefaultValue="{e(base)}/ui/"/>
  <AppDomains>
    <AppDomain>{e(base)}</AppDomain>
  </AppDomains>
  <Hosts>
    <Host Name="Document"/>
  </Hosts>
  <Requirements>
    <Sets DefaultMinVersion="1.3">
      <Set Name="WordApi" MinVersion="1.3"/>
    </Sets>
  </Requirements>
  <DefaultSettings>
    <SourceLocation DefaultValue="{e(base)}/ui/addin/word.html"/>
  </DefaultSettings>
  <Permissions>ReadWriteDocument</Permissions>
</OfficeApp>
"""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base-url", required=True, help="this server's public address, e.g. https://dms.firm.example")
    ap.add_argument("--name", default="Precentis")
    ap.add_argument("--out", default="word-pane.xml")
    a = ap.parse_args()
    parts = urlsplit(a.base_url.rstrip("/"))
    if parts.scheme != "https":
        sys.exit("Office loads add-ins over https only; give the https address")
    if parts.path not in ("", "/") or parts.query:
        sys.exit("give the server's address only, without a path")
    base = f"{parts.scheme}://{parts.netloc}"
    Path(a.out).write_text(manifest(base, a.name), encoding="utf-8")
    print(f"wrote {a.out} for {base}")


if __name__ == "__main__":
    main()
