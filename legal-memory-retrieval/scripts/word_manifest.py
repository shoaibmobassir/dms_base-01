#!/usr/bin/env python3
"""Write the Word add-in manifest for one deployment, and the icons it points to.

Office loads the add-in from the addresses in the manifest, so they must be this server's. Run once per
deployment and give the manifest to the firm's Microsoft 365 administrator (Integrated apps -> Upload custom app).

    python scripts/word_manifest.py --base-url https://dms.northgate.example --out word-addin/manifest.xml

The add-in's API is part of the assistant (FEATURE_ASSISTANT); switch it on for the deployment first.
"""
from __future__ import annotations

import argparse
import struct
import sys
import uuid
import zlib
from pathlib import Path
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
# Icons are source files of the SPA build (frontend/public is copied into static/ by every build, the image's
# included); static/ gets a copy too, so a server running from a checkout serves them without a rebuild.
ICON_DIRS = (ROOT / "frontend" / "public", ROOT / "static")
# A fixed id per deployment address, so re-running the script updates the same add-in rather than adding another.
NAMESPACE = uuid.UUID("6f3b2c64-6a0e-4a4c-9d5e-3f0f6f0a1c11")

# The letter P on a 7x9 grid; scaled up and centred on the firm's colour.
GLYPH = ["11111..", "11..11.", "11...11", "11...11", "11..11.", "11111..", "11.....", "11.....", "11....."]
WINE, WHITE = (122, 31, 54), (255, 255, 255)


def png(size: int) -> bytes:
    cell = max(1, size // 12)
    gw, gh = 7 * cell, 9 * cell
    ox, oy = (size - gw) // 2, (size - gh) // 2
    rows = []
    for y in range(size):
        row = bytearray([0])  # filter: none
        for x in range(size):
            gx, gy = (x - ox) // cell, (y - oy) // cell
            on = 0 <= gx < 7 and 0 <= gy < 9 and x >= ox and y >= oy and GLYPH[gy][gx] == "1"
            row += bytes(WHITE if on else WINE)
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b"")


def manifest(base: str, name: str) -> str:
    app_id = uuid.uuid5(NAMESPACE, base)
    e = lambda v: escape(v, {'"': "&quot;"})  # noqa: E731
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<OfficeApp xmlns="http://schemas.microsoft.com/office/appforoffice/1.1"
           xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
           xsi:type="TaskPaneApp">
  <Id>{app_id}</Id>
  <Version>1.1.0.0</Version>
  <ProviderName>{e(name)}</ProviderName>
  <DefaultLocale>en-US</DefaultLocale>
  <DisplayName DefaultValue="{e(name)} for Word"/>
  <Description DefaultValue="Check a clause against the firm's precedents, draft from firm knowledge and search the firm's documents, with exactly the access you have in {e(name)}."/>
  <IconUrl DefaultValue="{e(base)}/ui/word-icon-32.png"/>
  <HighResolutionIconUrl DefaultValue="{e(base)}/ui/word-icon-64.png"/>
  <SupportUrl DefaultValue="{e(base)}/ui/"/>
  <AppDomains>
    <AppDomain>{e(base)}</AppDomain>
  </AppDomains>
  <Hosts>
    <Host Name="Document"/>
  </Hosts>
  <DefaultSettings>
    <SourceLocation DefaultValue="{e(base)}/ui/word-taskpane.html"/>
  </DefaultSettings>
  <Permissions>ReadWriteDocument</Permissions>
</OfficeApp>
"""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base-url", required=True, help="this server's public address, e.g. https://dms.firm.example")
    ap.add_argument("--name", default="Precentis")
    ap.add_argument("--out", default=str(ROOT.parent / "word-addin" / "manifest.xml"))
    a = ap.parse_args()
    parts = urlsplit(a.base_url.rstrip("/"))
    local = parts.hostname in ("localhost", "127.0.0.1")
    if parts.scheme != "https" and not local:
        sys.exit("Office loads add-ins over https only; give the https address")
    if parts.path not in ("", "/") or parts.query:
        sys.exit("give the server's address only, without a path")
    base = f"{parts.scheme}://{parts.netloc}"
    for size in (32, 64, 80):
        for folder in ICON_DIRS:
            if folder.is_dir():
                (folder / f"word-icon-{size}.png").write_bytes(png(size))
    Path(a.out).write_text(manifest(base, a.name), encoding="utf-8")
    print(f"wrote {a.out} and the word-icon-{{32,64,80}}.png icons for {base}")


if __name__ == "__main__":
    main()
