"""An unwritable ~/.agent-reach (e.g. in an agent sandbox) must not cost the caller the answer."""

import pytest

from agent_reach.channels.reddit import RedditChannel
from agent_reach.channels.web import WebChannel
from agent_reach.runtime import state
from agent_reach.runtime.browser_binding import execution_lock
from agent_reach.runtime.dispatch import run_action
from agent_reach.runtime.result import ReachError, make_item
from agent_reach.utils.paths import PrivatePathError

URL = "https://example.com/post"


@pytest.fixture(params=[PermissionError(1, "Operation not permitted"), PrivatePathError("unsafe path")],
                ids=["denied", "unsafe-path"])
def refusal(request, monkeypatch):
    def refuse(_path):
        raise request.param

    monkeypatch.setattr("agent_reach.utils.paths.make_private_dir", refuse)
    return str(request.param)


def _fail(code):
    def backend(self, **_kwargs):
        raise ReachError(code, "backend failed")
    return backend


def _page(self, **_kwargs):
    return [make_item(title="Post", url=URL, text="body")]


def test_result_is_returned(refusal, monkeypatch):
    monkeypatch.setattr(WebChannel, "_jina_read", _fail("UPSTREAM_BROKEN"))
    monkeypatch.setattr(WebChannel, "_exa_read", _page)
    out = run_action(WebChannel(), "read", {"target": URL})
    assert out["ok"], out
    assert out["items"][0]["text"] == "body"
    assert [a["result"] for a in out["meta"]["attempts"]] == ["UPSTREAM_BROKEN", "ok"]


def test_backend_error_is_returned(refusal, monkeypatch):
    monkeypatch.setattr(WebChannel, "_jina_read", _fail("NOT_FOUND"))
    out = run_action(WebChannel(), "read", {"target": URL})
    assert out["error"]["code"] == "NOT_FOUND"


def test_browser_action_reports_the_refusal(refusal):
    """Browser queries do need their lock files, so they fail, but as an envelope."""
    out = run_action(RedditChannel(), "search", {"query": "python"}, only_backend="opencli")
    assert not out["ok"]
    assert refusal in out["error"]["message"]


def test_result_is_returned_while_the_state_lock_is_busy(monkeypatch):
    monkeypatch.setattr(WebChannel, "_jina_read", _page)
    monkeypatch.setattr(state.time, "sleep", lambda _seconds: None)
    with execution_lock("reach-state-write"):
        out = run_action(WebChannel(), "read", {"target": URL})
    assert out["ok"], out
