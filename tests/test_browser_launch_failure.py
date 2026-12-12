"""Browser launch failures must remain actionable when the watcher has no log."""

from types import SimpleNamespace

import pytest

from agent_reach.runtime import browser, state
from agent_reach.runtime.result import UPSTREAM_BROKEN, ReachError


@pytest.mark.parametrize(
    ("log_text", "expected"),
    [
        (b"", "the Agent Reach browser did not open"),
        (b" \n\t\n", "the Agent Reach browser did not open"),
        (b"first line\nlast line\n", "the Agent Reach browser did not open: last line"),
        (b"x" * 350, "the Agent Reach browser did not open: " + "x" * 300),
    ],
)
@pytest.mark.parametrize("wait_finished", [True, False])
def test_launch_failure_reports_available_watcher_log(tmp_path, monkeypatch, log_text, expected, wait_finished):
    monkeypatch.setattr(browser, "is_running", lambda: False)
    monkeypatch.setattr(browser, "ensure_chrome", lambda: "test-browser")
    monkeypatch.setattr(browser, "_prepare_shared_profile", lambda: None)
    monkeypatch.setattr(browser, "profile_dir", lambda: tmp_path / "profile")
    monkeypatch.setattr(browser, "browser_root", lambda: tmp_path)
    monkeypatch.setattr(state, "remember_path", lambda *_args: None)
    monkeypatch.setattr(browser, "update_state", lambda **_kwargs: None)
    monkeypatch.setattr(browser, "can_load_extension", lambda: True)
    monkeypatch.setattr(browser, "extension_version", lambda: "test")
    monkeypatch.setattr(browser, "_load_state", lambda: {"backend": "cloakbrowser"})
    monkeypatch.setattr(browser, "_detach_kwargs", lambda: {})
    monkeypatch.setattr(browser, "wait_for", lambda *_args, **_kwargs: wait_finished)

    def spawn(_argv, **kwargs):
        kwargs["stderr"].write(log_text)
        kwargs["stderr"].flush()
        return SimpleNamespace(poll=lambda: 1)

    monkeypatch.setattr(browser.subprocess, "Popen", spawn)
    with pytest.raises(ReachError) as exc:
        browser._launch("about:blank")
    assert exc.value.code == UPSTREAM_BROKEN
    assert str(exc.value) == expected
