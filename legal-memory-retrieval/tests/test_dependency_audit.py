"""The dependency audit's licence classes and the production lock it reads (no network, no database)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("dependency_audit", Path(__file__).resolve().parents[1] / "scripts" / "dependency_audit.py")
audit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit)


@pytest.mark.parametrize("expr, cls, chosen", [
    ("MIT", "permissive", "MIT"),
    ("(MIT OR GPL-3.0-or-later)", "permissive", "MIT"),               # jszip: the permissive option is taken
    ("(MPL-2.0 OR Apache-2.0)", "permissive", "Apache-2.0"),
    ("LGPL-3.0-only", "weak-copyleft", "LGPL-3.0-only"),
    ("GPL-3.0-or-later", "strong-copyleft", "GPL-3.0-or-later"),
    ("AGPL-3.0-only", "strong-copyleft", "AGPL-3.0-only"),
    ("SSPL-1.0", "strong-copyleft", "SSPL-1.0"),
    ("Apache-2.0 AND BSD-2-Clause AND BSL-1.0", "permissive", "Apache-2.0 AND BSD-2-Clause AND BSL-1.0"),
    ("MIT AND GPL-2.0", "strong-copyleft", "MIT AND GPL-2.0"),       # AND: the strictest part counts
    ("", "unknown", ""),
    ("Custom licence, see file", "unknown", "Custom licence, see file"),
])
def test_licence_classes(expr, cls, chosen):
    assert audit.classify(expr) == (cls, chosen)


def test_the_production_lock_is_read_for_linux(tmp_path, monkeypatch):
    (tmp_path / "requirements.lock").write_text(
        "torch==2.14.0 ; sys_platform == 'darwin' \\\n    --hash=sha256:aa\n"
        "torch==2.14.0+cpu ; sys_platform != 'darwin' \\\n    --hash=sha256:bb\n"
        "Psycopg_Binary==3.3.6 \\\n    --hash=sha256:cc\n# a comment\n")
    monkeypatch.setattr(audit, "ROOT", tmp_path)
    assert audit.production_lock() == {"torch": "2.14.0+cpu", "psycopg-binary": "3.3.6"}


def test_licence_fields_prefer_the_expression_then_classifiers_then_text():
    assert audit._licence_from_fields("Apache-2.0 OR MIT", ["License :: OSI Approved :: BSD License"], "x") == "Apache-2.0 OR MIT"
    assert audit._licence_from_fields(None, ["License :: OSI Approved :: MIT License"], "") == "MIT"
    assert audit._licence_from_fields(None, [], "BSD 3-Clause License\n\nCopyright ...") == "BSD-3-Clause"
