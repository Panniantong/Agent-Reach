# -*- coding: utf-8 -*-
"""`linuxdo` maps OpenCLI linux-do rows, routes links to topic ids and validates params."""

from agent_reach.channels.linuxdo import LinuxDoChannel
from agent_reach.runtime.dispatch import run_action

TOPIC_URL = "https://linux.do/t/topic/2510054"


def _patch(monkeypatch, output, calls):
    from agent_reach.channels import linuxdo

    def command(site, args, **kwargs):
        calls.append((site, list(args)))
        return output

    monkeypatch.setattr(linuxdo, "opencli_call", command)
    return command


def test_search_passes_query_and_limit(monkeypatch):
    calls = []
    _patch(monkeypatch, [{"title": "T", "url": TOPIC_URL, "author": "a", "content": "c"}], calls)

    result = run_action(LinuxDoChannel(), "search", {"query": "AI", "limit": 3},
                        only_backend="opencli")

    assert result["ok"]
    assert calls == [("linux-do", ["search", "AI", "--limit", "3"])]
    assert result["items"][0]["title"] == "T"


def test_read_accepts_topic_link_and_fills_urls(monkeypatch):
    calls = []
    _patch(monkeypatch, [{"username": "bob", "content": "hi", "created_at": "2026-07-01T00:00:00.000Z"}], calls)

    result = run_action(LinuxDoChannel(), "read", {"target": TOPIC_URL, "limit": 20},
                        only_backend="opencli")

    assert result["ok"]
    assert calls == [("linux-do", ["topic", "2510054", "--limit", "20"])]
    item = result["items"][0]
    assert item["author"] == "bob"
    assert item["url"] == TOPIC_URL


def test_read_accepts_bare_id_and_slug_links(monkeypatch):
    calls = []
    _patch(monkeypatch, [{"username": "a", "content": "x"}], calls)

    result = run_action(LinuxDoChannel(), "read", {"target": "https://linux.do/t/some-slug/42"},
                        only_backend="opencli")

    assert result["ok"]
    assert calls == [("linux-do", ["topic", "42", "--limit", "20"])]


def test_read_rejects_non_topic_target(monkeypatch):
    calls = []
    _patch(monkeypatch, [], calls)

    result = run_action(LinuxDoChannel(), "read", {"target": "https://linux.do/latest"},
                        only_backend="opencli")

    assert not result["ok"]
    assert calls == []


def test_latest_builds_view_args(monkeypatch):
    calls = []
    _patch(monkeypatch, [{"title": "T", "url": TOPIC_URL}], calls)

    result = run_action(LinuxDoChannel(), "latest",
                        {"view": "tag", "tag": "ai", "limit": 3},
                        only_backend="opencli")

    assert result["ok"]
    assert calls == [("linux-do", ["feed", "--view", "tag", "--limit", "3", "--tag", "ai"])]


def test_limit_bounds_are_rejected(monkeypatch):
    calls = []
    _patch(monkeypatch, [{"title": "T"}], calls)

    result = run_action(LinuxDoChannel(), "search", {"query": "AI", "limit": 99},
                        only_backend="opencli")

    assert not result["ok"]
    assert calls == []