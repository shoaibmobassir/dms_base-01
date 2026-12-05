#!/usr/bin/env python3
"""Inventory of third-party packages and their licences (the dependency audit the clean-room protocol asks for).

Writes ``docs/legal/sbom.json`` (CycloneDX 1.5, components with licences) and ``docs/legal/DEPENDENCY_AUDIT.md``, and
exits non-zero when a shipped package carries a strong-copyleft or unknown licence that ``docs/legal/license_decisions.json``
does not record a decision for. Run it with the project's own Python, so the installed packages are the ones read:

    .venv/bin/python scripts/dependency_audit.py            # write both files, check
    .venv/bin/python scripts/dependency_audit.py --check    # check only (CI)

Python: every package in ``requirements.lock`` (what the production image installs), with the licence PyPI publishes
for that exact version; ``--offline`` reads the installed packages reachable from ``requirements.txt`` instead.
Frontend: every package in ``frontend/package-lock.json``; development-only packages are listed apart (not shipped).
Services (Firecrawl, LangSearch, CourtListener, the model providers) are not packages; their terms are listed by hand in
the report and need review on their own. This is an engineering inventory, not legal advice.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ONLINE = True  # read licences for the locked versions from PyPI; --offline reads the installed packages instead
LEGAL = ROOT / "docs" / "legal"

PERMISSIVE = ("MIT", "MIT-0", "MIT-CMU", "BSD-2-Clause", "BSD-3-Clause", "BSD", "Apache-2.0", "ISC", "PSF-2.0", "Python-2.0",
              "0BSD", "Unlicense", "CC0-1.0", "Zlib", "BlueOak-1.0.0", "CC-BY-4.0", "HPND", "OFL-1.1", "WTFPL", "X11",
              "BSL-1.0", "CNRI-Python")
WEAK = ("LGPL", "MPL", "EPL", "CDDL")
STRONG = ("AGPL", "SSPL", "EUPL", "GPL", "OSL", "CC-BY-SA", "CC-BY-NC")

# Trove classifier → SPDX id, for packages that only declare a classifier.
CLASSIFIERS = {
    "MIT License": "MIT", "BSD License": "BSD", "Apache Software License": "Apache-2.0", "ISC License (ISCL)": "ISC",
    "Python Software Foundation License": "PSF-2.0", "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "GNU Lesser General Public License v3 (LGPLv3)": "LGPL-3.0", "GNU Lesser General Public License v2 (LGPLv2)": "LGPL-2.0",
    "GNU Library or Lesser General Public License (LGPL)": "LGPL", "GNU General Public License v3 (GPLv3)": "GPL-3.0",
    "GNU General Public License v2 (GPLv2)": "GPL-2.0", "GNU Affero General Public License v3": "AGPL-3.0",
    "The Unlicense (Unlicense)": "Unlicense", "Historical Permission Notice and Disclaimer (HPND)": "HPND",
    "CMU License (MIT-CMU)": "MIT-CMU", "zlib/libpng License": "Zlib",
}
# Free-text License fields seen in the wild → SPDX id.
TEXT = [(r"\bapache\b.*2", "Apache-2.0"), (r"^mit\b|\bmit license\b|^mit$", "MIT"), (r"\bbsd[- ]3|new bsd|modified bsd", "BSD-3-Clause"),
        (r"\bbsd[- ]2|simplified bsd", "BSD-2-Clause"), (r"^bsd$|\bbsd license\b", "BSD"), (r"\bpsf\b|python software foundation", "PSF-2.0"),
        (r"\bisc\b", "ISC"), (r"mpl[- ]?2|mozilla public license 2", "MPL-2.0"), (r"\blgpl", "LGPL"),
        (r"\bagpl", "AGPL"), (r"\bgpl", "GPL"), (r"unlicense", "Unlicense"), (r"\bhpnd\b", "HPND")]


def classify(expr: str) -> tuple[str, str]:
    """(class, chosen licence). An "A OR B" expression takes its most permissive option; "A AND B" its strictest."""
    expr = (expr or "").strip()
    if not expr:
        return "unknown", ""
    rank = {"permissive": 0, "weak-copyleft": 1, "strong-copyleft": 2, "unknown": 3}

    def one(lic: str) -> str:
        lic = lic.strip("() ").strip()
        up = lic.upper()
        if any(up.startswith(s.upper()) for s in STRONG) and not up.startswith("LGPL"):
            return "strong-copyleft"
        if any(up.startswith(w) for w in WEAK):
            return "weak-copyleft"
        if any(up == p.upper() or up.startswith(p.upper() + "-") or up.startswith(p.upper() + " ") for p in PERMISSIVE):
            return "permissive"
        return "unknown"

    if re.search(r"\sOR\s", expr, re.I):
        options = [o.strip("() ") for o in re.split(r"\sOR\s", expr, flags=re.I)]
        best = min(options, key=lambda o: rank[one(o)])
        return one(best), best
    if re.search(r"\sAND\s", expr, re.I):
        parts = [o.strip("() ") for o in re.split(r"\sAND\s", expr, flags=re.I)]
        worst = max(parts, key=lambda o: rank[one(o)])
        return one(worst), expr
    return one(expr), expr


def python_licence(dist: metadata.Distribution) -> str:
    md = dist.metadata
    if md.get("License-Expression"):
        return md["License-Expression"]
    found = [CLASSIFIERS[c.split(" :: ")[-1]] for c in md.get_all("Classifier") or []
             if c.startswith("License ::") and c.split(" :: ")[-1] in CLASSIFIERS]
    if found:
        return " OR ".join(dict.fromkeys(found))
    text = (md.get("License") or "").strip()
    first = text.splitlines()[0].strip() if text else ""
    for pattern, spdx in TEXT:
        if first and re.search(pattern, first, re.I):
            return spdx
    return first[:80]


def _name(req: str) -> str:
    return re.split(r"[\s<>=!~;\[(]", req.strip(), maxsplit=1)[0].lower().replace("_", "-")


def _applies(req: str, extra: str | None = None) -> tuple[bool, bool]:
    """(installed on this machine, needed on some platform). Markers are evaluated: optional extras are skipped, and a
    package only for another platform (CUDA wheels on Linux, colorama on Windows) is kept apart, not counted missing."""
    from packaging.requirements import Requirement

    try:
        parsed = Requirement(req)
    except Exception:
        return True, True
    if parsed.marker is None:
        return True, True
    env = {"extra": extra or ""}
    if "extra" in str(parsed.marker) and not parsed.marker.evaluate(env):
        return False, False
    here = parsed.marker.evaluate(env)
    linux = parsed.marker.evaluate({**env, "sys_platform": "linux", "platform_system": "Linux", "platform_machine": "x86_64"})
    return here, here or linux


def _on_linux_image(marker: str) -> bool:
    from packaging.markers import InvalidMarker, Marker

    try:
        return Marker(marker).evaluate({"sys_platform": "linux", "platform_system": "Linux",
                                        "platform_machine": "x86_64", "python_version": "3.12",
                                        "python_full_version": "3.12.0", "implementation_name": "cpython",
                                        "platform_python_implementation": "CPython", "os_name": "posix"})
    except InvalidMarker:
        return True  # unreadable: count it as shipped, so it is audited


def production_lock() -> dict[str, str]:
    """``requirements.lock`` (what the production image installs, with hashes): name → version, for Linux."""
    path = ROOT / "requirements.lock"
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text().splitlines():
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s;\\]+)\s*(?:;\s*([^\\]+))?", line)
        if not m:
            continue
        marker = (m.group(3) or "").strip()
        if marker and not _on_linux_image(marker):
            continue  # only for another platform (a Mac build, colorama on Windows); the image is Linux
        out[m.group(1).lower().replace("_", "-")] = m.group(2)
    return out


def _licence_from_fields(expression: str | None, classifiers: list[str], text: str | None) -> str:
    if expression:
        return expression
    found = [CLASSIFIERS[c.split(" :: ")[-1]] for c in classifiers
             if c.startswith("License ::") and c.split(" :: ")[-1] in CLASSIFIERS]
    if found:
        return " OR ".join(dict.fromkeys(found))
    first = (text or "").strip().splitlines()[0].strip() if (text or "").strip() else ""
    for pattern, spdx in TEXT:
        if first and re.search(pattern, first, re.I):
            return spdx
    return first[:80]


def locked_packages(lock: dict[str, str]) -> list[dict]:
    """The production lock's packages, each with the licence PyPI publishes for that exact version (what ships)."""
    import httpx

    out = []
    with httpx.Client(timeout=20, follow_redirects=True) as client:
        for name, version in sorted(lock.items()):
            public = version.split("+")[0]  # torch 2.14.0+cpu is published as 2.14.0's metadata on PyPI
            row = {"name": name, "version": version, "lock_version": version, "licence": "", "source": "pypi"}
            try:
                info = client.get(f"https://pypi.org/pypi/{name}/{public}/json").raise_for_status().json()["info"]
                row["licence"] = _licence_from_fields(info.get("license_expression"), info.get("classifiers") or [],
                                                      info.get("license"))
            except (httpx.HTTPError, KeyError, ValueError):
                row["source"] = "unreadable"
            out.append(row)
    return out


def python_packages() -> list[dict]:
    lock = production_lock()
    if lock and ONLINE:
        return locked_packages(lock)
    roots = [_name(line) for line in (ROOT / "requirements.txt").read_text().splitlines()
             if line.strip() and not line.strip().startswith("#")]
    seen: dict[str, dict] = {}
    todo = list(roots)
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        platform_only = name.startswith("~")
        name = name.lstrip("~")
        if name in seen:
            continue
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            seen[name] = {"name": name, "version": None, "licence": "", "missing": not platform_only,
                          "platform_only": platform_only}
            continue
        seen[name] = {"name": dist.metadata["Name"], "version": dist.version, "licence": python_licence(dist),
                      "direct": name in roots}
        for req in dist.requires or []:
            here, anywhere = _applies(req)
            if here:
                todo.append(_name(req))
            elif anywhere:  # the Linux production image installs it (e.g. torch's CUDA libraries)
                todo.append("~" + _name(req))
    for key, row in list(seen.items()):
        row["lock_version"] = lock.get(key)
        if row.get("platform_only") and key not in lock:
            del seen[key]  # never installed in the production image (e.g. CUDA wheels: the image takes CPU torch)
    for key, version in lock.items():
        if key not in seen:  # pinned for production but not reachable from requirements.txt here
            try:
                dist = metadata.distribution(key)
                seen[key] = {"name": dist.metadata["Name"], "version": dist.version, "licence": python_licence(dist),
                             "lock_version": version}
            except metadata.PackageNotFoundError:
                seen[key] = {"name": key, "version": None, "licence": "", "missing": True, "lock_version": version}
    return sorted(seen.values(), key=lambda p: p["name"].lower())


def frontend_packages() -> list[dict]:
    lock = json.loads((ROOT / "frontend" / "package-lock.json").read_text())
    out = []
    for path, info in (lock.get("packages") or {}).items():
        if not path:
            continue
        name = path.split("node_modules/")[-1]
        optional = bool(info.get("optional") or info.get("devOptional"))
        out.append({"name": name, "version": info.get("version"), "licence": str(info.get("license") or ""),
                    "dev": bool(info.get("dev")), "optional": optional,
                    # an optional native binary for another platform (e.g. @napi-rs/canvas-linux-*) is never installed here
                    "platform_only": optional and not (ROOT / "frontend" / path).exists()})
    return sorted(out, key=lambda p: p["name"])


# Source built into the frontend from a git submodule rather than npm (name, folder under frontend/vendor, licence).
VENDORED = (("genoffice", "genoffice", "Apache-2.0"),)


def vendored_packages() -> list[dict]:
    """Submodules compiled into the frontend: the commit is the version. GenOffice's ee/ folder (another licence) is
    never imported (see frontend/vendor/GENOFFICE_PATCHES.md)."""
    import subprocess

    out = []
    for name, folder, licence in VENDORED:
        path = ROOT / "frontend" / "vendor" / folder
        try:
            commit = subprocess.run(["git", "-C", str(path), "rev-parse", "--short", "HEAD"], capture_output=True,
                                    text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            commit = None
        out.append({"name": name, "version": commit, "licence": licence, "dev": False, "optional": False,
                    "missing": not path.is_dir()})
    return out


def audit() -> dict:
    decisions = json.loads((LEGAL / "license_decisions.json").read_text()) if (LEGAL / "license_decisions.json").exists() else {}
    rows = [{"ecosystem": "pypi", **p} for p in python_packages()] + [{"ecosystem": "npm", **p} for p in frontend_packages()] \
        + [{"ecosystem": "vendored", **p} for p in vendored_packages()]
    for r in rows:
        r["class"], r["chosen"] = classify(r["licence"])
        r["shipped"] = not r.get("dev") and not r.get("platform_only") and not r.get("missing")
        r["decision"] = decisions.get(f"{r['ecosystem']}:{r['name']}")
    problems = [r for r in rows if r["shipped"] and r["class"] in ("strong-copyleft", "unknown") and not r["decision"]]
    missing = [r for r in rows if r.get("missing")]
    elsewhere = [r for r in rows if r.get("platform_only")]
    return {"rows": rows, "problems": problems + missing, "decisions": decisions, "missing": missing, "elsewhere": elsewhere}


def sbom(rows: list[dict]) -> dict:
    def purl(r):
        return f"pkg:{r['ecosystem']}/{r['name']}@{r['version']}" if r.get("version") else f"pkg:{r['ecosystem']}/{r['name']}"

    return {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
            "metadata": {"component": {"type": "application", "name": "precentis-legal-memory-retrieval"}},
            "components": [{"type": "library", "name": r["name"], "version": r.get("version") or "",
                            "purl": purl(r), "scope": "required" if r["shipped"] else "excluded",
                            "licenses": [{"expression": r["licence"]}] if r["licence"] else []} for r in rows]}


SERVICES = [
    ("Firecrawl (hosted API, or the firm's own unmodified service)", "AGPL-3.0 server; called over HTTP, no SDK or code in Precentis", "hosted terms and DPA; the deployed component, version and any modification"),
    ("LangSearch web search API", "proprietary service", "terms of service, data handling of queries"),
    ("CourtListener API (Free Law Project)", "service; opinions are public records", "API terms, rate limits, attribution"),
    ("Azure OpenAI / approved model providers", "proprietary services", "the firm's agreement, region and retention (ai_models)"),
    ("Microsoft Office.js (loaded from Microsoft's CDN at run time)", "Microsoft terms", "not bundled; add-in store / tenant terms"),
]


def report(res: dict) -> str:
    rows = res["rows"]
    shipped = [r for r in rows if r["shipped"]]
    count = lambda eco, cls: sum(1 for r in shipped if r["ecosystem"] == eco and r["class"] == cls)  # noqa: E731
    lines = [f"# Dependency audit — {date.today().isoformat()}", "",
             "Decisions a scan cannot make (infrastructure images, system programs, datasets, owner approvals) are in",
             "`DEPENDENCY_DECISIONS.md`. Third-party notices for shipping: `--notices` writes `THIRD_PARTY_NOTICES.txt`.", "",
             "Generated by `scripts/dependency_audit.py` (re-run it after any dependency change; `--check` in CI). An engineering",
             "inventory, not legal advice: licences come from package metadata, which can be wrong or incomplete.", "",
             "| | Python | Frontend (shipped) | Frontend (development only) | Frontend (other platforms, not installed) |",
             "|---|---|---|---|---|"]
    for cls in ("permissive", "weak-copyleft", "strong-copyleft", "unknown"):
        dev = sum(1 for r in rows if r["ecosystem"] == "npm" and r.get("dev") and r["class"] == cls)
        other = sum(1 for r in rows if r["ecosystem"] == "npm" and not r.get("dev") and r.get("platform_only") and r["class"] == cls)
        lines.append(f"| {cls} | {count('pypi', cls)} | {count('npm', cls)} | {dev} | {other} |")
    lines += ["", "## Needs a decision", ""]
    if res["problems"]:
        lines += ["Shipped packages with a strong-copyleft or unknown licence and no recorded decision:", "",
                  "| Package | Version | Licence (metadata) |", "|---|---|---|"]
        lines += [f"| {r['ecosystem']}:{r['name']} | {r.get('version') or 'not installed'} | {r['licence'] or '(none)'} |" for r in res["problems"]]
    else:
        lines.append("None: every shipped package is permissive or weak-copyleft, or has a recorded decision.")
    decided = [r for r in shipped if r["decision"]]
    if decided:
        lines += ["", "## Recorded decisions (`docs/legal/license_decisions.json`)", "", "| Package | Licence | Decision |", "|---|---|---|"]
        lines += [f"| {r['ecosystem']}:{r['name']} {r.get('version') or ''} | {r['licence']} | {r['decision']} |" for r in decided]
    weak = [r for r in shipped if r["class"] == "weak-copyleft"]
    if weak:
        lines += ["", "## Weak copyleft (shipped)", "", "Used unmodified as libraries; keep their notices and offer their source if modified.", "",
                  "| Package | Version | Licence |", "|---|---|---|"]
        lines += [f"| {r['ecosystem']}:{r['name']} | {r.get('version')} | {r['licence']} |" for r in weak]
    dual = [r for r in shipped if " OR " in r["licence"].upper()]
    if dual:
        lines += ["", "## Dual-licensed (the permissive option is taken)", "", "| Package | Expression | Taken |", "|---|---|---|"]
        lines += [f"| {r['ecosystem']}:{r['name']} | {r['licence']} | {r['chosen']} |" for r in dual]
    drift = [r for r in rows if r["ecosystem"] == "pypi" and r.get("version") and r.get("lock_version")
             and r["version"].split("+")[0] != r["lock_version"].split("+")[0]]
    if drift:
        lines += ["", "## Installed here at another version than the production lock", "",
                  "Licences can change between versions: the ones above were read from the installed version.", "",
                  "| Package | Installed | requirements.lock |", "|---|---|---|"]
        lines += [f"| {r['name']} | {r['version']} | {r['lock_version']} |" for r in drift]
    if res["missing"]:
        lines += ["", "## Pinned for production but not installed where the audit ran", "",
                  "Their licences could not be read here: run the audit inside the production image (or install them).", ""]
        lines += [f"- {r['name']} {r.get('lock_version') or ''}" for r in res["missing"]]
    if res["elsewhere"]:
        lines += ["", "## In the production image only (Linux)", "",
                  "Pinned in requirements.lock for Linux but not installed on the machine that ran the audit.", ""]
        lines += [f"- {r['name']}" for r in res["elsewhere"]]
    lines += ["", "## Services (not packages: review their terms separately)", "", "| Service | Licence / basis | To review |", "|---|---|---|"]
    lines += [f"| {a} | {b} | {c} |" for a, b, c in SERVICES]
    lines += ["", "## Not covered here", "",
              "- Container images and system packages (Postgres, Redis, LibreOffice, Tesseract): inventory them from the image build.",
              "- Model weights downloaded at run time (sentence-transformers, cross-encoder): check each model card's licence.",
              "- Bundled fonts and icons come in through npm packages above (e.g. `@fontsource/*`, OFL-1.1); their notices ship with them.",
              "- `THIRD_PARTY_NOTICES.txt` reads licence and NOTICE texts from the installed packages; packages not installed",
              "  where it ran have none. At release, generate it inside the production image and ship it with the product.",
              "- The full table of every package is in `docs/legal/sbom.json` (CycloneDX 1.5)."]
    return "\n".join(lines) + "\n"


LICENCE_FILES = re.compile(r"^(licen[cs]e|copying|notice)([.-].*)?$", re.I)


def _texts(folder: Path) -> tuple[str, str]:
    """(licence text, NOTICE text) found in a package folder."""
    licence, notice = "", ""
    if not folder.is_dir():
        return licence, notice
    for f in sorted(folder.iterdir()):
        if f.is_file() and LICENCE_FILES.match(f.name):
            try:
                text = f.read_text(errors="replace").strip()
            except OSError:
                continue
            if f.name.lower().startswith("notice"):
                notice = text
            elif not licence:
                licence = text
    return licence, notice


def notices(res: dict) -> str:
    """Third-party notices for what ships: every package with its licence, every NOTICE in full (Apache-2.0 requires
    them), and each distinct licence text once. Licence texts are read from the installed packages."""
    import hashlib

    blocks, texts = [], {}
    shipped = [r for r in res["rows"] if r["shipped"]]
    for r in shipped:
        if r["ecosystem"] == "npm":
            folder = ROOT / "frontend" / "node_modules" / r["name"]
        elif r["ecosystem"] == "vendored":
            folder = ROOT / "frontend" / "vendor" / r["name"]
        else:
            try:
                dist = metadata.distribution(r["name"])
                folder = Path(str(dist.locate_file(""))) / f"{dist.metadata['Name'].replace('-', '_')}-{dist.version}.dist-info"
                if not folder.is_dir():
                    folder = Path(str(dist._path))  # the dist-info folder itself
                licences = folder / "licenses"
                if licences.is_dir():
                    folder = licences
            except Exception:
                folder = Path("/nonexistent")
        licence, notice = _texts(folder)
        key = hashlib.sha256(licence.encode()).hexdigest()[:12] if licence else ""
        if licence:
            texts.setdefault(key, licence)
        blocks.append((r, key, notice))
    out = ["Third-party software in Precentis", "=" * 33, "",
           f"Generated {date.today().isoformat()} by scripts/dependency_audit.py --notices from the installed packages.", ""]
    for r, key, notice in blocks:
        out.append(f"{r['ecosystem']}:{r['name']} {r.get('version') or ''} — {r['licence'] or 'licence not stated'}"
                   + (f" (text [{key}])" if key else " (licence text not found in the package)"))
        if notice:
            out += ["", "  NOTICE:", *("    " + line for line in notice.splitlines()), ""]
    out += ["", "Licence texts", "=" * 13]
    for key, text in texts.items():
        out += ["", f"[{key}]", "-" * 14, text]
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="only check; write nothing")
    ap.add_argument("--notices", action="store_true", help="also write docs/legal/THIRD_PARTY_NOTICES.txt")
    ap.add_argument("--offline", action="store_true", help="read installed package metadata instead of PyPI's for the locked versions")
    a = ap.parse_args()
    global ONLINE
    ONLINE = not a.offline
    res = audit()
    if not a.check:
        (LEGAL / "sbom.json").write_text(json.dumps(sbom(res["rows"]), indent=1) + "\n")
        (LEGAL / "DEPENDENCY_AUDIT.md").write_text(report(res))
        if a.notices:
            (LEGAL / "THIRD_PARTY_NOTICES.txt").write_text(notices(res))
    for r in res["problems"]:
        what = "not installed" if r.get("missing") else "needs a decision"
        print(f"{what}: {r['ecosystem']}:{r['name']} {r.get('version') or ''} licence={r['licence'] or '(none)'}")
    print(f"{len(res['rows'])} packages; {len(res['problems'])} need a decision")
    return 1 if res["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
