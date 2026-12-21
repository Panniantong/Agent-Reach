# -*- coding: utf-8 -*-
"""`agent-reach serve --searxng`: the read-only SearXNG-compatible front end."""

import http.client
import json
import threading

import pytest

from agent_reach.runtime import cli, dispatch, serve
from agent_reach.runtime.result import (
    BAD_INPUT,
    PLATFORM_BLOCKED,
    RATE_LIMITED,
    TIMEOUT,
    UPSTREAM_BROKEN,
)


def _ok(items):
    return {
        "schema_version": 1,
        "ok": True,
        "channel": "web",
        "action": "search",
        "backend": "exa",
        "items": items,
        "meta": {"elapsed_ms": 12, "attempts": [{"backend": "exa", "result": "ok"}]},
        "error": None,
    }


def _failed(code, message="upstream said no"):
    return {
        "schema_version": 1,
        "ok": False,
        "channel": "web",
        "action": "search",
        "backend": None,
        "items": [],
        "meta": {"elapsed_ms": 3, "attempts": []},
        "error": {"code": code, "message": message, "hint": ""},
    }


def _item(title, url, text):
    return {"title": title, "url": url, "author": None, "published_at": None, "text": text, "raw": None}


@pytest.fixture
def server():
    httpd = serve.build_server(serve.DEFAULT_HOST, 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(5)


def _request(httpd, path, method="GET"):
    host, port = httpd.server_address[:2]
    conn = http.client.HTTPConnection(host, port, timeout=10)
    try:
        conn.request(method, path)
        response = conn.getresponse()
        body = response.read()
        return response.status, json.loads(body.decode("utf-8")) if body else None
    finally:
        conn.close()


def test_success_is_shaped_like_searxng(server, monkeypatch):
    monkeypatch.setattr(
        serve,
        "search",
        lambda query: _ok([
            _item("yt-dlp", "https://github.com/yt-dlp/yt-dlp", "A youtube-dl fork"),
            _item("docs", "https://example.com/docs", "Reference"),
        ]),
    )
    status, body = _request(server, "/search?q=yt-dlp&format=json")
    assert status == 200
    assert body["query"] == "yt-dlp"
    assert body["number_of_results"] == 2
    assert body["results"][0] == {
        "url": "https://github.com/yt-dlp/yt-dlp",
        "title": "yt-dlp",
        "content": "A youtube-dl fork",
    }
    assert body["results"][1]["url"] == "https://example.com/docs"


def test_items_without_a_url_are_dropped(server, monkeypatch):
    monkeypatch.setattr(
        serve,
        "search",
        lambda query: _ok([_item("no link", None, "text only"), _item("ok", "https://a.example/x", "body")]),
    )
    status, body = _request(server, "/search?q=anything&format=json")
    assert status == 200
    assert [r["url"] for r in body["results"]] == ["https://a.example/x"]
    assert body["number_of_results"] == 1


def test_empty_result_set_answers_200(server, monkeypatch):
    monkeypatch.setattr(serve, "search", lambda query: _ok([]))
    status, body = _request(server, "/search?q=nothing&format=json")
    assert status == 200
    assert body == {"query": "nothing", "number_of_results": 0, "results": []}


def test_format_json_is_the_default(server, monkeypatch):
    monkeypatch.setattr(serve, "search", lambda query: _ok([]))
    status, body = _request(server, "/search?q=default-format")
    assert status == 200
    assert body["query"] == "default-format"


def test_missing_query_is_400(server):
    status, body = _request(server, "/search?format=json")
    assert status == 400
    assert body["error"]["code"] == BAD_INPUT


def test_unsupported_format_is_400(server):
    status, body = _request(server, "/search?q=x&format=csv")
    assert status == 400
    assert body["error"]["code"] == BAD_INPUT
    assert "format=json" in body["error"]["message"]


def test_unknown_path_is_404(server):
    status, body = _request(server, "/preferences?q=x")
    assert status == 404
    assert body["error"]["code"] == "NOT_FOUND"


def test_non_get_is_405(server):
    status, body = _request(server, "/search?q=x&format=json", method="POST")
    assert status == 405
    assert body["error"]["code"] == BAD_INPUT


@pytest.mark.parametrize(
    ("code", "expected_status"),
    [
        (RATE_LIMITED, 429),
        (UPSTREAM_BROKEN, 502),
        (TIMEOUT, 504),
        (PLATFORM_BLOCKED, 403),
    ],
)
def test_upstream_failures_map_to_http_errors(server, monkeypatch, code, expected_status):
    calls = []
    monkeypatch.setattr(serve, "search", lambda query: calls.append(query) or _failed(code))
    status, body = _request(server, "/search?q=blocked&format=json")
    assert status == expected_status
    assert body["error"]["code"] == code
    # One request, one upstream attempt: no retry loop behind the gateway's back.
    assert calls == ["blocked"]


def test_unexpected_backend_exception_still_answers_json(server, monkeypatch):
    def boom(query):
        raise ValueError("unexpected")

    monkeypatch.setattr(serve, "search", boom)
    status, body = _request(server, "/search?q=x&format=json")
    # classify() turns it into UPSTREAM_BROKEN, and the listener stays up.
    assert status == 502
    assert body["error"]["code"] == UPSTREAM_BROKEN
    assert "unexpected" in body["error"]["message"]
    assert _request(server, "/search?q=again&format=json")[0] == 502


def test_search_calls_only_the_read_only_web_search_action(monkeypatch):
    captured = {}

    def fake_run_action(channel, action_name, params, *, timeout, only_backend=None):
        captured.update(
            channel=channel.name, action=action_name, params=params, timeout=timeout, backend=only_backend
        )
        return _ok([])

    monkeypatch.setattr(dispatch, "run_action", fake_run_action)
    envelope = serve.search("read only please")
    assert envelope["ok"] is True
    assert captured["channel"] == "web"
    assert captured["action"] == "search"
    assert captured["params"] == {"query": "read only please", "limit": serve.DEFAULT_LIMIT}
    assert captured["backend"] is None
    assert captured["timeout"] == serve.SEARCH_TIMEOUT


def test_default_listener_is_loopback():
    assert serve.DEFAULT_HOST == "127.0.0.1"
    httpd = serve.build_server(serve.DEFAULT_HOST, 0)
    try:
        assert serve.url(httpd).startswith("http://127.0.0.1:")
        assert serve.url(httpd).endswith("/search")
    finally:
        httpd.server_close()


def test_cli_requires_the_searxng_mode(capsys):
    assert cli._cmd_serve(["--port", "8081"]) == 1
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert payload["ok"] is False
    assert payload["error"]["code"] == BAD_INPUT
    assert "serve --searxng" in payload["error"]["message"]


def test_cli_rejects_an_out_of_range_port(capsys):
    assert cli._cmd_serve(["--searxng", "--port", "70000"]) == 1
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert payload["error"]["code"] == BAD_INPUT


def test_cli_announces_the_url_before_serving(capsys, monkeypatch):
    class FakeServer:
        server_address = ("127.0.0.1", 8099)

        def server_close(self):
            pass

    monkeypatch.setattr(serve, "build_server", lambda host, port: FakeServer())
    monkeypatch.setattr(serve, "serve_forever", lambda httpd: 0)
    assert cli._cmd_serve(["--searxng", "--port", "8099"]) == 0
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert payload["ok"] is True
    assert payload["result"] == {"mode": "searxng", "url": "http://127.0.0.1:8099/search", "channel": "web"}
