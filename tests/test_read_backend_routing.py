# -*- coding: utf-8 -*-
"""`agent-reach read --backend jina|exa` routes to the Web channel for any URL."""

import json

import pytest

from agent_reach.channels.linkedin import LinkedInChannel
from agent_reach.channels.web import WebChannel
from agent_reach.runtime import cli
from agent_reach.runtime.result import make_item

JOB_URL = "https://www.linkedin.com/jobs/view/data-engineer-123"
BODY = "Design data pipelines with Python and SQL. " * 20


@pytest.fixture
def web_readers(monkeypatch):
    calls = []

    def fake_web(self, *, target, timeout):
        calls.append((self.name, target))
        return [make_item(title="Web page", url=target, text=BODY)]

    monkeypatch.setattr(WebChannel, "_jina_read", fake_web)
    monkeypatch.setattr(WebChannel, "_exa_read", fake_web)
    return calls


@pytest.mark.parametrize(
    "url, backend",
    [
        (JOB_URL, "jina"),
        (JOB_URL, "exa"),
        ("https://www.reddit.com/r/Python/comments/abc123/example/", "jina"),
        ("https://www.reddit.com/r/Python/comments/abc123/example/", "exa"),
        ("https://www.xiaohongshu.com/explore/abc123", "jina"),
        ("https://www.zhipin.com/job_detail/abc123.html", "exa"),
        ("https://github.com/panniantong/agent-reach", "jina"),
        ("https://example.com/page", "jina"),
    ],
)
def test_explicit_web_backend_uses_web_channel(capsys, web_readers, url, backend):
    assert cli.main(["read", "--backend", backend, url]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["channel"] == "web"
    assert out["backend"] == backend
    assert web_readers == [("web", url)]


def test_explicit_site_backend_still_uses_site_channel(capsys, monkeypatch, web_readers):
    site_calls = []

    def fake_opencli(self, args, timeout, **kwargs):
        site_calls.append(args)
        return [make_item(title="Data Engineer", url=JOB_URL, text="job description")]

    monkeypatch.setattr(LinkedInChannel, "_opencli", fake_opencli)
    assert cli.main(["read", "--backend", "opencli", JOB_URL]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["channel"] == "linkedin"
    assert out["backend"] == "opencli"
    assert site_calls == [["job-detail", "https://www.linkedin.com/jobs/view/123"]]
    assert web_readers == []


def test_unknown_backend_stays_with_routed_channel_and_reports_bad_input(capsys, monkeypatch, web_readers):
    assert cli.main(["read", "--backend", "bogus", JOB_URL]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False
    assert out["channel"] == "linkedin"
    assert out["error"]["code"] == "BAD_INPUT"
    assert "no backend named 'bogus'" in out["error"]["message"]
    assert web_readers == []


def test_public_web_backend_keeps_destination_channel_routing(monkeypatch, capsys, web_readers):
    captured = {}

    def fake_run_action(channel, action, params, **kwargs):
        captured.update(channel=channel.name, action=action, params=params, kwargs=kwargs)
        return {
            "schema_version": 1,
            "ok": True,
            "channel": channel.name,
            "action": action,
            "backend": "public-web",
            "items": [],
            "meta": {"elapsed_ms": 0, "attempts": []},
            "error": None,
        }

    monkeypatch.setattr(cli, "run_action", fake_run_action)
    assert cli.main(["read", "--backend", "public-web", JOB_URL]) == 0
    json.loads(capsys.readouterr().out)
    assert captured["channel"] == "linkedin"
    assert captured["kwargs"]["only_backend"] == "public-web"
