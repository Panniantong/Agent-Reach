"""Regression coverage for independent web providers (#1253)."""

import http.client
import io
import socket
import threading
import time
import urllib.error
from unittest.mock import Mock, patch

import pytest

from agent_reach.backends import web_direct
from agent_reach.backends.web_direct import _connect
from agent_reach.channels.web import WebChannel
from agent_reach.runtime import manage, state
from agent_reach.runtime.dispatch import cooldown, run_action
from agent_reach.runtime.result import (
    BAD_INPUT,
    NOT_FOUND,
    RATE_LIMITED,
    TIMEOUT,
    UPSTREAM_BROKEN,
    ReachError,
    make_item,
)

QUERY = {"query": "Python asyncio tutorial", "limit": 2}
PAGE = {"target": "https://example.com/"}


def _http_error(code):
    return urllib.error.HTTPError("https://example.com/", code, "Unavailable", {}, None)


def test_exa_limit_does_not_disable_read(monkeypatch):
    web = WebChannel()
    exa = Mock(side_effect=_http_error(429))
    monkeypatch.setattr(web, "_exa_search", exa)
    monkeypatch.setattr(web, "_exa_read", exa)
    monkeypatch.setattr(web, "_jina_read", Mock(return_value=[make_item(text="page")]))
    first = run_action(web, "search", QUERY, only_backend="exa")
    assert first["error"]["code"] == RATE_LIMITED
    assert run_action(web, "read", PAGE, only_backend="jina")["ok"]
    assert cooldown("web") is None
    for action, params in (("read", PAGE), ("search", QUERY)):
        paused = run_action(web, action, params, only_backend="exa")
        assert paused["error"]["code"] == RATE_LIMITED
        assert paused["meta"]["attempts"][0]["skipped"]
        assert "channel" not in paused["error"]["hint"]
    exa.assert_called_once()


def test_pre_upgrade_web_limit_only_pauses_exa_until_expiry(monkeypatch):
    web = WebChannel()
    saved = state.load()
    saved["cooldowns"] = {"web": {"at": state.now(), "code": RATE_LIMITED}}
    state.save(saved)
    monkeypatch.setattr(web, "_brave_search", Mock(return_value=[make_item(title="Docs")]))
    exa = Mock(return_value=[make_item(title="Docs")])
    monkeypatch.setattr(web, "_exa_search", exa)
    assert run_action(web, "search", QUERY)["backend"] == "brave"
    assert run_action(web, "search", QUERY, only_backend="exa")["error"]["code"] == RATE_LIMITED
    exa.assert_not_called()
    saved["cooldowns"]["web"]["at"] = "2020-01-01T00:00:00Z"
    state.save(saved)
    assert run_action(web, "search", QUERY, only_backend="exa")["ok"]
    assert 0 < exa.call_args.kwargs["timeout"] <= 12


def test_definitive_error_wins_over_earlier_provider_limit(monkeypatch):
    web = WebChannel()
    monkeypatch.setattr(web, "_brave_search", Mock(side_effect=_http_error(429)))
    monkeypatch.setattr(web, "_exa_search", Mock(side_effect=ReachError(BAD_INPUT, "invalid query")))
    assert run_action(web, "search", QUERY)["error"]["code"] == BAD_INPUT


def test_hung_first_reader_leaves_time_for_fallback(monkeypatch):
    web = WebChannel()
    release = threading.Event()

    def hang(**kwargs):
        release.wait(4)
        raise TimeoutError

    readers = web.actions[1].backends
    monkeypatch.setattr(web, readers[0][1], hang)
    monkeypatch.setattr(web, readers[1][1], Mock(return_value=[make_item(text="page")]))
    try:
        out = run_action(web, "read", PAGE, timeout=0.9)
    finally:
        release.set()
    assert out["backend"] == readers[1][0], out
    assert [a["result"] for a in out["meta"]["attempts"]] == [TIMEOUT, "ok"]


def test_keyless_backends_work_with_both_remote_readers_down(monkeypatch):
    web = WebChannel()
    jina, exa = Mock(side_effect=_http_error(401)), Mock(side_effect=_http_error(429))
    monkeypatch.setattr(web, "_jina_read", jina)
    monkeypatch.setattr(web, "_exa_read", exa)
    monkeypatch.setattr(web, "_exa_search", exa)
    monkeypatch.setattr(web, "_brave_search", Mock(return_value=[make_item(title="Docs")]))
    monkeypatch.setattr(web, "_direct_read", Mock(return_value=[make_item(text="body")]))
    assert run_action(web, "search", QUERY)["backend"] == "brave"
    assert run_action(web, "read", PAGE)["backend"] == "direct"
    jina.assert_not_called()
    exa.assert_not_called()


def test_brave_limit_allows_exa_and_live_check(monkeypatch):
    web = WebChannel()
    monkeypatch.setattr(manage, "_channels", lambda: [web])
    monkeypatch.setattr(web, "_brave_search", Mock(side_effect=_http_error(429)))
    exa = Mock(return_value=[make_item(title="Docs")])
    monkeypatch.setattr(web, "_exa_search", exa)
    for name in ("_direct_read", "_jina_read", "_exa_read"):
        monkeypatch.setattr(web, name, Mock(return_value=[make_item(text="page")]))
    assert run_action(web, "search", QUERY)["backend"] == "exa"
    assert manage.run_checks(["web"])["ok"]
    assert exa.call_count == 2


def test_brave_parses_results_ignoring_breadcrumbs_duplicates_and_private_links(monkeypatch):
    html = """
    <div class="snippet" data-type="web">
      <a href="/go/v1/token"><cite>example.org › path › ...</cite><div class="title">Opaque</div></a>
    </div>
    <div class="snippet"><a href="http://127.0.0.1/"><h3>Local</h3></a></div>
    <div data-type="web" class="snippet">
      <a href="https://example.org/?x=1&amp;y=2">
        <cite>example.org</cite><div class="title">A <b>tutorial</b> &amp; notes</div>
      </a>
      <div class="snippet-description">Read <strong>this</strong> first</div>
    </div>
    <div class="snippet"><a href="https://example.org/?x=1&amp;y=2"><h3>Duplicate</h3></a></div>
    <div class="snippet" data-url="https://docs.example.org/async">
      <a href="/go/v1/token"><h3>Docs</h3></a>
    </div>
    <div class="snippet"><a href="https://example.net/"><h3>Extra</h3></a></div>
    """
    request = Mock(return_value=html.encode())
    monkeypatch.setattr("agent_reach.backends.brave.http_request", request)
    out = run_action(WebChannel(), "search", QUERY)
    assert out["backend"] == "brave"
    assert out["items"] == [
        make_item(url="https://example.org/?x=1&y=2", title="A tutorial & notes", text="Read this first"),
        make_item(url="https://docs.example.org/async", title="Docs"),
    ]
    assert request.call_args.args[0] == "https://search.brave.com/search?q=Python+asyncio+tutorial"
    assert request.call_args.kwargs["headers"]["User-Agent"] == "Mozilla/5.0"
    assert 0 < request.call_args.kwargs["timeout"] <= 12


@pytest.mark.parametrize("status", [200, 404])
def test_brave_unusable_page_falls_back_within_budget(monkeypatch, status):
    web = WebChannel()
    request = Mock(return_value=b"<html>challenge</html>")
    if status != 200:
        request.side_effect = _http_error(status)
    monkeypatch.setattr("agent_reach.backends.brave.http_request", request)
    exa = Mock(return_value=[make_item(title="Docs")])
    monkeypatch.setattr(web, "_exa_search", exa)
    out = run_action(web, "search", QUERY, timeout=6)
    assert out["backend"] == "exa"
    assert out["meta"]["attempts"][0]["result"] == UPSTREAM_BROKEN
    assert 0 < request.call_args.kwargs["timeout"] <= 3
    assert 0 < exa.call_args.kwargs["timeout"] <= 6


def _response(body=b"", status=200, headers=b"Content-Type: text/html"):
    wire = b"HTTP/1.1 %d Response\r\n%s\r\n\r\n%s" % (status, headers, body)
    sock = Mock()
    sock.makefile.return_value = io.BytesIO(wire)
    resp = http.client.HTTPResponse(sock)
    resp.begin()
    return resp


@pytest.fixture
def direct(monkeypatch):
    monkeypatch.setattr("urllib.request.getproxies", lambda: {})
    connect = Mock()
    monkeypatch.setattr(web_direct, "_connect", connect)
    return connect


def test_direct_read_follows_public_redirect_and_extracts_text(direct):
    direct.return_value.getresponse.side_effect = [
        _response(status=302, headers=b"Location: /caf%C3%A9?q=1"),
        _response(b"<title>Docs &amp; API</title><nav>menu</nav><script>hidden</script>"
                  b"<h1>Guide</h1><p>Use <b>asyncio</b> here.</p><footer>footer</footer>"),
    ]
    out = run_action(WebChannel(), "read", PAGE)
    assert out["backend"] == "direct"
    assert out["items"] == [make_item(title="Docs & API", text="Guide\nUse asyncio here.",
                                     url="https://example.com/caf%C3%A9?q=1")]
    assert direct.call_count == 2
    assert direct.return_value.request.call_args.args == ("GET", "/caf%C3%A9?q=1")
    assert direct.return_value.close.call_count == 2


@pytest.mark.parametrize("body,status", [
    (b"<title>Just a moment...</title><p>Challenge</p>", 200),
    (b"<script>render()</script>", 200),
    (b"denied", 403), (b"limited", 429),
])
def test_direct_failure_is_local_to_page_and_jina_401_reaches_exa(direct, monkeypatch, body, status):
    direct.return_value.getresponse.side_effect = [
        _response(body, status), _response(b"caf\xe9", headers=b"Content-Type: text/plain; charset=latin-1"),
    ]
    web = WebChannel()
    monkeypatch.setattr(web, "read", Mock(side_effect=_http_error(401)))
    monkeypatch.setattr(web, "_exa_read", Mock(return_value=[make_item(text="fallback")]))
    out = run_action(web, "read", PAGE)
    assert out["backend"] == "exa"
    assert [a["result"] for a in out["meta"]["attempts"]] == [UPSTREAM_BROKEN, UPSTREAM_BROKEN, "ok"]
    other = run_action(web, "read", {"target": "https://example.org"})
    assert other["backend"] == "direct"
    assert other["items"][0]["text"] == "café"


@pytest.mark.parametrize("status", [404, 410])
def test_direct_missing_target_is_final(direct, status):
    direct.return_value.getresponse.return_value = _response(status=status)
    out = run_action(WebChannel(), "read", PAGE)
    assert out["error"]["code"] == NOT_FOUND
    assert len(out["meta"]["attempts"]) == 1


@pytest.mark.parametrize("target", ["http://127.0.0.1/", "http://metadata.google.internal/", "file:///etc/passwd"])
def test_direct_revalidates_every_redirect(direct, target):
    direct.return_value.getresponse.return_value = _response(status=302, headers=b"Location: " + target.encode())
    out = run_action(WebChannel(), "read", PAGE)
    assert out["error"]["code"] == BAD_INPUT
    direct.assert_called_once()


def test_direct_size_and_type_limits(direct, monkeypatch):
    monkeypatch.setattr(web_direct, "MAX_RESPONSE_BYTES", 8)
    direct.return_value.getresponse.side_effect = [
        _response(b"too large"), _response(b"bytes", headers=b"Content-Type: image/png"),
    ]
    for _ in range(2):
        out = run_action(WebChannel(), "read", PAGE, only_backend="direct")
        assert out["error"]["code"] == UPSTREAM_BROKEN


def test_direct_does_not_bypass_configured_proxy(direct, monkeypatch):
    monkeypatch.setattr("urllib.request.getproxies", lambda: {"https": "http://proxy.example.org"})
    monkeypatch.setattr("urllib.request.proxy_bypass", lambda host: False)
    out = run_action(WebChannel(), "read", PAGE, only_backend="direct")
    assert out["error"]["code"] == UPSTREAM_BROKEN
    direct.assert_not_called()


def _address(ip):
    return (socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, 443))


@pytest.mark.parametrize("ip", ["127.0.0.1", "169.254.169.254", "10.0.0.1", "::1", "ff02::1"])
def test_direct_rejects_mixed_dns_answers_before_connecting(ip):
    with patch("socket.getaddrinfo", return_value=[_address("8.8.8.8"), _address(ip)]), \
            patch("socket.socket") as sock, pytest.raises(ReachError) as error:
        _connect("example.com", 443, True, time.monotonic() + 5)
    assert error.value.code == BAD_INPUT
    sock.assert_not_called()


def test_direct_pins_address_but_verifies_original_hostname():
    with patch("socket.getaddrinfo", return_value=[_address("8.8.8.8")]) as resolve, \
            patch("socket.socket") as sock, patch("ssl.create_default_context") as context:
        conn = _connect("example.com", 443, True, time.monotonic() + 5)
    resolve.assert_called_once()
    sock.return_value.connect.assert_called_once_with(("8.8.8.8", 443))
    context.return_value.wrap_socket.assert_called_once_with(sock.return_value, server_hostname="example.com")
    assert conn.sock is context.return_value.wrap_socket.return_value
