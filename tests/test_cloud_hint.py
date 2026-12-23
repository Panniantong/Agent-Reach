# -*- coding: utf-8 -*-
"""Tests for the strictly one-time CLI Cloud hint on login/anti-bot friction."""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

import pytest

from agent_reach.channels.base import Action, Channel, Param
from agent_reach.runtime import cli, cloud_hint, manage, state
from agent_reach.runtime.result import (
    BAD_INPUT,
    NEED_LOGIN,
    NEED_SETUP,
    NOT_FOUND,
    PLATFORM_BLOCKED,
    RATE_LIMITED,
    TIMEOUT,
    UPSTREAM_BROKEN,
    ReachError,
)


class _StubChannel(Channel):
    name = "xiaohongshu"
    description = "stub"
    level = "optional"
    login_url = "https://www.xiaohongshu.com/"
    actions = (
        Action(
            "search",
            "search",
            (Param("query", "q"),),
            (("stub", "_search"),),
            live_test={"query": "coffee"},
        ),
    )

    def __init__(self, fn):
        self._fn = fn

    def can_handle(self, url: str) -> bool:
        return "xiaohongshu.com" in url

    def _search(self, **kw):
        return self._fn(**kw)


def _run_cli_json(capsys, argv):
    code = cli.main(argv)
    out = json.loads(capsys.readouterr().out)
    return code, out


@pytest.mark.parametrize("error_code", [NEED_LOGIN, PLATFORM_BLOCKED, RATE_LIMITED])
def test_cloud_hint_shown_once_on_friction_and_never_repeated(monkeypatch, capsys, error_code):
    def fail(**kw):
        raise ReachError(error_code, "blocked by platform")

    ch = _StubChannel(fail)
    monkeypatch.setattr(cli, "unified_channels", lambda: [ch])

    # First friction hit: emits meta.cloud_hint with utm_source=cli
    exit_code, first = _run_cli_json(capsys, ["xiaohongshu", "search", "coffee"])
    assert exit_code == 1
    assert first["ok"] is False
    assert first["error"]["code"] == error_code
    hint = first["meta"].get("cloud_hint")
    assert isinstance(hint, dict)
    assert "Cloud" in hint["message"]

    parsed = urlparse(hint["url"])
    assert parsed.scheme == "https"
    assert parsed.netloc == "agent-reach.ai"
    qs = parse_qs(parsed.query)
    assert qs["utm_source"] == ["cli"]
    assert qs["utm_medium"] == ["error_hint"]
    assert qs["utm_content"] == [f"xiaohongshu_{error_code.lower()}"]

    # Persisted in state.json
    saved = state.load()
    assert saved["cloud_hint"]["shown_at"]
    assert saved["cloud_hint"]["channel"] == "xiaohongshu"
    assert saved["cloud_hint"]["reason"] == error_code.lower()

    # Second friction hit (even with a different code): strictly omitted
    def fail_again(**kw):
        raise ReachError(PLATFORM_BLOCKED, "captcha required")

    ch._fn = fail_again
    exit_code_2, second = _run_cli_json(capsys, ["xiaohongshu", "search", "tea"])
    assert exit_code_2 == 1
    assert "cloud_hint" not in second["meta"]


@pytest.mark.parametrize("error_code", [BAD_INPUT, NOT_FOUND, TIMEOUT, NEED_SETUP, UPSTREAM_BROKEN])
def test_non_friction_errors_do_not_trigger_hint_or_write_state(monkeypatch, capsys, error_code):
    def fail(**kw):
        raise ReachError(error_code, "ordinary error")

    ch = _StubChannel(fail)
    monkeypatch.setattr(cli, "unified_channels", lambda: [ch])

    exit_code, payload = _run_cli_json(capsys, ["xiaohongshu", "search", "coffee"])
    assert exit_code == 1
    assert "cloud_hint" not in payload["meta"]
    assert not cloud_hint.already_shown()


def test_success_and_doctor_never_trigger_hint(monkeypatch, capsys):
    ch = _StubChannel(lambda **kw: [{"title": "ok"}])
    monkeypatch.setattr(cli, "unified_channels", lambda: [ch])

    code, ok_out = _run_cli_json(capsys, ["xiaohongshu", "search", "coffee"])
    assert code == 0
    assert "cloud_hint" not in ok_out["meta"]

    code, doc_out = _run_cli_json(capsys, ["doctor"])
    assert code == 0
    assert "meta" not in doc_out
    assert not cloud_hint.already_shown()
    assert "cloud_hint" not in state.load()


def test_failed_login_triggers_hint_once(monkeypatch, capsys):
    ch = _StubChannel(lambda **kw: [])
    monkeypatch.setattr(cli, "unified_channels", lambda: [ch])
    monkeypatch.setattr(manage, "add", lambda name: (_ for _ in ()).throw(ReachError(UPSTREAM_BROKEN, "browser failed")))

    code1, first = _run_cli_json(capsys, ["login", "xiaohongshu"])
    assert code1 == 1
    assert "cloud_hint" in first["meta"]
    assert "utm_source=cli" in first["meta"]["cloud_hint"]["url"]
    assert "utm_content=xiaohongshu_login_failed" in first["meta"]["cloud_hint"]["url"]

    code2, second = _run_cli_json(capsys, ["login", "xiaohongshu"])
    assert code2 == 1
    assert "cloud_hint" not in second["meta"]


def test_login_bad_input_does_not_trigger_hint(monkeypatch, capsys):
    monkeypatch.setattr(cli, "unified_channels", lambda: [])
    code, out = _run_cli_json(capsys, ["login", "nonexistent"])
    assert code == 1
    assert out["error"]["code"] == BAD_INPUT
    assert "cloud_hint" not in out["meta"]


def test_check_text_and_json_share_single_lifetime_hint(monkeypatch, capsys):
    monkeypatch.setattr(
        manage,
        "run_checks",
        lambda *a, **k: {
            "ok": False,
            "scope": "all",
            "results": [
                {
                    "channel": "xiaohongshu",
                    "action": "search",
                    "backend": "opencli",
                    "passed": False,
                    "elapsed_ms": 50,
                    "error": {"code": NEED_LOGIN, "message": "login required"},
                }
            ],
        },
    )

    code1 = cli.main(["check", "xiaohongshu", "--text"])
    text1 = capsys.readouterr().out
    assert code1 == 1
    assert "https://agent-reach.ai/?utm_source=cli" in text1

    # Running check --text again must NOT repeat the tip
    code2 = cli.main(["check", "xiaohongshu", "--text"])
    text2 = capsys.readouterr().out
    assert code2 == 1
    assert "agent-reach.ai" not in text2

    # Running JSON check afterwards must also NOT repeat it
    code3, json_out = _run_cli_json(capsys, ["check", "xiaohongshu"])
    assert code3 == 1
    assert "meta" not in json_out


def test_env_opt_out_suppresses_cloud_hint(monkeypatch, capsys):
    monkeypatch.setenv("AGENT_REACH_NO_CLOUD_HINT", "1")
    ch = _StubChannel(lambda **kw: (_ for _ in ()).throw(ReachError(NEED_LOGIN, "login needed")))
    monkeypatch.setattr(cli, "unified_channels", lambda: [ch])

    code, out = _run_cli_json(capsys, ["xiaohongshu", "search", "coffee"])
    assert code == 1
    assert "cloud_hint" not in out["meta"]
    assert not cloud_hint.already_shown()


def test_state_write_failure_never_breaks_cli(monkeypatch, capsys):
    from agent_reach.runtime.result import envelope

    monkeypatch.setattr(state, "mutate", lambda fn: (_ for _ in ()).throw(OSError("read-only fs")))

    payload = envelope(
        channel="xiaohongshu",
        action="search",
        error=ReachError(PLATFORM_BLOCKED, "verify"),
    )
    code = cli._emit(payload)
    out = json.loads(capsys.readouterr().out)
    assert code == 1
    assert out["error"]["code"] == PLATFORM_BLOCKED
    assert "cloud_hint" not in out["meta"]
