# -*- coding: utf-8 -*-
"""Douyin (抖音) — Douyin Open Platform's official douyin-open-cli.

Every call needs a Douyin login: the user scans a QR code with the Douyin app
(`agent-reach login douyin`). The CLI keeps that login under
~/.agent-reach/sessions/douyin-open-cli/ (see runtime.sessions.session_env).
Only read commands are used; the CLI's write commands (publish, comment, avatar)
are never called.
"""

import json
import re
import urllib.request
from typing import Any, Optional

from agent_reach.runtime.result import (
    BAD_INPUT,
    NEED_LOGIN,
    NOT_FOUND,
    RATE_LIMITED,
    TIMEOUT,
    UPSTREAM_BROKEN,
    ReachError,
    make_item,
    unix_to_iso,
)
from agent_reach.runtime.run import CommandFailed, run_cmd
from agent_reach.runtime.sessions import session_env
from agent_reach.utils.url import host_matches

from .base import Action, Channel, Param

_CLI = "douyin-open-cli"
_LOGIN_HINT = (
    "Douyin needs the user's own login. Run `agent-reach login douyin`, show the returned "
    "qr_image to the user, let them scan it with the Douyin app and confirm, then run "
    "`agent-reach login douyin` again. Never log in on their behalf."
)
_ID_RE = re.compile(r"(?:/video/|/note/|modal_id=|vid=)(\d{8,20})")
_DAYS = (0, 1, 7, 180)
_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15"


def _cli(args: list, timeout: float) -> Any:
    """Run douyin-open-cli and return the platform's `data`; map errors to unified codes."""
    try:
        out = run_cmd([_CLI, *args], timeout=timeout, env=session_env(_CLI), label=_CLI)
    except CommandFailed as exc:
        out = exc.stdout
        if "{" not in out:
            raise
    try:
        payload = json.loads(out[out.index("{"):])
    except ValueError:
        raise ReachError(UPSTREAM_BROKEN, "douyin-open-cli returned unreadable output") from None
    if not payload.get("ok"):
        err = payload.get("error") or {}
        code = str(err.get("code", ""))
        message = str(err.get("message") or "douyin-open-cli failed")[:500]
        if code.startswith("AUTH"):
            raise ReachError(NEED_LOGIN, message, hint=_LOGIN_HINT)
        if "TIMEOUT" in code:
            raise ReachError(TIMEOUT, message)
        if "RATE" in code or "LIMIT" in code or err.get("http_status") == 429:
            raise ReachError(RATE_LIMITED, message)
        raise ReachError(UPSTREAM_BROKEN, message)
    data = payload.get("data") or {}
    # OpenAPI answers carry their own err_no around `data` (comment list wraps it
    # in `result`); local commands such as auth return their fields directly.
    body = data.get("result", data) if isinstance(data, dict) else {}
    if not isinstance(body, dict) or "err_no" not in body:
        return data
    if body["err_no"] != 0:
        raise ReachError(UPSTREAM_BROKEN, f"Douyin error {body['err_no']}: {body.get('err_msg')}"[:500])
    return body.get("data") or {}


def _video_id(target: str, timeout: float) -> str:
    """Numeric video id from an id, a douyin.com link, or a v.douyin.com short link."""
    t = str(target).strip()
    if t.isdigit():
        return t
    m = _ID_RE.search(t)
    if m:
        return m.group(1)
    url = t if "://" in t else f"https://{t}"
    # Resolve only real Douyin short links; never fetch arbitrary hosts.
    if host_matches(url, "v.douyin.com"):
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": _UA})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            m = _ID_RE.search(resp.geturl())
        if m:
            return m.group(1)
    raise ReachError(BAD_INPUT, "target must be a Douyin video id or a douyin.com / v.douyin.com video link")


def _url(vid: Any) -> Optional[str]:
    return f"https://www.douyin.com/video/{vid}" if vid else None


def _search_item(v: dict) -> dict:
    return make_item(
        title=v.get("title"),
        url=_url(v.get("item_id")),
        author=v.get("nickname"),
        published_at=unix_to_iso(v.get("create_time")),
        text=v.get("title"),
        raw={"item_id": v.get("item_id"), "duration_ms": v.get("duration"),
             "digg_count": (v.get("statistics") or {}).get("digg_count")},
    )


class DouyinChannel(Channel):
    name = "douyin"
    description = "抖音视频搜索、作品文字和评论"

    level = "default"
    session = _CLI
    #: Human terminal login; agents get the QR image through sync_login instead.
    login_argv = (_CLI, "auth", "login")
    tools = (_CLI,)
    actions = (
        Action(
            "search",
            "Search videos (needs the user's Douyin login)",
            (
                Param("query", "what to search for"),
                Param("limit", "max results", required=False, type=int, default=5),
                Param("days", "only videos from the last 1, 7 or 180 days (0 = any)", required=False, type=int, default=0),
            ),
            ((_CLI, "_search"),),
            live_test={"query": "咖啡", "limit": 2},
        ),
        Action(
            "read",
            "Video caption, author, stats and Douyin's full video text (speech and on-screen text, when it has one)",
            (Param("target", "video id or douyin.com / v.douyin.com link"),),
            ((_CLI, "_read"),),
            live_test={"target": "7700892208563868239"},
        ),
        Action(
            "comments",
            "Top-level comments of a video",
            (
                Param("target", "video id or douyin.com / v.douyin.com link"),
                Param("limit", "max comments (1..50)", required=False, type=int, default=20),
            ),
            ((_CLI, "_comments"),),
            live_test={"target": "7700892208563868239", "limit": 3},
        ),
    )

    def can_handle(self, url: str) -> bool:
        return host_matches(url, "douyin.com", "iesdouyin.com")

    def validate_params(self, action: str, params: dict) -> None:
        if params.get("days") not in (None, *_DAYS):
            raise ReachError(BAD_INPUT, "days must be 0, 1, 7 or 180")
        if action == "comments" and not 1 <= int(params.get("limit") or 20) <= 50:
            raise ReachError(BAD_INPUT, "limit must be between 1 and 50")

    def sync_login(self) -> Optional[dict]:
        """QR login without blocking: return the QR image, finish it on the next call."""
        timeout = 60
        status = _cli(["auth", "status"], timeout) or {}
        if status.get("logged_in"):
            return {"logged_in": True}
        try:
            data = _cli(["auth", "login", "--complete"], timeout) or {}
        except ReachError:
            data = {}  # nothing pending, or the QR code expired
        if data.get("status") not in ("success", "pending"):
            data = _cli(["auth", "login", "--begin"], timeout) or {}
        if data.get("status") == "success":
            return {"logged_in": True}
        if data.get("status") != "pending" or not data.get("qr_image_path"):
            raise ReachError(UPSTREAM_BROKEN, "douyin-open-cli did not return a login QR code")
        return {
            "logged_in": False,
            "qr_image": data["qr_image_path"],
            "expires_at": data.get("expires_at"),
            "next": ("Show qr_image to the user. They scan it with the Douyin app and confirm; "
                     "then run `agent-reach login douyin` again to finish."),
        }

    # ── backends ──

    def _search(self, *, query: str, limit: int, days: int = 0, timeout: float) -> list:
        data = _cli(["search", "video", "--keyword", query, "--count", str(limit),
                     "--publish-time", str(days or 0)], timeout)
        return [_search_item(v) for v in (data.get("video_list") or [])[:limit] if isinstance(v, dict)]

    def _read(self, *, target: str, timeout: float) -> list:
        vid = _video_id(target, timeout)
        data = _cli(["video", "get", "--video-id", vid], timeout)
        info = (data.get("VideoInfo") or {}).get(vid)
        if not info:
            raise ReachError(NOT_FOUND, f"Douyin video {vid} does not exist or is not visible")
        item = info.get("ItemInfo") or {}
        base = item.get("BaseInfo") or {}
        stats = item.get("StatisticsInfo") or {}
        # RelatedUserInfo is keyed "<video id>.<user id>"; the author's OpenId matches OpenUserId.
        users = [u.get("BaseInfo") or {} for u in (info.get("RelatedUserInfo") or {}).values() if isinstance(u, dict)]
        author = next((u for u in users if u.get("OpenId") == base.get("OpenUserId")), {})
        caption = base.get("Desc") or base.get("Caption") or base.get("ItemTitle")
        text = (_cli(["video", "text", "--video-id", vid], timeout).get("high_quality_text") or "").strip()
        return [make_item(
            title=caption,
            url=_url(vid),
            author=author.get("Nickname"),
            published_at=unix_to_iso(base.get("CreateTime")),
            text=text or caption,
            raw={"item_id": vid, "full_text": bool(text), "author_unique_id": author.get("UniqueId"),
                 "digg_count": stats.get("DiggCountI64"), "comment_count": stats.get("CommentCountI64"),
                 "share_count": stats.get("ShareCountI64"), "collect_count": stats.get("CollectCount")},
        )]

    def _comments(self, *, target: str, limit: int, timeout: float) -> list:
        vid = _video_id(target, timeout)
        data = _cli(["comment", "list", "--video-id", vid, "--page-size", str(limit)], timeout)
        return [make_item(
            title=None,
            url=_url(vid),
            author=(c.get("user") or {}).get("nickname"),
            published_at=unix_to_iso(c.get("create_time")),
            text=c.get("text"),
            raw={"cid": c.get("cid"), "digg_count": c.get("digg_count"), "total": data.get("total")},
        ) for c in (data.get("comments") or [])[:limit] if isinstance(c, dict)]
