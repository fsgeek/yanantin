"""Graph sign-in shared by the OneDrive, mail and calendar collectors.

    make_get(extra_headers=None) -> get(url) -> (status, headers, json)

Silent token refresh from the MSAL cache only (docs/credentials.md): if the cache cannot
refresh, the run stops and Tony signs in again (auth-code + PKCE; device code is blocked by
Conditional Access). `extra_headers` go on every request, e.g. a `Prefer` page size, which
Graph wants repeated on each page of a delta chain. Needs msal and requests
(`uv run --with msal --with requests`).
"""

import json
from pathlib import Path

import msal
import requests

SECRETS = Path.home() / ".yanantin/config/secrets"


def make_get(extra_headers: dict | None = None):
    cfg = json.loads((SECRETS / "msgraph.json").read_text())
    cache = msal.SerializableTokenCache()
    cache.deserialize((SECRETS / "msgraph-cache.bin").read_text())
    app = msal.PublicClientApplication(cfg["client_id"], authority=cfg["authority"], token_cache=cache)
    account = app.get_accounts()[0]
    session = requests.Session()

    def get(url):
        tok = app.acquire_token_silent(cfg["scope"], account=account)
        if not tok or "access_token" not in tok:
            raise SystemExit("Graph token refresh failed: sign in again (docs/credentials.md)")
        if cache.has_state_changed:
            (SECRETS / "msgraph-cache.bin").write_text(cache.serialize())
        headers = {**(extra_headers or {}), "Authorization": "Bearer " + tok["access_token"]}
        r = session.get(url, headers=headers, timeout=120)
        try:
            body = r.json()
        except ValueError:
            body = {}
        return r.status_code, dict(r.headers), body
    return get
