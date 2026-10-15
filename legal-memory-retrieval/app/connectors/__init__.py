"""Connections to the places mail already lives (plan 25, part B).

Nango (self-hosted, Elastic License 2.0) does the OAuth plumbing: consent screens, token storage and refresh, and
calling Microsoft Graph or Gmail with the right token. Everything about filing stays here: which folder goes to which
matter, who may link it, walls, once-per-matter filing, and the audit trail.
"""


class ConnectorError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
