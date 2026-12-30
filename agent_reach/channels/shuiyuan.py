# -*- coding: utf-8 -*-
"""SJTU Shuiyuan (上海交通大学水源社区) — read-only Discourse JSON API channel.

Uses the Agent Reach dedicated browser solely for the user's jAccount login
(`agent-reach login shuiyuan`), then reads `shuiyuan.sjtu.edu.cn` session
cookies (from live CDP when the browser is open, or saved `session.json` when
closed) to query Discourse's native read-only JSON endpoints directly.
"""

from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.request
from typing import Any, List, Optional, Tuple
from urllib.parse import urlencode, urlsplit

from agent_reach.runtime.result import (
    BAD_INPUT,
    NEED_LOGIN,
    NOT_FOUND,
    RATE_LIMITED,
    UPSTREAM_BROKEN,
    ReachError,
    make_item,
)
from agent_reach.utils.url import host_matches

from .base import Action, Channel, Param

_BASE_URL = "https://shuiyuan.sjtu.edu.cn"
_HOST = "shuiyuan.sjtu.edu.cn"
_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/145.0.0.0 Safari/537.36"
)
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_DEFAULT_HTTP_TIMEOUT = 15.0
_VALID_ORDERS = frozenset({"", "relevance", "latest", "likes", "views", "latest_topic"})

_SHUIYUAN_LOGIN_HINT = (
    "Run `agent-reach login shuiyuan` to open https://shuiyuan.sjtu.edu.cn/login "
    "in the Agent Reach browser and complete SJTU jAccount sign-in yourself "
    "(or `agent-reach login shuiyuan --import-existing` if already signed in on Chrome). "
    "Never ask for a password."
)

# Discourse topic URLs: /t/topic/<id>, /t/topic/<id>/<post>, /t/<slug>/<id>, /t/<slug>/<id>/<post>
_TOPIC_PATH_RE = re.compile(r"^/t/(?:[^/]+/)?(\d+)(?:/(\d+))?/?$")


class _SameOriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse redirects that leave https://shuiyuan.sjtu.edu.cn so cookies never leak."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if parsed.scheme.lower() != "https" or (parsed.hostname or "").lower() != _HOST:
            raise ReachError(
                NEED_LOGIN,
                "Shuiyuan redirected off-site (login required)",
                hint=_SHUIYUAN_LOGIN_HINT,
            )
        if parsed.path.startswith("/login") or parsed.path.startswith("/auth/"):
            raise ReachError(
                NEED_LOGIN,
                "Shuiyuan redirected to login",
                hint=_SHUIYUAN_LOGIN_HINT,
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _validate_api_url(url: str) -> None:
    """Allow only HTTPS requests targeting shuiyuan.sjtu.edu.cn."""
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("invalid Shuiyuan URL") from exc
    if (
        parsed.scheme.lower() != "https"
        or (parsed.hostname or "").lower() != _HOST
        or port not in {None, 443}
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("only https://shuiyuan.sjtu.edu.cn is allowed")


def _parse_topic_target(target: str) -> Tuple[int, Optional[int]]:
    """Parse a Shuiyuan topic link or numeric topic id into (topic_id, post_number)."""
    raw = str(target).strip()
    if raw.isdigit():
        tid = int(raw)
        if tid > 0:
            return tid, None
        raise ReachError(BAD_INPUT, "topic id must be a positive integer")
    if not host_matches(raw, _HOST):
        raise ReachError(
            BAD_INPUT,
            "target must be a Shuiyuan topic URL (https://shuiyuan.sjtu.edu.cn/t/topic/<id>) or numeric id",
        )
    parsed = urlsplit(raw)
    if parsed.scheme.lower() != "https" or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ReachError(BAD_INPUT, "target must be a clean https://shuiyuan.sjtu.edu.cn/t/... topic URL")
    match = _TOPIC_PATH_RE.match(parsed.path)
    if not match:
        raise ReachError(
            BAD_INPUT,
            "target must be a Shuiyuan topic URL (e.g. https://shuiyuan.sjtu.edu.cn/t/topic/12345)",
        )
    topic_id = int(match.group(1))
    post_num = int(match.group(2)) if match.group(2) else None
    return topic_id, post_num


def _html_to_text(cooked: str) -> str:
    """Convert Discourse rendered HTML (`cooked`) into clean readable plain text."""
    if not cooked:
        return ""
    text = str(cooked)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(?:p|div|li|blockquote|h[1-6]|tr|pre)>", "\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "- ", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).replace("\xa0", " ")
    lines = [line.strip() for line in text.splitlines()]
    collapsed: List[str] = []
    blank = False
    for line in lines:
        if not line:
            if not blank and collapsed:
                collapsed.append("")
            blank = True
        else:
            collapsed.append(line)
            blank = False
    return "\n".join(collapsed).strip()


def _cookies_from_browser_or_snapshot() -> List[dict]:
    """Read unexpired shuiyuan.sjtu.edu.cn cookies from live CDP or saved session.json."""
    from agent_reach.runtime import browser, cdp

    now = time.time()
    rows: List[dict] = []
    if browser.is_running():
        rows = cdp.cookies(_HOST)
    if not rows:
        rows = [
            c for c in browser._load_saved_cookies()
            if cdp.domain_matches(str(c.get("domain", "")), _HOST)
        ]
    return [c for c in rows if browser._cookie_unexpired(c, now) and c.get("name")]


def _build_cookie_header(cookies: List[dict]) -> str:
    # Deduplicate by cookie name (later / more-specific entries win).
    jar = {str(c["name"]): str(c.get("value", "")) for c in cookies if c.get("name")}
    return "; ".join(f"{k}={v}" for k, v in jar.items())


def _has_auth_cookie(cookies: List[dict]) -> bool:
    names = {str(c.get("name", "")) for c in cookies}
    return "_t" in names


def _resolve_cookie_header() -> str:
    """Return a Cookie header containing Discourse auth cookies, reusing Chrome once if needed."""
    cookies = _cookies_from_browser_or_snapshot()
    if _has_auth_cookie(cookies):
        return _build_cookie_header(cookies)
    # Try one-time local browser reuse if configured/available without popping a window.
    try:
        from agent_reach.runtime import session_reuse

        session_reuse.prepare("shuiyuan")
        cookies = _cookies_from_browser_or_snapshot()
    except ReachError:
        pass
    if not _has_auth_cookie(cookies):
        raise ReachError(
            NEED_LOGIN,
            "No logged-in Shuiyuan session found",
            hint=_SHUIYUAN_LOGIN_HINT,
        )
    return _build_cookie_header(cookies)


def _get_json(path: str, *, params: Optional[dict] = None, timeout: float = _DEFAULT_HTTP_TIMEOUT) -> Any:
    """Perform an authenticated read-only GET against Shuiyuan's Discourse JSON API."""
    url = f"{_BASE_URL}{path}"
    if params:
        url = f"{url}?{urlencode(params)}"
    _validate_api_url(url)
    cookie_header = _resolve_cookie_header()
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": _UA,
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": f"{_BASE_URL}/",
            "Cookie": cookie_header,
        },
        method="GET",
    )
    opener = urllib.request.build_opener(_SameOriginRedirectHandler())
    try:
        with opener.open(req, timeout=min(float(timeout), 30.0)) as resp:
            raw = resp.read(_MAX_RESPONSE_BYTES + 1)
    except ReachError:
        raise
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read(4096).decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
        if exc.code == 429:
            raise ReachError(RATE_LIMITED, "Shuiyuan rate limit exceeded (HTTP 429)") from None
        if exc.code in (401, 403):
            if "not_logged_in" in body or "需要登录" in body or exc.code == 401:
                raise ReachError(
                    NEED_LOGIN,
                    "Shuiyuan session is missing or expired (HTTP 403 not_logged_in)",
                    hint=_SHUIYUAN_LOGIN_HINT,
                ) from None
            raise ReachError(
                UPSTREAM_BROKEN,
                f"Shuiyuan denied access to this resource (HTTP {exc.code})",
            ) from None
        if exc.code == 404:
            raise ReachError(NOT_FOUND, "Shuiyuan resource not found (HTTP 404)") from None
        raise ReachError(UPSTREAM_BROKEN, f"Shuiyuan returned HTTP {exc.code}") from None
    except TimeoutError:
        raise ReachError(UPSTREAM_BROKEN, "Shuiyuan request timed out") from None
    except OSError as exc:
        raise ReachError(UPSTREAM_BROKEN, f"Shuiyuan network error: {exc}") from None

    if len(raw) > _MAX_RESPONSE_BYTES:
        raise ReachError(UPSTREAM_BROKEN, "Shuiyuan API response exceeded safety limit")
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        raise ReachError(
            UPSTREAM_BROKEN,
            "Shuiyuan returned a non-JSON response (session may require re-login)",
            hint=_SHUIYUAN_LOGIN_HINT,
        ) from None


def _topic_url(topic_id: Any, post_number: Optional[int] = None) -> str:
    if post_number and int(post_number) > 1:
        return f"{_BASE_URL}/t/topic/{topic_id}/{int(post_number)}"
    return f"{_BASE_URL}/t/topic/{topic_id}"


class ShuiyuanChannel(Channel):
    name = "shuiyuan"
    description = "上海交通大学水源社区（Discourse 论坛搜索与读帖）"

    level = "optional"
    login_url = "https://shuiyuan.sjtu.edu.cn/login"
    domains = ("shuiyuan.sjtu.edu.cn",)

    actions = (
        Action(
            "search",
            "Search Shuiyuan topics and posts (supports Discourse syntax like #category or after:YYYY-MM-DD)",
            (
                Param("query", "search keywords"),
                Param("limit", "max topics (1..50)", required=False, type=int, default=10),
                Param(
                    "order",
                    "sort order: relevance | latest | likes | views | latest_topic",
                    required=False,
                    type=str,
                    default="",
                ),
            ),
            (("shuiyuan-api", "_api_search"),),
            live_test={"query": "实习", "limit": 3},
        ),
        Action(
            "read",
            "Read a Shuiyuan topic and its replies",
            (
                Param("target", "Shuiyuan topic URL or numeric topic id"),
                Param("limit", "max posts including OP (1..50)", required=False, type=int, default=20),
            ),
            (("shuiyuan-api", "_api_read"),),
        ),
        Action(
            "latest",
            "List latest topics across Shuiyuan or within a category",
            (
                Param("category", "optional category slug or numeric id", required=False, type=str, default=""),
                Param("limit", "max topics (1..50)", required=False, type=int, default=10),
            ),
            (("shuiyuan-api", "_api_latest"),),
            live_test={"limit": 3},
        ),
        Action(
            "categories",
            "List accessible Shuiyuan categories (name, slug, id)",
            (Param("limit", "max categories (1..200)", required=False, type=int, default=50),),
            (("shuiyuan-api", "_api_categories"),),
            live_test={"limit": 5},
        ),
    )

    def can_handle(self, url: str) -> bool:
        return host_matches(url, _HOST)

    def validate_params(self, action: str, params: dict) -> None:
        limit = params.get("limit")
        if action in {"search", "read", "latest"} and isinstance(limit, int) and not (1 <= limit <= 50):
            raise ReachError(BAD_INPUT, "limit must be between 1 and 50")
        if action == "categories" and isinstance(limit, int) and not (1 <= limit <= 200):
            raise ReachError(BAD_INPUT, "limit must be between 1 and 200")
        if action == "search":
            order = str(params.get("order") or "").strip().lower()
            if order not in _VALID_ORDERS:
                raise ReachError(
                    BAD_INPUT,
                    "order must be one of: relevance, latest, likes, views, latest_topic",
                )
        elif action == "read":
            _parse_topic_target(params["target"])

    # ── unified entry backends ──

    def _api_search(self, *, query: str, limit: int, order: str, timeout: float) -> list:
        q = str(query).strip()
        ord_clean = str(order or "").strip().lower()
        if ord_clean and ord_clean != "relevance" and not re.search(r"(?:^|\s)order:\S+", q):
            q = f"{q} order:{ord_clean}"
        data = _get_json("/search.json", params={"q": q}, timeout=timeout)
        topics_by_id = {
            t["id"]: t
            for t in (data.get("topics") or [])
            if isinstance(t, dict) and t.get("id") is not None
        }
        posts = [p for p in (data.get("posts") or []) if isinstance(p, dict)]

        items: List[dict] = []
        seen_topics: set[int] = set()
        for post in posts:
            tid = post.get("topic_id")
            if tid is None or tid in seen_topics:
                continue
            seen_topics.add(tid)
            topic = topics_by_id.get(tid, {})
            post_num = post.get("post_number")
            title = topic.get("title") or f"Topic {tid}"
            author = post.get("username") or post.get("name") or None
            blurb = _html_to_text(post.get("blurb") or "")
            published = post.get("created_at") or topic.get("created_at")
            raw = {
                "topic_id": tid,
                "post_number": post_num,
                "category_id": topic.get("category_id"),
                "tags": topic.get("tags") or [],
                "posts_count": topic.get("posts_count"),
                "reply_count": topic.get("reply_count"),
                "like_count": topic.get("like_count") if topic.get("like_count") is not None else post.get("like_count"),
                "views": topic.get("views"),
                "last_posted_at": topic.get("last_posted_at"),
                "blurb": blurb,
            }
            items.append(
                make_item(
                    title=title,
                    url=_topic_url(tid, post_num),
                    author=author,
                    published_at=published,
                    text=blurb or title,
                    raw=raw,
                )
            )
            if len(items) >= limit:
                break

        # Fallback if Discourse returns topics without matching post snippets.
        if len(items) < limit:
            for tid, topic in topics_by_id.items():
                if tid in seen_topics:
                    continue
                seen_topics.add(tid)
                items.append(
                    make_item(
                        title=topic.get("title") or f"Topic {tid}",
                        url=_topic_url(tid),
                        published_at=topic.get("created_at"),
                        text=topic.get("title") or "",
                        raw={
                            "topic_id": tid,
                            "category_id": topic.get("category_id"),
                            "tags": topic.get("tags") or [],
                            "posts_count": topic.get("posts_count"),
                            "views": topic.get("views"),
                            "last_posted_at": topic.get("last_posted_at"),
                        },
                    )
                )
                if len(items) >= limit:
                    break

        if not items:
            raise ReachError(
                NOT_FOUND,
                f"No Shuiyuan topics matched: {query}",
                hint="Try shorter keywords or remove restrictive Discourse filters.",
            )
        return items

    def _api_read(self, *, target: str, limit: int, timeout: float) -> list:
        topic_id, post_number = _parse_topic_target(target)
        path = f"/t/{topic_id}/{post_number}.json" if post_number and post_number > 1 else f"/t/{topic_id}.json"
        data = _get_json(path, timeout=timeout)
        if not isinstance(data, dict) or not data.get("id"):
            raise ReachError(NOT_FOUND, f"Shuiyuan topic not found: {topic_id}")
        stream = (data.get("post_stream") or {}).get("posts") or []
        posts = [p for p in stream if isinstance(p, dict)][:limit]
        if not posts:
            raise ReachError(NOT_FOUND, f"Shuiyuan topic {topic_id} has no readable posts")

        first = posts[0]
        chunks: List[str] = []
        for idx, post in enumerate(posts):
            body = _html_to_text(post.get("cooked") or "")
            pnum = post.get("post_number") or (idx + 1)
            who = post.get("username") or post.get("name") or "anonymous"
            stamp = str(post.get("created_at") or "")[:10]
            if idx == 0 and pnum == 1:
                chunks.append(body)
            else:
                chunks.append(f"--- #{pnum} @{who} ({stamp}) ---\n{body}")

        total_posts = data.get("posts_count") or len(stream)
        raw = {
            "topic_id": data.get("id"),
            "category_id": data.get("category_id"),
            "tags": data.get("tags") or [],
            "views": data.get("views"),
            "posts_count": total_posts,
            "like_count": data.get("like_count"),
            "loaded_posts": len(posts),
            "exhaustive": len(posts) >= total_posts,
        }
        return [
            make_item(
                title=data.get("title") or f"Topic {topic_id}",
                url=_topic_url(data.get("id"), post_number),
                author=first.get("username") or first.get("name") or None,
                published_at=data.get("created_at") or first.get("created_at"),
                text="\n\n".join(c for c in chunks if c).strip(),
                raw=raw,
            )
        ]

    def _resolve_category_path(self, category: str, timeout: float) -> str:
        cat = str(category or "").strip()
        if not cat:
            return "/latest.json"
        if cat.isdigit():
            return f"/c/{cat}.json"
        # Resolve slug or Chinese display name via /categories.json.
        data = _get_json("/categories.json", timeout=timeout)
        cats = ((data.get("category_list") or {}).get("categories") or [])
        low = cat.casefold()
        for entry in cats:
            if not isinstance(entry, dict):
                continue
            slug = str(entry.get("slug") or "")
            name = str(entry.get("name") or "")
            cid = entry.get("id")
            if cid is not None and (slug.casefold() == low or name.casefold() == low):
                return f"/c/{slug}/{cid}.json" if slug else f"/c/{cid}.json"
        raise ReachError(
            NOT_FOUND,
            f"Shuiyuan category not found: {cat}",
            hint="Run `agent-reach shuiyuan categories` to list valid category names, slugs, and IDs.",
        )

    def _api_latest(self, *, category: str, limit: int, timeout: float) -> list:
        path = self._resolve_category_path(category, timeout)
        data = _get_json(path, timeout=timeout)
        users_by_id = {
            u["id"]: u.get("username") or u.get("name")
            for u in (data.get("users") or [])
            if isinstance(u, dict) and u.get("id") is not None
        }
        topics = [
            t for t in ((data.get("topic_list") or {}).get("topics") or [])
            if isinstance(t, dict) and t.get("id") is not None
        ]
        items: List[dict] = []
        for topic in topics[:limit]:
            tid = topic["id"]
            posters = topic.get("posters") or []
            author = None
            if posters and isinstance(posters[0], dict):
                author = users_by_id.get(posters[0].get("user_id"))
            excerpt = _html_to_text(topic.get("excerpt") or "")
            meta_line = f"回复 {max(0, int(topic.get('posts_count') or 1) - 1)} · 浏览 {topic.get('views') or 0} · 赞 {topic.get('like_count') or 0}"
            text = f"{excerpt}\n{meta_line}".strip() if excerpt else meta_line
            items.append(
                make_item(
                    title=topic.get("title") or f"Topic {tid}",
                    url=_topic_url(tid),
                    author=author,
                    published_at=topic.get("created_at") or topic.get("last_posted_at"),
                    text=text,
                    raw={
                        "topic_id": tid,
                        "category_id": topic.get("category_id"),
                        "tags": topic.get("tags") or [],
                        "posts_count": topic.get("posts_count"),
                        "views": topic.get("views"),
                        "like_count": topic.get("like_count"),
                        "last_posted_at": topic.get("last_posted_at"),
                    },
                )
            )
        if not items:
            raise ReachError(NOT_FOUND, "No topics returned from Shuiyuan")
        return items

    def _api_categories(self, *, limit: int, timeout: float) -> list:
        data = _get_json("/categories.json", timeout=timeout)
        cats = [
            c for c in ((data.get("category_list") or {}).get("categories") or [])
            if isinstance(c, dict) and c.get("id") is not None
        ]
        items: List[dict] = []
        for cat in cats[:limit]:
            cid = cat["id"]
            slug = str(cat.get("slug") or "")
            name = str(cat.get("name") or slug or cid)
            desc = _html_to_text(cat.get("description_text") or cat.get("description") or "")
            url = f"{_BASE_URL}/c/{slug}/{cid}" if slug else f"{_BASE_URL}/c/{cid}"
            items.append(
                make_item(
                    title=name,
                    url=url,
                    text=desc or f"slug={slug}, id={cid}, topics={cat.get('topic_count', 0)}",
                    raw={
                        "id": cid,
                        "name": name,
                        "slug": slug,
                        "parent_category_id": cat.get("parent_category_id"),
                        "topic_count": cat.get("topic_count"),
                        "description": desc,
                    },
                )
            )
        if not items:
            raise ReachError(NOT_FOUND, "No categories returned from Shuiyuan")
        return items
