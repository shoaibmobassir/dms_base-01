"""Web research as a governed source (plan 38, phase 4; docs/plan/38_beyond_mike/05).

provider.py   the interface (search, fetch) and the configured provider
firecrawl.py  Firecrawl's REST API over httpx (no SDK, no vendored code)
fake.py       a deterministic provider for tests and local development (never touches the network)
guard.py      what may leave the firm: confidential names refused, personal data stripped
policy.py     firm settings, matter opt-out, budget, official and blocked domains
snapshots.py  every page read is saved, so citations are checked against what the Assistant saw
"""
