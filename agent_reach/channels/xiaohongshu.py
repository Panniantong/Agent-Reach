# -*- coding: utf-8 -*-
"""XiaoHongShu through upstream OpenCLI in the Reach-owned browser."""

from __future__ import annotations

import re
import threading
from typing import Any, Optional
from urllib.parse import parse_qs, urlsplit

from agent_reach.backends.opencli import opencli_call, opencli_items
from agent_reach.runtime.result import (
    BAD_INPUT,
    NOT_FOUND,
    PLATFORM_BLOCKED,
    TIMEOUT,
    UPSTREAM_BROKEN,
    ReachError,
)
from agent_reach.utils.url import host_matches

from .base import Action, Channel, Param

_XHS_LOGIN_HINT = (
    "Run agent-reach login xiaohongshu to open the Agent Reach dedicated browser. "
    "Reach first tries the existing local site login; the user completes any remaining login. Never ask for a password."
)

_XHS_RESTRICTION_PATHS = ("/website-login/error", "/website-login/captcha")
_XHS_SECURITY_ERRORS = (
    "security block",
    "security controls",
    "risk control",
    "blocked the note",
)
_XHS_CODE_RE = re.compile(r"(?<!\d)(30\d{4})(?!\d)")
_RESTRICTION_POLL_INTERVAL = 0.2
_PAGE_TEXT_JS = "(document.body?.innerText || '').slice(0, 1000)"


def _restriction_path(url: str) -> Optional[str]:
    path = urlsplit(url).path.lower().rstrip("/")
    return next((p for p in _XHS_RESTRICTION_PATHS if path == p or path.startswith(p + "/")), None)


def _extract_url_code(url: str) -> Optional[str]:
    query = parse_qs(urlsplit(url).query)
    for key in ("error_code", "code"):
        for value in query.get(key, []):
            candidate = value.strip()
            if re.fullmatch(r"\d{4,8}", candidate):
                return candidate
    return None


def _detect_browser_restriction() -> Optional[tuple[str, Optional[str]]]:
    """Read Xiaohongshu restriction state from the Reach-owned browser only."""
    from agent_reach.runtime import cdp

    targets = cdp._json("/json/list")
    if not isinstance(targets, list):
        return None
    best: Optional[tuple[str, Optional[str]]] = None
    for target in targets:
        if not isinstance(target, dict) or target.get("type") != "page":
            continue
        url = str(target.get("url") or "")
        if not host_matches(url, "xiaohongshu.com"):
            continue
        path = _restriction_path(url)
        if not path:
            continue
        code = _extract_url_code(url)
        target_id = target.get("id")
        if not code and isinstance(target_id, str) and target_id:
            res = cdp.call(
                "Runtime.evaluate",
                {"expression": _PAGE_TEXT_JS, "returnByValue": True},
                target_id=target_id,
            )
            text = ((res or {}).get("result") or {}).get("value")
            if isinstance(text, str):
                match = _XHS_CODE_RE.search(text)
                code = match.group(1) if match else None
        if code:
            return path, code
        best = best or (path, None)
    return best


def _restriction_error(restriction: tuple[str, Optional[str]]) -> ReachError:
    path, code = restriction
    if code:
        return ReachError(PLATFORM_BLOCKED, f"Xiaohongshu security restriction (code {code}) at {path}")
    return ReachError(PLATFORM_BLOCKED, f"Xiaohongshu security restriction at {path}")


class _RestrictionObserver:
    """Observe /website-login/{error,captcha} before OpenCLI parks the tab to about:blank."""

    def __init__(self, poll_interval: Optional[float] = None) -> None:
        self._poll_interval = _RESTRICTION_POLL_INTERVAL if poll_interval is None else poll_interval
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._found: Optional[tuple[str, Optional[str]]] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def found(self) -> Optional[tuple[str, Optional[str]]]:
        with self._lock:
            return self._found

    def _run(self) -> None:
        delay = self._poll_interval
        while not self._stop.wait(delay):
            try:
                info = _detect_browser_restriction()
            except Exception:  # noqa: BLE001 - diagnostic observer must never break a query
                continue
            if not info:
                delay = self._poll_interval
                continue
            with self._lock:
                current = self._found
                if current is None or (current[1] is None and info[1] is not None):
                    current = info
                    self._found = info
                if current[1] is not None:
                    return
            delay = min(delay * 2, self._poll_interval * 10)

    def __enter__(self) -> _RestrictionObserver:
        self._thread = threading.Thread(target=self._run, name="xhs-restriction-watch", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)


class XiaoHongShuChannel(Channel):
    name = "xiaohongshu"
    description = "小红书笔记"

    level = "optional"
    login_url = "https://www.xiaohongshu.com/explore"
    tools = ("opencli",)
    prereqs = ("node", "chrome")

    def setup_problems(self):
        from agent_reach.runtime.browser_binding import setup_problems

        return setup_problems(self.name)

    actions = (
        Action(
            "search",
            "Search notes",
            (
                Param("query", "what to search for"),
                Param("limit", "max results", required=False, type=int, default=5),
            ),
            (("opencli", "_opencli_search"),),
            live_test={"query": "咖啡", "limit": 2},
            public_web=("xiaohongshu.com/explore/", "xiaohongshu.com/search_result/", "xhslink.com/"),
        ),
        Action(
            "read",
            "Read a note (full link including xsec_token, as returned by search)",
            (Param("target", "full note link with xsec_token"),),
            (("opencli", "_opencli_read"),),
            public_web=("xiaohongshu.com/explore/", "xiaohongshu.com/search_result/", "xhslink.com/"),
        ),
        Action(
            "comments",
            "Read loaded comments and replies from a note; not an exhaustive export",
            (Param("target", "full note link with xsec_token"),
             Param("limit", "max top-level comments (1..50); loaded replies are included",
                   required=False, type=int, default=20)),
            (("opencli", "_opencli_comments"),),
            timeout=60,
        ),
    )

    def can_handle(self, url: str) -> bool:
        return host_matches(url, "xiaohongshu.com", "xhslink.com")

    # ── unified entry backends ──

    @staticmethod
    def _resolve_restriction(
        observed: Optional[tuple[str, Optional[str]]],
    ) -> Optional[tuple[str, Optional[str]]]:
        if observed and observed[1]:
            return observed
        return _detect_browser_restriction() or observed

    def _raise_if_restricted(self, observed: Optional[tuple[str, Optional[str]]]) -> None:
        restriction = self._resolve_restriction(observed)
        if restriction:
            raise _restriction_error(restriction)

    def _call_opencli(
        self, args: list[str], *, timeout: float
    ) -> tuple[Any, Optional[tuple[str, Optional[str]]]]:
        rows: Any = None
        caught: Optional[ReachError] = None
        with _RestrictionObserver() as observer:
            try:
                rows = opencli_call(self.name, args, timeout=timeout, login_hint=_XHS_LOGIN_HINT)
            except ReachError as exc:
                caught = exc
        if caught is not None:
            if caught.code in {UPSTREAM_BROKEN, TIMEOUT, PLATFORM_BLOCKED}:
                restriction = self._resolve_restriction(observer.found)
                if restriction:
                    code = restriction[1]
                    if caught.code == PLATFORM_BLOCKED and (not code or code in caught.message):
                        raise caught
                    raise _restriction_error(restriction) from None
                if caught.code != PLATFORM_BLOCKED and any(p in caught.message.lower() for p in _XHS_SECURITY_ERRORS):
                    raise ReachError(PLATFORM_BLOCKED, caught.message) from None
            raise caught
        return rows, observer.found

    def _opencli_search(self, *, query: str, limit: int, timeout: float) -> list:
        rows, restriction = self._call_opencli(["search", query, "--limit", str(limit)], timeout=timeout)
        items = opencli_items(rows)[:limit]
        if not items:
            self._raise_if_restricted(restriction)
            raise ReachError(
                UPSTREAM_BROKEN,
                "OpenCLI finished but returned no notes",
            )
        return items

    def _opencli_read(self, *, target: str, timeout: float) -> list:
        url = str(target).strip()
        if not host_matches(url, "xiaohongshu.com", "xhslink.com"):
            raise ReachError(BAD_INPUT, "target must be a full Xiaohongshu note link including xsec_token")
        rows, restriction = self._call_opencli(["note", url], timeout=timeout)
        # OpenCLI 2.0 wraps the rows as {"ok": true, "data": [...]}; older versions return the list.
        if isinstance(rows, dict) and isinstance(rows.get("data"), list):
            rows = rows["data"]
        if isinstance(rows, list) and rows and all(isinstance(r, dict) and "field" in r and "value" in r for r in rows):
            note = {r["field"]: r["value"] for r in rows}
            note["url"] = url
            rows = [note]
        items = opencli_items(rows)
        if not items:
            self._raise_if_restricted(restriction)
            raise ReachError(NOT_FOUND, "note not found")
        return items[:1]

    def validate_params(self, action, params):
        if action == "comments":
            self._validate_comments(params["target"], params["limit"])

    @staticmethod
    def _validate_comments(target, limit):
        try:
            parsed = urlsplit(str(target).strip())
            if (not host_matches(str(target).strip(), "xiaohongshu.com") or parsed.scheme != "https"
                    or parsed.username or parsed.password or parsed.port not in (None, 443)
                    or not re.fullmatch(r"/(?:explore|search_result)/[A-Za-z0-9_-]+", parsed.path)):
                raise ValueError("Expected a direct note URL")
        except (ValueError, TypeError):
            raise ReachError(BAD_INPUT, "target must be a direct Xiaohongshu note URL") from None
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ReachError(BAD_INPUT, "limit must be between 1 and 50 top-level comments")

    def _opencli_comments(self, *, target, limit, timeout):
        self._validate_comments(target, limit)
        rows, restriction = self._call_opencli(
            ["comments", str(target).strip(), "--limit", str(limit), "--with-replies", "true"],
            timeout=timeout,
        )
        items = opencli_items(rows)
        if not items:
            self._raise_if_restricted(restriction)
        for item in items:
            item["url"] = str(target).strip()
            raw = dict(item.get("raw") or {})
            raw.update(content_scope="loaded_comments", exhaustive=False)
            item["raw"] = raw
        return items
