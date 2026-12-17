"""Release checks use explicit GitHub credentials without leaking them on redirects."""

import io
import urllib.request

import pytest

from agent_reach.runtime import update_notice


@pytest.mark.parametrize(
    ("gh", "github", "expected"),
    [("first", "second", "first"), ("", "second", "second"), ("", "", None)],
)
def test_release_request_auth_and_redirect(monkeypatch, gh, github, expected):
    monkeypatch.setenv("GH_TOKEN", gh)
    monkeypatch.setenv("GITHUB_TOKEN", github)
    seen = []

    def open_request(req, timeout):
        seen.append(req)
        return io.BytesIO(b'{"tag_name":"v1.2.3","body":"notes"}')

    monkeypatch.setattr(urllib.request, "urlopen", open_request)
    assert update_notice.fetch_latest() == {"latest": "1.2.3", "notes": "notes"}
    request = seen[0]
    assert request.get_header("Authorization") == (f"Bearer {expected}" if expected else None)
    redirected = urllib.request.HTTPRedirectHandler().redirect_request(
        request, None, 302, "Found", {}, "https://other.example/release"
    )
    assert redirected.get_header("Authorization") is None
