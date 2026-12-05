"""Synthetic task manifest. No corpus or lawyer feedback is sent to a provider."""
import json
from pathlib import Path

DEALS = (
    ("nda", "Orchid Mobility", "Ibis Systems", "Confidentiality", "18 months", "30 months"),
    ("msa", "Ananta Labs", "Kite Supply", "Payment", "30 days", "45 days"),
    ("lease", "Saffron Estates", "Kestrel Retail", "Notice", "60 days", "90 days"),
    ("dpa", "Cedar Data", "Nila Cloud", "Retention", "14 days", "21 days"),
    ("licence", "Aster Media", "Plover Works", "Royalty", "₹125,000", "₹150,000"),
    ("settlement", "Meera Textiles", "Myna Traders", "Settlement", "₹275,000", "₹325,000"),
)

SCENARIOS = {
    "draft_artifact": (
        "heading and operative terms", "list items keep their order", "currency and punctuation survive",
        "signature blocks preserve both parties", "supporting schedule survives export",
    ),
    "edit_placement": (
        "unique passage", "same passage twice in a paragraph", "same passage in two paragraphs",
        "insert after a moved paragraph", "missing insertion anchor",
    ),
    "document_update": (
        "ordinary clean upload", "current stamped Word file", "stamped file belonging to another document",
        "stamped older Word file with current form base", "stale explicit base",
    ),
    "version_match": (
        "renamed copy with current identity", "renamed copy of earlier version", "unknown file version",
        "version belonging to another document", "no stamp supplied",
    ),
    "version_history": (
        "parent and current pointers", "preserve old bytes", "compare old and new text",
        "restore creates a new child", "restore rejects an obsolete base",
    ),
    "redline": (
        "replace value", "delete paragraph", "insert paragraph", "two edits with a stable paragraph index",
        "unchanged surrounding formatting",
    ),
    "skill_routing": (
        "draft-from-precedent", "targeted-edit", "contract-review", "evidence-research", "ordinary question",
    ),
    "workflow": (
        "valid drafting inputs and defaults", "missing required drafting input", "invalid deadline type",
        "review resolves exact authorized document", "review target cannot be resolved",
    ),
    "workflow_tracking": (
        "saved run survives new process state", "run hidden from another member", "provider failure saved with run ID",
        "run appears in recent history", "revoked document makes saved run inaccessible",
    ),
    "retrieval": (
        "rare project term", "party and matter term", "exact clause phrase", "restricted document excluded",
        "unmatched term yields no target",
    ),
    "evidence_accuracy": (
        "exact quotation", "whitespace variance", "Unicode punctuation variance", "changed material value",
        "quotation absent from evidence",
    ),
    "observability": (
        "correlated request ID", "planning duration", "query duration", "time to first visible answer",
        "total and agent timing persisted with message",
    ),
}


def manifest():
    for family, scenarios in SCENARIOS.items():
        for deal_no, (deal, client, counterparty, clause, old, new) in enumerate(DEALS):
            for variant, criterion in enumerate(scenarios):
                yield {
                    "id": f"{family}-{deal_no + 1}-{variant + 1}", "family": family,
                    "deal": deal, "client": client, "counterparty": counterparty,
                    "clause": clause, "original": old, "replacement": new,
                    "variant": variant, "criterion": criterion,
                    "split": "validation" if deal_no < 4 else "holdout",
                }


if __name__ == "__main__":
    Path(__file__).with_name("cases.jsonl").write_text(
        "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in manifest()), encoding="utf-8"
    )
