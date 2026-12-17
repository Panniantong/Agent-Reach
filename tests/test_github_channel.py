# -*- coding: utf-8 -*-
"""Tests for GitHub channel target parsing and path traversal protection."""

import pytest

from agent_reach.channels.github import GitHubChannel, _parse_target
from agent_reach.runtime.result import BAD_INPUT, ReachError


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("yt-dlp/yt-dlp", ("yt-dlp", "yt-dlp", None)),
        ("vercel/next.js", ("vercel", "next.js", None)),
        ("my-org/.github", ("my-org", ".github", None)),
        ("owner/repo.git", ("owner", "repo", None)),
        ("https://github.com/Panniantong/Agent-Reach/issues/1057", ("Panniantong", "Agent-Reach", 1057)),
        ("https://www.github.com/owner/repo/pull/42?tab=files#diff", ("owner", "repo", 42)),
    ],
)
def test_parse_target_accepts_valid_targets(target, expected):
    assert _parse_target(target) == expected


@pytest.mark.parametrize(
    "target",
    [
        "../user",
        "../zen",
        "../rate_limit",
        "https://github.com/../user",
        "https://github.com/../rate_limit/issues/1",
        "./repo",
        "owner/.",
        "owner/..",
        "owner/...",
        ".../repo",
        "owner/..git",
        "owner/...git",
        "%2e%2e/user",
    ],
)
def test_parse_target_rejects_dot_only_and_traversal_segments(target):
    with pytest.raises(ReachError) as exc_info:
        _parse_target(target)
    assert exc_info.value.code == BAD_INPUT


@pytest.mark.parametrize("target", ["../user", "https://github.com/../zen", "owner/..", "owner/...git"])
def test_github_read_never_invokes_backend_on_traversal_target(target):
    called = []

    def fake_get(path: str, timeout: float, accept: str = ""):
        called.append(path)
        return b"{}"

    with pytest.raises(ReachError) as exc_info:
        GitHubChannel._read(fake_get, target, 5.0)
    assert exc_info.value.code == BAD_INPUT
    assert called == []
