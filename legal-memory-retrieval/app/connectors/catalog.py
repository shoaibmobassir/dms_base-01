"""Every outside system the firm asked about, and what Precentis can do with it today (plan 26).

``use`` says how honest the entry is:

- ``mail``      mailbox sync into matters (plan 25): Outlook and Gmail.
- ``browse``    sign in once, browse folders, bring chosen files into a matter.
- ``by_id``     sign in once, bring a file in by its id or link (the system's folder API is not wired yet).
- ``soon``      Nango can do the sign-in, but nothing in Precentis reads from the system yet.
- ``elsewhere`` Nango has no integration for it. The route is the vendor's own API key or MCP server, not Nango.

Nothing here is a claim about a live tenant: an entry with ``browse`` is built and tested against a fake Nango, and the
catalogue says so (``verified``) until someone has used it on a real account.
"""
from __future__ import annotations

from dataclasses import dataclass

CATEGORIES = [
    ("mail", "Email"),
    ("dms", "Document management"),
    ("rooms", "Data rooms and file storage"),
    ("contracts", "Contract lifecycle and signing"),
    ("practice", "Practice management"),
    ("research", "Research and e-discovery"),
    ("other", "Other legal technology"),
]


@dataclass(frozen=True)
class Entry:
    key: str
    label: str
    category: str
    use: str                         # mail | browse | by_id | soon | elsewhere
    nango_provider: str | None = None
    blurb: str = ""
    scopes: str = ""                 # what to ask for when registering the firm's OAuth app
    needs: tuple[str, ...] = ()      # what the person is asked for when connecting (Nango's Connect UI shows the form)
    verified: bool = False           # used against a real account
    route: str = ""                  # for ``elsewhere``: how it would be connected instead


ENTRIES: tuple[Entry, ...] = (
    Entry("outlook", "Outlook (Microsoft 365)", "mail", "mail", "microsoft",
          "Link an Outlook folder to a matter and every message that lands there is filed, with its attachments.",
          scopes="offline_access User.Read Mail.ReadWrite"),
    Entry("gmail", "Gmail (Google Workspace)", "mail", "mail", "google-mail",
          "Link a Gmail label to a matter and every message that gets it is filed, with its attachments.",
          scopes="https://www.googleapis.com/auth/gmail.modify"),

    Entry("imanage", "iManage Work", "dms", "browse", "imanage",
          "Browse workspaces and folders and bring documents into a matter.", needs=("your iManage server address",)),
    Entry("netdocuments", "NetDocuments", "dms", "by_id", "netdocuments",
          "Bring a document in by its NetDocuments id or link.", scopes="read", needs=("your NetDocuments data centre",)),
    Entry("sharepoint", "SharePoint and OneDrive", "dms", "browse", "sharepoint-online",
          "Browse sites, document libraries and your OneDrive, and bring files into a matter.",
          scopes="offline_access User.Read Sites.Read.All Files.Read.All"),
    Entry("egnyte", "Egnyte", "dms", "browse", "egnyte", "Browse Egnyte folders and bring files into a matter.",
          scopes="Egnyte.filesystem", needs=("your Egnyte subdomain",)),
    Entry("highq", "HighQ", "dms", "soon", "highq", "Sign-in works through Nango; reading sites and files is the next step.",
          needs=("your HighQ address",)),

    Entry("box", "Box", "rooms", "browse", "box", "Browse Box folders (deal rooms included) and bring files into a matter."),
    Entry("googledrive", "Google Drive", "rooms", "browse", "google-drive",
          "Browse My Drive and shared drives; Google Docs, Sheets and Slides come in as Word, Excel and PowerPoint.",
          scopes="https://www.googleapis.com/auth/drive.readonly"),
    Entry("dropbox", "Dropbox", "rooms", "browse", "dropbox", "Browse Dropbox folders and bring files into a matter.",
          scopes="account_info.read files.metadata.read files.content.read"),

    Entry("docusign", "DocuSign", "contracts", "soon", "docusign", "Signed envelopes into a matter; sign-in works, reading is next."),
    Entry("ironclad", "Ironclad", "contracts", "soon", "ironclad", "Contract records into a matter; sign-in works, reading is next.",
          needs=("your Ironclad subdomain",)),
    Entry("agiloft", "Agiloft", "contracts", "soon", "agiloft", "Sign-in works; reading is next.", needs=("your Agiloft address",)),
    Entry("pandadoc", "PandaDoc", "contracts", "soon", "pandadoc", "Sign-in works; reading is next."),
    Entry("clio", "Clio", "practice", "soon", "clio", "Matters and contacts from Clio; sign-in works, reading is next.",
          needs=("your Clio region",)),

    Entry("courtlistener", "CourtListener", "research", "elsewhere", None, "Free public court records.",
          route="The CourtListener REST API with the firm's token."),
    Entry("westlaw", "Thomson Reuters CoCounsel / Westlaw / Practical Law", "research", "elsewhere", None,
          "Research with citations from the firm's subscription.", route="Thomson Reuters' own MCP server and the firm's licence."),
    Entry("lexisnexis", "LexisNexis", "research", "elsewhere", None, "Research from the firm's subscription.",
          route="LexisNexis' API under the firm's licence."),
    Entry("trellis", "Trellis", "research", "elsewhere", None, "State court dockets.", route="Trellis' API key."),
    Entry("midpage", "Midpage", "research", "elsewhere", None, "Case law research.", route="Midpage's API key."),
    Entry("legaldatahunter", "Legal Data Hunter", "research", "elsewhere", None, "Legal data search.", route="The vendor's API key."),
    Entry("relativity", "Relativity", "research", "elsewhere", None, "E-discovery review sets.", route="Relativity's REST API, with a service account."),
    Entry("everlaw", "Everlaw", "research", "elsewhere", None, "E-discovery productions and tagged sets.", route="Everlaw's API key or MCP server."),
    Entry("consilio", "Consilio", "research", "elsewhere", None, "E-discovery.", route="Consilio's API under the engagement."),

    Entry("definely", "Definely", "other", "elsewhere", None, "Defined-terms checks in Word.", route="Definely's Word add-in and API."),
    Entry("robinai", "Robin AI", "other", "elsewhere", None, "Contract review.", route="Robin AI's API."),
    Entry("datasite", "Datasite", "rooms", "elsewhere", None, "Deal rooms.", route="Datasite's API under the deal's licence."),
    Entry("litera", "Litera", "other", "elsewhere", None, "Compare, drafting and deal tools.", route="Litera's APIs under the firm's licence."),
    Entry("legalzoom", "LegalZoom", "other", "elsewhere", None, "Company filings and documents.", route="LegalZoom's partner API."),
    Entry("lawve", "Lawve", "other", "elsewhere", None, "Expert networks.", route="The vendor's API."),
    Entry("lsuite", "L Suite", "other", "elsewhere", None, "Community and collaboration.", route="The vendor's API."),
    Entry("boardwise", "BoardWise", "other", "elsewhere", None, "Board collaboration.", route="The vendor's API."),
)

BY_KEY = {e.key: e for e in ENTRIES}


def entry(key: str) -> Entry | None:
    return BY_KEY.get(key)


def nango_provider_doc(provider: str) -> str:
    return f"https://nango.dev/docs/api-integrations/{provider}"


def connectable() -> list[Entry]:
    """Entries a person can sign in to now, through the generic flow (mail has its own)."""
    return [e for e in ENTRIES if e.use in ("browse", "by_id")]
