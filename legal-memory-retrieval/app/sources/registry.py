"""Where a document came from, and what it takes to bring more from there (plan 32, phase 3).

Every document carries a ``source_kind`` (and, for an outside system, ``source_system`` and ``source_ref``). The
kinds are listed here, in one place, so that adding email, iManage or NetDocuments is an addition to this table, an
extractor or connector behind it and, for email, a second branch of the ``context_items`` view. The search, the
context API and the permission checks read ``context_items`` and never need to know which system a row came from.

A planned kind is listed so the rest of the product can name it (the API answers "email: planned") but nothing can be
filed under it yet: ``require_live`` refuses it with a message that says so.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

# The values stored in documents.source_kind.
UPLOAD = "upload"          # a person added the file (upload, editor, new version, copy)
CORPUS = "corpus"          # bulk-ingested from a folder by the command line
CONNECTOR = "connector"    # synced from an outside document system
EMAIL = "email"            # planned: a message filed from a mailbox
IMANAGE = "imanage"        # planned
NETDOCUMENTS = "netdocuments"  # planned

LIVE, PLANNED = "live", "planned"
# Who decides who may read the item.
OWN_ACL = "own"            # this system's matter team, grants and walls
MIRRORED = "mirrored"      # the outside system's permissions, mirrored in and then narrowed by ours


@dataclass(frozen=True)
class SourceKind:
    kind: str
    label: str
    status: str
    permission_model: str
    systems: tuple[str, ...] = ()
    #: Builds the connector for a connection record; None when files arrive some other way.
    connector: Callable[..., object] | None = None

    @property
    def live(self) -> bool:
        return self.status == LIVE

    def describe(self) -> dict:
        return {"kind": self.kind, "label": self.label, "status": self.status, "permission_model": self.permission_model,
                "systems": list(self.systems)}


class SourceNotAvailable(Exception):
    def __init__(self, kind: str, detail: str):
        super().__init__(detail)
        self.kind = kind
        self.detail = detail


def _connector_for(connection):  # resolved late: the factory imports models that import nothing from here
    from app.sources.factory import get_connector

    return get_connector(connection)


_KINDS: dict[str, SourceKind] = {}


def register(kind: SourceKind) -> SourceKind:
    """Add a source kind. A later registration of the same kind replaces the earlier one (a planned kind going live)."""
    _KINDS[kind.kind] = kind
    return kind


def get(kind: str) -> SourceKind | None:
    return _KINDS.get(kind)


def all_kinds() -> list[SourceKind]:
    return list(_KINDS.values())


def require_live(kind: str) -> SourceKind:
    found = _KINDS.get(kind)
    if found is None:
        raise SourceNotAvailable(kind, f"Unknown source kind: {kind}")
    if not found.live:
        raise SourceNotAvailable(kind, f"{found.label} is not available yet")
    return found


def kind_for_system(system: str | None) -> str:
    """The source kind of a document that came from this outside system ('google_drive' -> 'connector')."""
    for k in _KINDS.values():
        if system and system in k.systems:
            return k.kind
    return CONNECTOR if system else UPLOAD


register(SourceKind(UPLOAD, "Uploaded or written here", LIVE, OWN_ACL))
register(SourceKind(CORPUS, "Bulk-ingested folder", LIVE, OWN_ACL))
register(SourceKind(CONNECTOR, "Synced from a document system", LIVE, MIRRORED,
                    systems=("fake", "google_drive", "microsoft_graph"), connector=_connector_for))
register(SourceKind(EMAIL, "Email", PLANNED, OWN_ACL))
register(SourceKind(IMANAGE, "iManage", PLANNED, MIRRORED, systems=("imanage",)))
register(SourceKind(NETDOCUMENTS, "NetDocuments", PLANNED, MIRRORED, systems=("netdocuments",)))
