"""Shared Cloak browser, Chrome fallback, extension and cookie lifecycle."""

import json
import os
import shutil
import threading
import zipfile

import pytest

from agent_reach.runtime import browser, cdp


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(browser, "is_running", lambda: False)
    return tmp_path


def _zip(path, files):
    with zipfile.ZipFile(path, "w") as zf:
        for name, (data, mode) in files.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (0o100000 | mode) << 16
            zf.writestr(info, data)
    return path


def _fake_downloads(monkeypatch, index: dict, archives: dict):
    monkeypatch.setattr(browser, "_fetch", lambda url, timeout=30.0: json.dumps(index[url]).encode())
    monkeypatch.setattr(browser, "_download", lambda url, dest, timeout=60.0: shutil.copy(archives[url], dest))


def test_domain_match_is_exact_or_subdomain():
    assert cdp.domain_matches(".reddit.com", "reddit.com")
    assert cdp.domain_matches("www.reddit.com", "reddit.com")
    assert not cdp.domain_matches("notreddit.com", "reddit.com")


def test_extension_installs_at_a_stable_path_and_refreshes_only_on_new_release(home, monkeypatch, tmp_path):
    manifest = lambda v: (json.dumps({"manifest_version": 3, "version": v}), 0o644)  # noqa: E731
    v1 = _zip(tmp_path / "v1.zip", {"manifest.json": manifest("1.0.1"), "dist/background.js": ("//", 0o644)})
    v2 = _zip(tmp_path / "v2.zip", {"manifest.json": manifest("1.0.2")})
    release = {"assets": [{"name": "opencli-extension-v1.0.1.zip", "browser_download_url": "u1"}]}
    _fake_downloads(monkeypatch, {browser.OPENCLI_RELEASE_API: release}, {"u1": v1, "u2": v2})

    assert browser.refresh_extension() == {"version": "1.0.1", "updated": True}
    assert (browser.extension_dir() / "dist" / "background.js").is_file()
    assert browser.refresh_extension() == {"version": "1.0.1", "updated": False}

    release["assets"] = [{"name": "opencli-extension-v1.0.2.zip", "browser_download_url": "u2"}]
    assert browser.refresh_extension() == {"version": "1.0.1", "updated": False}
    assert browser.refresh_extension(upgrade=True) == {"version": "1.0.2", "updated": True}
    assert browser.extension_version() == "1.0.2"
    assert browser._load_state()["extension_version"] == "1.0.2"


def test_extension_refresh_offline_keeps_the_current_copy(home, monkeypatch):
    browser.extension_dir().mkdir(parents=True)
    (browser.extension_dir() / "manifest.json").write_text(json.dumps({"version": "1.0.0"}))

    def offline(url, timeout=30.0):
        raise OSError("offline")

    monkeypatch.setattr(browser, "_fetch", offline)
    assert browser.refresh_extension() == {"version": "1.0.0", "updated": False}


def test_ensure_browser_prefers_cloak_and_reuses_its_install(home, monkeypatch, tmp_path):
    from unittest.mock import Mock

    from agent_reach.backends import cloak
    binary = tmp_path / "CloakChromium"
    binary.touch()
    python = tmp_path / "python"
    python.touch()
    install = Mock(return_value={"executable": str(binary), "python": str(python)})
    monkeypatch.setattr(cloak, "setup", install)
    monkeypatch.setattr(browser, "_system_chrome", lambda: "/system/chrome")
    assert browser.ensure_chrome() == str(binary)
    assert browser.ensure_chrome() == str(binary)
    assert install.call_count == 1 and browser._load_state()["backend"] == "cloakbrowser"


@pytest.mark.parametrize("launcher", ["missing", None])
def test_ensure_browser_repairs_missing_cloak_launcher(home, monkeypatch, tmp_path, launcher):
    from unittest.mock import Mock

    from agent_reach.backends import cloak
    binary = tmp_path / "CloakChromium"
    binary.touch()
    python = tmp_path / "new-python"
    python.touch()
    old_python = str(tmp_path / "deleted-python") if launcher else None
    browser.update_state(backend="cloakbrowser", executable=str(binary), launcher_python=old_python)
    install = Mock(return_value={"executable": str(binary), "python": str(python)})
    monkeypatch.setattr(cloak, "setup", install)
    assert browser.ensure_chrome() == str(binary)
    install.assert_called_once_with()
    assert browser._load_state()["launcher_python"] == str(python)


def test_download_failure_falls_back_to_system_chrome(home, monkeypatch):
    from agent_reach.backends import cloak
    from agent_reach.runtime.result import ReachError
    def fail():
        raise ReachError("TIMEOUT", "download timeout")
    monkeypatch.setattr(cloak, "setup", fail)
    monkeypatch.setattr(browser, "_system_chrome", lambda: "/system/chrome")
    assert browser.ensure_chrome() == "/system/chrome"
    assert browser._load_state()["backend"] == "chrome"
    assert browser._load_state()["fallback_reason"] == "TIMEOUT: download timeout"


def test_download_timeout_without_system_chrome_keeps_timeout_code(home, monkeypatch):
    from agent_reach.backends import cloak
    from agent_reach.runtime.result import ReachError
    def fail():
        raise ReachError("TIMEOUT", "download timeout")
    monkeypatch.setattr(cloak, "setup", fail)
    monkeypatch.setattr(browser, "_system_chrome", lambda: None)
    with pytest.raises(ReachError) as err:
        browser.ensure_chrome()
    assert err.value.code == "TIMEOUT"
    assert "download timeout" in err.value.message


def test_cloak_setup_preserves_underlying_timeout(home, monkeypatch):
    from agent_reach.backends import cloak
    from agent_reach.runtime import tools
    from agent_reach.runtime.result import TIMEOUT, ReachError
    monkeypatch.setattr(tools, "ensure", lambda name: None)
    monkeypatch.setattr(tools, "resolve", lambda name: "/tmp/cloakbrowser")
    monkeypatch.setattr(tools, "install_env", lambda: {})
    calls = {"n": 0}

    def run_cmd(argv, **kwargs):
        calls["n"] += 1
        raise ReachError(TIMEOUT, "cloakbrowser did not finish within 180s")

    monkeypatch.setattr("agent_reach.runtime.run.run_cmd", run_cmd)
    with pytest.raises(ReachError) as err:
        cloak.setup()
    assert err.value.code == TIMEOUT
    assert "cloakbrowser did not finish within 180s" in err.value.message
    assert calls["n"] == 1


def test_clear_site_expires_only_that_sites_cookies(home, monkeypatch):
    jar = [
        {"name": "a", "value": "1", "domain": ".reddit.com", "path": "/"},
        {"name": "b", "value": "2", "domain": "www.reddit.com", "path": "/"},
        {"name": "c", "value": "3", "domain": "notreddit.com", "path": "/"},
    ]

    def fake_call(method, params=None, **kwargs):
        if method == "Storage.getCookies":
            return {"cookies": list(jar)}
        if method == "Storage.clearDataForOrigin":
            assert "reddit.com" in params["origin"]
            return {}
        if method == "Storage.setCookies":
            for c in params["cookies"]:
                assert c["expires"] == 1
                jar[:] = [j for j in jar if (j["name"], j["domain"]) != (c["name"], c["domain"])]
            return {}
        raise AssertionError(method)

    browser.profile_dir().mkdir(parents=True)
    monkeypatch.setattr(browser, "ensure_running", lambda context=None: None)
    monkeypatch.setattr(cdp, "call", fake_call)
    monkeypatch.setattr(cdp, "_json", lambda *a: [])
    assert browser.clear_site(["reddit.com"]) == 2
    assert [c["name"] for c in jar] == ["c"]


def test_clear_site_never_opens_a_browser_that_was_never_used(home, monkeypatch):
    monkeypatch.setattr(browser, "ensure_running", lambda context=None: pytest.fail("opened the browser"))
    assert browser.clear_site(["reddit.com"]) == 0


def test_delete_profile_removes_the_browser_folder(home, monkeypatch):
    monkeypatch.setattr(browser, "stop", lambda timeout=10.0: True)
    browser.profile_dir().mkdir(parents=True)
    browser.touch()
    from agent_reach.runtime import state
    for path in (browser.profile_dir(), browser._last_used_path()):
        state.remember_path(path, "test browser")
    assert browser.delete_profile() is True
    assert not browser.browser_root().exists()
    assert browser.delete_profile() is False


def test_pipe_connection_matches_replies_and_notices_close():
    to_chrome_r, to_chrome_w = os.pipe()
    from_chrome_r, from_chrome_w = os.pipe()

    def fake_chrome():  # echoes each NUL-delimited command back as a reply, with an event first
        buf = b""
        while True:
            chunk = os.read(to_chrome_r, 4096)
            if not chunk:
                break
            buf += chunk
            while b"\0" in buf:
                raw, buf = buf.split(b"\0", 1)
                msg = json.loads(raw)
                os.write(from_chrome_w, json.dumps({"method": "Some.event"}).encode() + b"\0")
                os.write(from_chrome_w, json.dumps({"id": msg["id"], "result": {"id": msg["params"]["path"]}}).encode() + b"\0")
        os.close(from_chrome_w)  # Chrome exits when its input pipe closes
        os.close(to_chrome_r)

    t = threading.Thread(target=fake_chrome)
    t.start()
    conn = cdp.PipeConnection(to_chrome_w, from_chrome_r)
    assert conn.call("Extensions.loadUnpacked", {"path": "/ext"}) == {"id": 1, "result": {"id": "/ext"}}
    assert conn.call("Extensions.loadUnpacked", {"path": "/two"})["result"] == {"id": "/two"}
    conn.close()
    t.join(5)
    assert conn.closed.is_set()
    assert "error" in conn.call("Browser.close", timeout=1)


def test_cloak_launcher_shares_profile_and_keeps_bridge_off_proxy(home, monkeypatch):
    import sys
    from types import SimpleNamespace
    from unittest.mock import Mock

    from agent_reach.runtime import browser_watcher
    context = SimpleNamespace(pages=[Mock()])
    launch = Mock(return_value=context)
    monkeypatch.setitem(sys.modules, "cloakbrowser", SimpleNamespace(launch_persistent_context=launch))
    monkeypatch.setenv("REACH_BROWSER_PROXY", "http://user:pass@127.0.0.1:7890")
    assert browser_watcher._launch_cloak("about:blank") is context
    kwargs = launch.call_args.kwargs
    assert launch.call_args.args == (str(browser.profile_dir()),)
    assert kwargs["headless"] is True
    assert kwargs["extension_paths"] == [str(browser.extension_dir())]
    assert kwargs["proxy"] == {"server": "http://127.0.0.1:7890", "username": "user", "password": "pass",
                                "bypass": "localhost,127.0.0.1,[::1]"}


def test_migration_keeps_old_profile_and_restores_one_shared_destination(home, monkeypatch):
    binary = home / "cloak"
    binary.touch()
    browser.profile_dir().mkdir(parents=True)
    (browser.profile_dir()/"keep.txt").write_text("legacy")
    browser._save_state({"backend":"cloakbrowser", "executable":str(binary)})
    (browser.browser_root()/"session.json").write_text('{"cookies":[]}')
    browser._prepare_shared_profile()
    backup = browser._load_state()["profile_backup"]
    from pathlib import Path
    assert (Path(backup)/"keep.txt").read_text() == "legacy"
    assert not browser.profile_dir().exists()
    browser.profile_dir().mkdir()
    browser._prepare_shared_profile()
    assert browser.profile_dir().is_dir()  # migration never repeats on each start


def test_chrome_queries_are_headless_and_human_login_is_visible():
    assert '--headless=new' in browser.chrome_argv('/chrome','about:blank',pipe=False)
    assert '--headless=new' not in browser.chrome_argv('/chrome','about:blank',pipe=False,headless=False)


def test_cloak_manual_login_uses_the_same_profile_with_a_window(home, monkeypatch):
    import sys
    from types import SimpleNamespace
    from unittest.mock import Mock

    from agent_reach.runtime import browser_watcher
    context=SimpleNamespace(pages=[Mock()])
    launch=Mock(return_value=context)
    monkeypatch.setitem(sys.modules,'cloakbrowser',SimpleNamespace(launch_persistent_context=launch))
    browser_watcher._launch_cloak('https://example.test',headless=False)
    assert launch.call_args.kwargs['headless'] is False
    assert launch.call_args.args==(str(browser.profile_dir()),)
    context.pages[0].goto.assert_not_called() # restoration precedes navigation in the watcher


def test_restore_failure_preserves_the_original_snapshot(home, monkeypatch):
    from agent_reach.runtime.result import ReachError
    browser.browser_root().mkdir(parents=True)
    path=browser.browser_root()/'session.json'
    original=json.dumps({'cookies':[{'name':'sid','value':'saved','domain':'example.test'}]})
    path.write_text(original)
    monkeypatch.setattr(cdp,'call',lambda method,*a,**k:{'cookies':[]}if method=='Storage.getCookies'else None)
    with pytest.raises(ReachError,match='retained'):
        browser.restore_session()
    assert path.read_text()==original


def test_cmd_uses_profile_handles_windows_quoting_casing_and_port():
    from pathlib import PureWindowsPath

    profile = PureWindowsPath(r"C:\Users\John Doe\.agent-reach\browser\profile")
    # Quoted whole arg, quoted value, case/slash variants all match.
    assert browser._cmd_uses_profile(
        r'"C:\Program Files\Google\Chrome\Application\chrome.exe" '
        r'--remote-debugging-port=9333 "--user-data-dir=C:\Users\John Doe\.agent-reach\browser\profile" --headless=new',
        profile, port=9333, windows=True,
    )
    assert browser._cmd_uses_profile(
        r'chrome.exe --user-data-dir="c:/users/john doe/.agent-reach/browser/profile/" --remote-debugging-port=9333',
        profile, port=9333, windows=True,
    )
    # Prefix sibling directories and mismatched ports must not match.
    assert not browser._cmd_uses_profile(
        r'chrome.exe --remote-debugging-port=9333 '
        r'"--user-data-dir=C:\Users\John Doe\.agent-reach\browser\profile-before-cloak-123"',
        profile, port=9333, windows=True,
    )
    assert not browser._cmd_uses_profile(
        r'chrome.exe --remote-debugging-port=9222 '
        r'"--user-data-dir=C:\Users\John Doe\.agent-reach\browser\profile"',
        profile, port=9333, windows=True,
    )
    # Helper/crashpad processes carry --user-data-dir without --remote-debugging-port
    # and must not match when verifying ownership of a specific port.
    assert not browser._cmd_uses_profile(
        r'chrome.exe --type=crashpad-handler '
        r'"--user-data-dir=C:\Users\John Doe\.agent-reach\browser\profile"',
        profile, port=9333, windows=True,
    )
    assert not browser._cmd_uses_profile(
        r'chrome.exe --remote-debugging-port=9333 --user-data-dir=C:\Users\other\Chrome',
        profile, port=9333, windows=True,
    )


def test_profile_pids_recognizes_windows_browser_and_allows_stop(home, monkeypatch):
    import sys

    profile = browser.profile_dir()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(browser, "CDP_PORT", 9333)
    monkeypatch.setattr(browser, "watcher_running", lambda: False)
    monkeypatch.setattr(browser, "is_running", lambda: True)
    monkeypatch.setattr(
        browser,
        "windows_process_cmdlines",
        lambda: [
            (os.getpid(), f'python.exe --user-data-dir="{profile}" --remote-debugging-port=9333'),
            (1001, 'chrome.exe --remote-debugging-port=9333 --user-data-dir=C:\\unrelated'),
            (1002, f'chrome.exe --remote-debugging-port=9222 --user-data-dir="{profile}"'),
            (1003, f'chrome.exe --remote-debugging-port=9333 "--user-data-dir={profile}" --headless=new'),
        ],
    )
    assert browser._profile_pids() == [1003]
    # Ownership check passes without touching CDP prematurely, and stop() proceeds to close.
    closed = []
    monkeypatch.setattr(browser, "save_session", lambda: None)
    monkeypatch.setattr(cdp, "call", lambda method, *a, **k: closed.append(method) or {})
    monkeypatch.setattr(browser, "wait_for", lambda check, *a, **k: True)
    assert browser.stop() is True
    assert "Browser.close" in closed


def test_windows_process_cmdlines_detects_live_child_with_profile_dir(home, monkeypatch):
    import subprocess
    import sys

    if sys.platform != "win32":
        pytest.skip("Windows-only live process command-line check")
    profile = browser.profile_dir()
    profile.mkdir(parents=True)
    proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import time; time.sleep(30)",
            f"--remote-debugging-port={browser.CDP_PORT}",
            f"--user-data-dir={profile}",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        assert proc.pid in browser._profile_pids()
        monkeypatch.setattr(browser, "watcher_running", lambda: False)
        browser._require_owned()
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_windows_chrome_fallback_launch_and_watcher_pass_port_and_record_backend(home, monkeypatch):
    from types import SimpleNamespace

    launched = []

    def fake_popen(argv, **kwargs):
        launched.append((argv, kwargs))
        return SimpleNamespace(pid=4321, poll=lambda: None)

    monkeypatch.setattr(browser, "CDP_PORT", 9333)
    monkeypatch.setattr(browser, "ensure_chrome", lambda: r"C:\Chrome\chrome.exe")
    monkeypatch.setattr(browser, "can_load_extension", lambda: False)
    monkeypatch.setattr(browser, "watcher_running", lambda: False)
    monkeypatch.setattr(browser, "wait_for", lambda check, *a, **k: True)
    monkeypatch.setattr(browser.subprocess, "Popen", fake_popen)

    browser._launch("about:blank", headless=True)

    assert len(launched) == 2
    watcher_argv, watcher_kwargs = launched[1]
    assert watcher_argv[1:3] == ["-m", "agent_reach.runtime.browser_watcher"]
    assert watcher_kwargs["env"]["REACH_BROWSER_PORT"] == "9333"
    assert watcher_kwargs["env"]["PYTHONPATH"]
    state = browser._load_state()
    assert state["running_backend"] == "chrome"
    assert state["profile_backend"] == "chrome"
    assert state["headless"] is True


def test_ensure_running_reattaches_watcher_for_windows_chrome_fallback(home, monkeypatch):
    from contextlib import nullcontext

    spawned = []
    ready_checks = {"n": 0}

    def fake_wait_for(check, *a, **k):
        ready_checks["n"] += 1
        return True

    monkeypatch.setattr(browser, "is_running", lambda: True)
    monkeypatch.setattr(browser, "watcher_running", lambda: False)
    monkeypatch.setattr(browser, "_profile_pids", lambda: [4321])
    monkeypatch.setattr(browser, "can_load_extension", lambda: False)
    monkeypatch.setattr(browser, "dedicated_context", lambda: None)
    monkeypatch.setattr(browser, "bound_context", lambda: "ctx-1")
    monkeypatch.setattr(browser, "connected_contexts", lambda: [])
    monkeypatch.setattr(browser, "start_lock", lambda *a, **k: nullcontext())
    monkeypatch.setattr(browser, "_spawn_watcher", lambda: spawned.append(True))
    monkeypatch.setattr(browser, "wait_for", fake_wait_for)
    monkeypatch.setattr(browser, "stop", lambda *a, **k: pytest.fail("should not stop Windows Chrome fallback"))

    browser.ensure_running()
    assert spawned == [True]
    assert ready_checks["n"] == 1
