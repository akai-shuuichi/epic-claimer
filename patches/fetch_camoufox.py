"""`camoufox fetch` with an authenticated GitHub API (avoids shared-runner rate limits)."""

import os
import sys

import requests

token = os.environ.get("GITHUB_TOKEN")
_request = requests.Session.request


def _authed(self, method, url, *args, **kwargs):
    if token and "api.github.com" in str(url):
        headers = dict(kwargs.pop("headers", None) or {})
        headers["Authorization"] = f"Bearer {token}"
        kwargs["headers"] = headers
    return _request(self, method, url, *args, **kwargs)


requests.Session.request = _authed

from camoufox.__main__ import cli  # noqa: E402

sys.argv = ["camoufox", "fetch"]
cli()
