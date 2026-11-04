"""The firm's rules for web research: whether it runs, where it may look, how much (plan 38, phase 4)."""
from __future__ import annotations

from app.research.web.provider import publisher

# Courts, regulators and legislation for each legal system: preferred when the turn's forum is known.
OFFICIAL: dict[str, tuple[str, ...]] = {
    "international": ("un.org", "icj-cij.org", "legal.un.org", "treaties.un.org", "ohchr.org", "pca-cpa.org"),
    "india": ("indiacode.nic.in", "egazette.gov.in", "sci.gov.in", "cercind.gov.in", "aptel.gov.in", "sebi.gov.in",
              "mca.gov.in", "rbi.org.in"),
}


def _domains(text: str) -> list[str]:
    out = []
    for raw in (text or "").split(","):
        d = raw.strip().lower().removeprefix("https://").removeprefix("http://").removeprefix("www.").split("/")[0]
        if d:
            out.append(d)
    return out


def mode(conn) -> str:
    """off | suggest | auto. Off whenever no provider is configured here."""
    from app.firm import settings as firm_settings
    from app.research.web.provider import get_provider

    if get_provider() is None:
        return "off"
    value = firm_settings.get(conn, "web.mode")
    return value if value in ("off", "suggest", "auto") else "off"


def opted_out(conn, matter_ids: list[str]) -> bool:
    """A matter in play says nothing about it is searched on the web."""
    if not matter_ids:
        return False
    row = conn.execute("SELECT 1 FROM matters WHERE matter_id = ANY(%s) AND no_external_research LIMIT 1",
                       (list(matter_ids),)).fetchone()
    return row is not None


def budget_left(conn) -> int:
    from app.firm import settings as firm_settings

    budget = int(firm_settings.get(conn, "web.daily_budget") or 0)
    used = conn.execute("""SELECT count(*) AS n FROM web_queries
                           WHERE outcome = 'sent' AND created_at >= date_trunc('day', now())""").fetchone()["n"]
    return max(0, budget - int(used))


def official_domains(conn, legal_system: str | None = None) -> list[str]:
    from app.firm import settings as firm_settings

    built_in = list(OFFICIAL.get(legal_system or "", ())) if legal_system else [d for ds in OFFICIAL.values() for d in ds]
    return list(dict.fromkeys(built_in + _domains(firm_settings.get(conn, "web.official_domains"))))


def _matches(host: str, domains: list[str]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def is_official(conn, url: str) -> bool:
    return _matches(publisher(url), official_domains(conn))


def is_blocked(conn, url: str) -> bool:
    from app.firm import settings as firm_settings

    return _matches(publisher(url), _domains(firm_settings.get(conn, "web.blocked_domains")))
