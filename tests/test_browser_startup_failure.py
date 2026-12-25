"""When Chrome cannot start, the error should carry Chrome's own reason, not just "browser closed"."""

import sys

import pytest

from agent_reach.runtime.result import NEED_SETUP, UPSTREAM_BROKEN, ReachError

SANDBOX_FATAL = (
    "[12:12:1121/101500.000000:FATAL:content/browser/zygote_host/zygote_host_impl_linux.cc:130] "
    "No usable sandbox! If you want to live dangerously and need an immediate workaround, "
    "you can try using --no-sandbox."
)


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    from agent_reach.runtime import browser

    browser.browser_root().mkdir(parents=True)
    return browser


def test_chrome_stderr_is_not_discarded(home, monkeypatch):
    if sys.platform == "win32":
        pytest.skip("the pipe launch is POSIX only")
    from agent_reach.runtime import browser_watcher

    seen = {}

    class FakeChrome:
        def __init__(self, argv, **kwargs):
            seen.update(kwargs)

    monkeypatch.setattr(browser_watcher.subprocess, "Popen", FakeChrome)
    _, conn = browser_watcher._launch_with_pipe("/fake/chrome", "about:blank")
    conn.close()
    assert seen.get("stderr") is None  # inherited from the watcher, whose stderr is watcher.log


def test_startup_error_names_chromes_fatal_line(home):
    home.watcher_log_path().write_text(
        f"extension loaded: abc\n{SANDBOX_FATAL}\nbrowser closed\n", "utf-8"
    )
    assert "No usable sandbox!" in home._startup_failure_detail()


def test_startup_error_falls_back_to_the_last_log_line(home):
    home.watcher_log_path().write_text("starting\nbrowser closed\n", "utf-8")
    assert home._startup_failure_detail() == "browser closed"


@pytest.mark.parametrize("content", [None, "", "\n\n"])
def test_startup_error_without_a_log_has_no_detail(home, content):
    if content is not None:
        home.watcher_log_path().write_text(content, "utf-8")
    assert home._startup_failure_detail() == ""


@pytest.fixture
def linux_browser(home, monkeypatch):
    monkeypatch.setattr(home.platform, "system", lambda: "Linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    return home


@pytest.mark.parametrize("running", [False, True])
def test_linux_login_without_display_preserves_headless_browser(linux_browser, monkeypatch, running):
    home = linux_browser
    monkeypatch.setattr(home, "is_running", lambda: running)
    monkeypatch.setattr(home, "_require_owned", lambda: None)
    monkeypatch.setattr(home, "_load_state", lambda: {"headless": True})
    monkeypatch.setattr(home, "_close_for_restart", lambda: pytest.fail("closed the headless browser"))
    monkeypatch.setattr(home, "_launch", lambda *a, **kw: pytest.fail("launched without a display"))

    with pytest.raises(ReachError, match="display") as error:
        home.start("https://example.test")
    assert error.value.code == NEED_SETUP
    assert "desktop" in error.value.hint


@pytest.mark.parametrize("display", ["DISPLAY", "WAYLAND_DISPLAY"])
def test_linux_login_with_display_keeps_browser_error(linux_browser, monkeypatch, display):
    home = linux_browser
    monkeypatch.setenv(display, ":0" if display == "DISPLAY" else "wayland-0")
    monkeypatch.setattr(home, "is_running", lambda: False)

    def fail_launch(url, *, headless):
        raise ReachError(UPSTREAM_BROKEN, "No usable sandbox!")

    monkeypatch.setattr(home, "_launch", fail_launch)
    with pytest.raises(ReachError, match="No usable sandbox!"):
        home.start("https://example.test")
