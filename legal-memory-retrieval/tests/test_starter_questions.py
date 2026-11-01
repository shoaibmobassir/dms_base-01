"""Starter questions name the matter as people say it (plan 29)."""
from app.km.suggestions import _short


def test_a_long_matter_title_is_shortened_where_people_would():
    assert _short("Antitrust and Hart-Scott-Rodino Advisory Services in Connection with the Acquisition of Pinnacle Health Systems, Inc") \
        == "Antitrust and Hart-Scott-Rodino Advisory Services"
    assert _short("Defense of Whitmore Aerospace LLC in ICC Arbitration, Case No. 27914/MHM (Kestrel Dynamics") \
        == "Defense of Whitmore Aerospace LLC in ICC Arbitration"
    assert _short("Acme Technologies — Series B Financing") == "Acme Technologies — Series B Financing"
