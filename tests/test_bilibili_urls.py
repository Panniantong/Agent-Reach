# -*- coding: utf-8 -*-
"""Bilibili read routing: claim parseable video links, leave other pages to the web reader."""

import json

import pytest

from agent_reach.channels.bilibili import BilibiliChannel
from agent_reach.runtime import cli


@pytest.mark.parametrize(
    "url",
    [
        "https://www.bilibili.com/video/BV1xx411c7mD",
        "https://www.bilibili.com/video/BV1xx411c7mD/",
        "https://m.bilibili.com/video/BV1xx411c7mD?p=2",
        "http://bilibili.com/video/BV1xx411c7mD/?spm_id_from=333.999",
        "https://www.bilibili.com/video/BV1xx411c7mD/index.html",
        "https://b23.tv/abc123",
    ],
)
def test_video_links_are_claimed_by_bilibili(url):
    assert BilibiliChannel().can_handle(url) is True


@pytest.mark.parametrize(
    "url",
    [
        "https://www.bilibili.com/read/cv123456",
        "https://www.bilibili.com/opus/123456",
        "https://space.bilibili.com/12345",
        "https://www.bilibili.com/video/av170001",
        "https://www.bilibili.com/bangumi/play/ep123",
        "https://www.bilibili.com/read/cv123?share_source=BV1xx411c7mD",
        "https://www.bilibili.com/video/BV1xx411c7mDextra",
        "https://b23.tv/",
    ],
)
def test_non_video_bilibili_pages_fall_through_to_web(url):
    assert BilibiliChannel().can_handle(url) is False


@pytest.mark.parametrize(
    "url",
    [
        "https://bilibili.com.evil.test/video/BV1xx411c7mD",
        "https://user@bilibili.com/video/BV1xx411c7mD",
        "file:///www.bilibili.com/video/BV1xx411c7mD",
        "https://evil.test/video/BV1xx411c7mD",
    ],
)
def test_lookalike_and_non_http_links_are_not_claimed(url):
    assert BilibiliChannel().can_handle(url) is False


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://www.bilibili.com/read/cv123456", "web"),
        ("https://space.bilibili.com/12345", "web"),
        ("https://www.bilibili.com/video/BV1xx411c7mD", "bilibili"),
        ("https://b23.tv/abc123", "bilibili"),
    ],
)
def test_read_dispatches_by_url_kind(monkeypatch, capsys, url, expected):
    calls = []

    def fake_run_action(channel, action, params, **kwargs):
        calls.append((channel.name, action, params, kwargs))
        return {
            "schema_version": 1,
            "ok": True,
            "channel": channel.name,
            "action": action,
            "backend": "test",
            "items": [],
            "meta": {"elapsed_ms": 0, "attempts": []},
            "error": None,
        }

    monkeypatch.setattr(cli, "run_action", fake_run_action)
    assert cli.main(["read", url]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert calls == [(expected, "read", {"target": url}, {"timeout": 30.0, "only_backend": None})]
