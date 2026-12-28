# -*- coding: utf-8 -*-
"""GitHub releases action: listing, field mapping, validation, and API fallback."""

import json

import pytest

from agent_reach.channels import github
from agent_reach.channels.github import GitHubChannel
from agent_reach.runtime.dispatch import run_action
from agent_reach.runtime.result import ReachError

RELEASES = [
    {
        "tag_name": "v2.0.0",
        "name": "v2.0.0",
        "html_url": "https://github.com/owner/repo/releases/tag/v2.0.0",
        "author": {"login": "alice"},
        "published_at": "2026-12-01T00:00:00Z",
        "created_at": "2026-11-30T00:00:00Z",
        "target_commitish": "main",
        "prerelease": False,
        "draft": False,
        "body": "## Changes\n- Added X",
        "assets": [{"name": "app.zip", "size": 10}, {"name": "sha256.txt", "size": 2}],
    },
    {
        "tag_name": "v2.1.0-rc1",
        "name": None,
        "html_url": "https://github.com/owner/repo/releases/tag/v2.1.0-rc1",
        "author": {"login": "bob"},
        "published_at": None,
        "created_at": "2026-12-10T00:00:00Z",
        "target_commitish": "release",
        "prerelease": True,
        "draft": False,
        "body": "",
        "assets": [],
    },
    {
        "tag_name": "v1.0.0",
        "name": "v1.0.0",
        "html_url": "https://github.com/owner/repo/releases/tag/v1.0.0",
        "author": {"login": "alice"},
        "published_at": "2026-01-01T00:00:00Z",
        "created_at": "2026-01-01T00:00:00Z",
        "target_commitish": "main",
        "prerelease": False,
        "draft": False,
        "body": "initial",
        "assets": [],
    },
]


def _payload(rows=None):
    return json.dumps(RELEASES if rows is None else rows).encode("utf-8")


def test_releases_action_contract():
    action = next(a for a in GitHubChannel().actions if a.name == "releases")
    assert [label for label, _ in action.backends] == ["gh", "github-api"]
    assert action.live_test == {"repo": "yt-dlp/yt-dlp", "limit": 2}
    assert [(p.name, p.required, p.default) for p in action.params] == [
        ("repo", True, None),
        ("limit", False, 5),
    ]


def test_releases_maps_fields_and_honors_limit():
    calls = []

    def get(path, timeout):
        calls.append((path, timeout))
        return _payload()

    items = GitHubChannel._releases(get, "owner/repo", 2, 7)
    assert calls == [("/repos/owner/repo/releases?per_page=2", 7)]
    assert len(items) == 2

    first: dict = items[0]
    assert first["title"] == "v2.0.0"
    assert first["url"] == "https://github.com/owner/repo/releases/tag/v2.0.0"
    assert first["author"] == "alice"
    assert first["published_at"] == "2026-12-01T00:00:00Z"
    assert first["text"] == "## Changes\n- Added X"
    assert first["raw"] == {
        "tag_name": "v2.0.0",
        "name": "v2.0.0",
        "draft": False,
        "prerelease": False,
        "published_at": "2026-12-01T00:00:00Z",
        "created_at": "2026-11-30T00:00:00Z",
        "target_commitish": "main",
        "assets": ["app.zip", "sha256.txt"],
    }

    second: dict = items[1]
    assert second["title"] == "v2.1.0-rc1"  # falls back to the tag name
    assert second["text"] is None
    assert second["published_at"] == "2026-12-10T00:00:00Z"  # falls back to created_at
    assert second["raw"]["prerelease"] is True
    assert second["raw"]["assets"] == []


def test_releases_clamps_per_page_but_returns_requested_limit():
    calls = []

    def get(path, timeout):
        calls.append(path)
        return _payload()

    items = GitHubChannel._releases(get, "https://github.com/owner/repo", 3, 5)
    assert calls == ["/repos/owner/repo/releases?per_page=3"]
    assert len(items) == 3

    calls.clear()
    GitHubChannel._releases(get, "owner/repo", 150, 5)
    assert calls == ["/repos/owner/repo/releases?per_page=100"]


def test_releases_rejects_non_list_response():
    def get(path, timeout):
        return b'{"message":"Not Found"}'

    with pytest.raises(ReachError) as caught:
        GitHubChannel._releases(get, "owner/repo", 2, 5)
    assert caught.value.code == "UPSTREAM_BROKEN"


def test_releases_skips_non_dict_rows():
    def get(path, timeout):
        return _payload([None, "oops", RELEASES[0]])

    items = GitHubChannel._releases(get, "owner/repo", 5, 5)
    assert [item["title"] for item in items] == ["v2.0.0"]


@pytest.mark.parametrize(
    "target",
    [
        "https://github.com/owner/repo/issues/12",
        "https://github.com/owner/repo/pull/34",
        "not a repository target",
    ],
)
def test_releases_rejects_non_repository_targets_before_any_request(monkeypatch, target):
    called = []
    monkeypatch.setattr(github, "_gh_get", lambda *a, **k: called.append(a))
    out = run_action(GitHubChannel(), "releases", {"repo": target})
    assert out["ok"] is False
    assert out["error"]["code"] == "BAD_INPUT"
    assert out["items"] == []
    assert called == []


@pytest.mark.parametrize("target", ["https://github.com/owner/repo/issues/12", "owner/repo/pull/34"])
def test_releases_helper_also_rejects_issue_or_pr_targets(target):
    with pytest.raises(ReachError) as caught:
        GitHubChannel._releases(lambda path, timeout: _payload(), target, 5, 5)
    assert caught.value.code == "BAD_INPUT"


def test_releases_runs_through_gh_backend(monkeypatch):
    calls = []

    def fake_gh(path, timeout, accept="application/vnd.github+json"):
        calls.append((path, timeout, accept))
        return _payload()

    monkeypatch.setattr(github, "_gh_get", fake_gh)
    out = run_action(GitHubChannel(), "releases", {"repo": "https://github.com/owner/repo", "limit": 1})
    assert out["ok"] and out["backend"] == "gh"
    assert len(out["items"]) == 1
    assert out["items"][0]["title"] == "v2.0.0"
    assert len(calls) == 1
    assert calls[0][0] == "/repos/owner/repo/releases?per_page=1"
    assert calls[0][1] == pytest.approx(30.0, abs=0.5)
    assert calls[0][2] == "application/vnd.github+json"


def test_releases_falls_back_to_github_api_when_gh_fails(monkeypatch):
    def fail_gh(path, timeout, accept="application/vnd.github+json"):
        raise ReachError("UPSTREAM_BROKEN", "gh exited 1: network error")

    api_calls = []

    def fake_api(path, timeout, accept="application/vnd.github+json"):
        api_calls.append(path)
        return _payload()

    monkeypatch.setattr(github, "_gh_get", fail_gh)
    monkeypatch.setattr(github, "_api_get", fake_api)
    out = run_action(GitHubChannel(), "releases", {"repo": "owner/repo", "limit": 1})
    assert out["ok"] and out["backend"] == "github-api"
    assert out["items"][0]["raw"]["tag_name"] == "v2.0.0"
    assert api_calls == ["/repos/owner/repo/releases?per_page=1"]
    assert [row["result"] for row in out["meta"]["attempts"]] == ["UPSTREAM_BROKEN", "ok"]
