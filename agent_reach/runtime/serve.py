# -*- coding: utf-8 -*-
"""Read-only SearXNG-compatible HTTP front end (`agent-reach serve --searxng`).

Gateways such as Magpie can point their "web search" setting at this listener
and use Agent Reach as a search backend without speaking MCP. Only the
read-only `search` action of one channel is exposed: nothing here logs in,
writes, or repeats a failed request, and a platform that answers RATE_LIMITED
or PLATFORM_BLOCKED comes back as a plain HTTP error so the caller stops.
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional, cast
from urllib.parse import parse_qs, urlsplit

from agent_reach.channels import get_channel

from . import dispatch
from .result import (
    BAD_INPUT,
    NEED_LOGIN,
    NEED_SETUP,
    NOT_FOUND,
    PLATFORM_BLOCKED,
    RATE_LIMITED,
    TIMEOUT,
    UPSTREAM_BROKEN,
    ReachError,
    classify,
)

#: The only capability this server exposes: the read-only search of `web`.
SEARCH_CHANNEL = "web"
SEARCH_ACTION = "search"

#: Loopback only unless the user asks for another address explicitly.
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080
DEFAULT_LIMIT = 10
SEARCH_TIMEOUT = 30.0

#: Upstream failure code -> HTTP status. SearXNG clients only look at the
#: status, while `error.code` keeps the Agent Reach meaning for the gateway.
STATUS_BY_CODE = {
    BAD_INPUT: 400,
    NEED_LOGIN: 403,
    PLATFORM_BLOCKED: 403,
    NOT_FOUND: 404,
    RATE_LIMITED: 429,
    UPSTREAM_BROKEN: 502,
    NEED_SETUP: 503,
    TIMEOUT: 504,
}


def search(query: str, *, limit: int = DEFAULT_LIMIT, timeout: float = SEARCH_TIMEOUT) -> Dict[str, Any]:
    """Run one read-only search and return the unified envelope."""
    channel = get_channel(SEARCH_CHANNEL)
    if channel is None:
        raise ReachError(NEED_SETUP, f"the {SEARCH_CHANNEL} channel is not available")
    return dispatch.run_action(
        channel, SEARCH_ACTION, {"query": query, "limit": limit}, timeout=timeout
    )


def searxng_payload(query: str, envelope: Dict[str, Any]) -> Dict[str, Any]:
    """Shape the envelope as the SearXNG JSON result a gateway expects."""
    results = []
    for item in envelope.get("items") or []:
        url = item.get("url")
        if not url:
            continue
        results.append(
            {
                "url": url,
                "title": item.get("title") or "",
                "content": item.get("text") or "",
            }
        )
    return {"query": query, "number_of_results": len(results), "results": results}


def _error_payload(code: str, message: str) -> Dict[str, Any]:
    return {"error": {"code": code, "message": message}}


def _failure(envelope: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The envelope's error object, or None when the search succeeded."""
    error = envelope.get("error")
    if not envelope.get("ok") or error:
        return error if isinstance(error, dict) else {"code": UPSTREAM_BROKEN, "message": "search failed"}
    return None


class _Handler(BaseHTTPRequestHandler):
    server_version = "AgentReach"
    protocol_version = "HTTP/1.0"

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler naming
        try:
            self._serve_search()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler naming
        self._send_json(405, _error_payload(BAD_INPUT, "only GET is supported"))

    def _serve_search(self) -> None:
        parts = urlsplit(self.path)
        if parts.path not in ("/search", "/search/"):
            self._send_json(404, _error_payload(NOT_FOUND, f"unknown path: {parts.path}; use /search"))
            return
        params = parse_qs(parts.query, keep_blank_values=True)
        fmt = (params.get("format") or ["json"])[0].strip().lower()
        if fmt != "json":
            self._send_json(
                400, _error_payload(BAD_INPUT, f"unsupported format '{fmt}'; only format=json is served")
            )
            return
        query = (params.get("q") or [""])[0].strip()
        if not query:
            self._send_json(400, _error_payload(BAD_INPUT, "missing required parameter: q"))
            return
        try:
            envelope = search(query)
        except ReachError as exc:
            self._send_json(STATUS_BY_CODE.get(exc.code, 502), _error_payload(exc.code, exc.message))
            return
        except Exception as exc:  # noqa: BLE001 - a backend failure must not kill the listener
            err = classify(exc)
            self._send_json(STATUS_BY_CODE.get(err.code, 502), _error_payload(err.code, err.message))
            return
        failure = _failure(envelope)
        if failure is not None:
            code = str(failure.get("code") or UPSTREAM_BROKEN)
            message = str(failure.get("message") or "search failed")
            self._send_json(STATUS_BY_CODE.get(code, 502), _error_payload(code, message))
            return
        self._send_json(200, searxng_payload(query, envelope))

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def build_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> _Server:
    """Bind the listener first so an address problem is reported before "ok"."""
    return _Server((host, port), _Handler)


def url(server: _Server) -> str:
    # server_address is typed as (bytes | str, ...) for AF_UNIX handlers; a TCP listener is always (str, int).
    host = cast(str, server.server_address[0])
    port = server.server_address[1]
    return f"http://{host}:{port}/search"


def serve_forever(server: _Server) -> int:
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
