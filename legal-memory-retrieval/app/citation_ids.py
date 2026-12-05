"""Recognize evidence identifiers. Authorization is a separate allowlist check."""
import re

DOC_ID = r"DOC-(?:[0-9A-F]{3,}|(?=[A-Z0-9_-]*\d)[A-Z0-9]+(?:[-_][A-Z0-9]+)*)"
EVIDENCE_ID = rf"(?:{DOC_ID}|MTR-(?:\d{{4}}-\d+|[A-Z]+(?:-[A-Z]+)*-\d+)|MEM-\d+)"
EVIDENCE_ID_RE = re.compile(rf"(?<![\w-]){EVIDENCE_ID}(?![\w-])", re.I)
