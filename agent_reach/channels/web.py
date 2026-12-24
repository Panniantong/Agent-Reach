# -*- coding: utf-8 -*-
"""Web — search (Exa) and read any page (Jina Reader, Exa fallback).

This channel is a fallback: agents that already have working built-in web
search / fetch should use those first.
"""

import http.client
import json
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from agent_reach.backends.browser_page import evaluate_page
from agent_reach.runtime import browser
from agent_reach.runtime.result import (
    BAD_INPUT,
    NOT_FOUND,
    PLATFORM_BLOCKED,
    RATE_LIMITED,
    UPSTREAM_BROKEN,
    ReachError,
    make_item,
)
from agent_reach.runtime.run import http_request
from agent_reach.utils.url import host_matches, normalize_public_http_url

from .base import Action, Channel, Param

_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
_MAX_RESPONSE_BYTES = 5 * 1024 * 1024
_ANTIBOT_SCAN_BYTES = 4096
_EXA_MCP = "https://mcp.exa.ai/mcp"
_JINA_TARGET_STATUS_RE = re.compile(r"^Warning: Target URL returned error (\d{3})\b", re.M)
_EXA_HEADER_RE = re.compile(r"^(Title|URL|Published|Author):\s*(.*)$")
_WECHAT_VERIFY_RE = re.compile(r"^(?:#{1,6}\s*)?环境异常\s+当前环境异常，完成验证后即可继续访问")
_WECHAT_ARTICLE = """(() => {
    if (document.readyState === 'loading') return null;
    const text = document.querySelector('#js_content')?.innerText?.trim();
    const title = document.querySelector('#activity-name')?.innerText?.trim();
    if (text && title) {
        return {text, title, author: document.querySelector('#js_name')?.innerText?.trim(),
            publishedAt: document.querySelector('#publish_time')?.innerText?.trim()};
    }
    const body = (document.body?.innerText || '').trim();
    if (location.pathname === '/mp/wappoc_appmsgcaptcha' ||
        /当前环境异常，完成验证后即可继续访问|请完成安全验证/.test(body)) return {verification: true};
    if (/此内容已被发布者删除|此内容已被删除|该内容已删除|该链接已过期/.test(body)) return {unavailable: true};
    return null;
})()"""
_ZHIHU_VERIFY_TITLE = re.compile(r"^(?:#{1,6}\s*)?安全验证\s*[-–]\s*知乎\s*(?:$|\n)")
_ZHIHU_VERIFY_IMAGE = re.compile(r"^!\[[^\]\n]*\]\(https://www\.zhihu\.com/account/unhuman(?:[?/#)]|$)")
_ZHIHU_VERIFICATION_URLS = (
    "https://www.zhihu.com/account/unhuman",
    "https://www.zhihu.com/signin",
    "https://zhuanlan.zhihu.com/account/unhuman",
)
_ZHIHU_ARTICLE = """(() => {
    if (document.readyState === 'loading') return null;
    const text = document.querySelector('.Post-RichText, .Post-RichTextContainer, article .RichText.ztext')
        ?.innerText?.trim();
    const title = document.querySelector('h1.Post-Title, article h1')?.innerText?.trim();
    if (text && title) {
        const time = document.querySelector('article time, .Post time');
        return {text, title, author: document.querySelector('.Post-Author .UserLink-link, .AuthorInfo-name')
            ?.innerText?.trim(), publishedAt: time?.dateTime};
    }
    if (/^安全验证\\s*[-–]\\s*知乎/.test(document.title)) return {verification: true};
    if (/^知乎 - 404|^404 - 知乎/.test(document.title)) return {unavailable: true};
    return null;
})()"""
_EXA_LIMIT_RE = re.compile(
    r"\b429\b|rate[ _-]?limit|too many requests|\bquota\b|"
    r"(?:usage|request|daily|monthly|free)[ _-]+limit|"
    r"(?:credit|credits|balance).{0,40}(?:exhaust|deplet|insufficient|exceed|reach)|"
    r"(?:out of|insufficient|exhausted).{0,20}credits?",
    re.IGNORECASE,
)


def _exa_error(text: str, rpc_code=None) -> ReachError:
    if rpc_code in (-32602, "-32602"):
        return ReachError(BAD_INPUT, f"Exa rejected the arguments: {text[:300]}")
    if rpc_code in (429, "429") or _EXA_LIMIT_RE.search(text):
        return ReachError(
            RATE_LIMITED, f"Exa: {text[:300]}",
            hint="Exa's hosted search limit was reached. Use the agent's built-in web search or wait before retrying.",
        )
    return ReachError(UPSTREAM_BROKEN, f"Exa: {text[:300]}")


def _is_antibot_page(body: bytes) -> bool:
    """Recognize high-confidence Jina/Cloudflare challenge responses."""
    sample = body[:_ANTIBOT_SCAN_BYTES].decode("utf-8", errors="ignore").casefold()

    jina_captcha_warning = "warning:" in sample and "requiring captcha" in sample
    challenge_structure = any(
        marker in sample
        for marker in (
            "title: just a moment...",
            "## performing security verification",
            "title: attention required! | cloudflare",
        )
    )
    cloudflare_block = "title: attention required! | cloudflare" in sample and (
        "ray id" in sample or "/cdn-cgi/challenge-platform/" in sample
    )
    return (jina_captcha_warning and challenge_structure) or cloudflare_block


#: How Reddit's two block pages open. Posts that quote these lines start differently.
_REDDIT_BLOCK_RE = re.compile(
    r"(?:#{1,6}\s*)?(?:"
    r"you['’]ve been blocked by network security\.\s+"
    r"to continue,\s+log in to your reddit account or use your developer token\b"
    r"|whoa there, pardner!\s+your request has been blocked due to a network policy\.)",
    re.IGNORECASE,
)


def _reject_reddit_block(url: str, text: str) -> None:
    if host_matches(url, "reddit.com", "redd.it") and _REDDIT_BLOCK_RE.match(text.strip()):
        # Final and not UPSTREAM_BROKEN: the reader works, so it must not be paused for other sites.
        raise ReachError(
            PLATFORM_BLOCKED, "Reddit refused this network and returned its block page instead of the post",
            hint="Do not retry. Reddit refused this network; the user can open the post in their own browser.",
        )


def _exa_body(text: str) -> str:
    """Body of Exa's Markdown heading wrapper (`# Title\\nURL: ...\\n\\n<body>`), or raw text."""
    lines = text.lstrip().splitlines()
    if len(lines) < 2 or not lines[0].startswith("# "):
        return text
    i = 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i >= len(lines) or not lines[i].startswith("URL:"):
        return text
    i += 1
    while i < len(lines) and (
        not lines[i].strip()
        or _EXA_HEADER_RE.match(lines[i])
        or lines[i].startswith("Published Date:")
        or lines[i].strip() in ("Highlights:", "Text:")
    ):
        i += 1
    return "\n".join(lines[i:])


def _public_url(target: str) -> str:
    try:
        return normalize_public_http_url(target)
    except ValueError:
        raise ReachError(BAD_INPUT, "target must be a public http(s) URL") from None


def _article_target(target: str) -> tuple[str, str] | None:
    """Recognize supported public articles and return their platform and HTTPS URL."""
    try:
        url = urlsplit(normalize_public_http_url(target))
    except ValueError:
        return None
    if url.port not in (None, 443):
        return None
    if url.hostname == "mp.weixin.qq.com" and (url.path == "/s" or url.path.startswith("/s/")):
        return "WeChat", url._replace(scheme="https", netloc="mp.weixin.qq.com", fragment="").geturl()
    if url.hostname == "zhuanlan.zhihu.com" and re.fullmatch(r"/p/[0-9]+/?", url.path):
        return "Zhihu", url._replace(scheme="https", netloc="zhuanlan.zhihu.com", fragment="").geturl()
    if url.hostname == "www.zhihu.com":
        mirror = re.fullmatch(r"/tardis/zm/art/([0-9]+)/?", url.path)
        if mirror:
            return "Zhihu", f"https://zhuanlan.zhihu.com/p/{mirror[1]}"
    return None


def _article_verification(platform: str) -> ReachError:
    return ReachError(
        PLATFORM_BLOCKED, f"{platform} returned a verification page instead of the article",
        hint="Complete verification on the official article page in the Agent Reach browser, then retry.",
    )


def _reject_article_verification(url: str, text: str, title: str = "") -> None:
    article = _article_target(url)
    if article is None:
        return
    platform, _ = article
    text = text.lstrip()
    if platform == "WeChat" and _WECHAT_VERIFY_RE.match(text):
        raise _article_verification(platform)
    if platform == "Zhihu" and (_ZHIHU_VERIFY_TITLE.match(title.strip()) or _ZHIHU_VERIFY_TITLE.match(text)
                                or _ZHIHU_VERIFY_IMAGE.match(text)):
        raise _article_verification(platform)


def _exa_call(tool: str, arguments: dict, timeout: float) -> str:
    """Call one tool on Exa's free hosted MCP (no key) and return its text."""
    body = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    ).encode("utf-8")
    started = time.monotonic()
    for attempt in range(2):
        try:
            raw = http_request(
                _EXA_MCP, timeout=max(0.1, timeout - (time.monotonic() - started)), data=body,
                headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
            ).decode("utf-8", errors="replace")
            break
        except http.client.IncompleteRead:
            # Read-only provider requests: one retry for a truncated transport,
            # within the original budget. Never retry HTTP 429/403 or tool errors.
            if attempt or time.monotonic() - started >= timeout:
                raise
    payloads = [ln[5:].strip() for ln in raw.splitlines() if ln.startswith("data:")] or [raw]
    msg = json.loads(payloads[-1])
    if "error" in msg:
        text = str(msg["error"].get("message", msg["error"]))
        raise _exa_error(text, msg["error"].get("code"))
    result = msg.get("result") or {}
    text = "\n".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
    if result.get("isError"):
        raise _exa_error(text)
    return text


def _parse_exa_text(text: str) -> list:
    """Split Exa's `Title: / URL: / Published: / Author:` blocks into items."""
    items = []
    for block in re.split(r"\n(?=Title: )", "\n" + text.strip()):
        block = block.strip()
        if not block.startswith("Title:"):
            continue
        fields, body = {}, []
        lines = block.splitlines()
        i = 0
        while i < len(lines):
            m = _EXA_HEADER_RE.match(lines[i])
            if not m:
                break
            fields[m.group(1).lower()] = m.group(2).strip()
            i += 1
        for line in lines[i:]:
            if line.strip() in ("Highlights:", "Text:"):
                continue
            body.append(line)
        na = lambda v: None if v in (None, "", "N/A") else v  # noqa: E731
        items.append(
            make_item(
                title=na(fields.get("title")),
                url=na(fields.get("url")),
                author=na(fields.get("author")),
                published_at=na(fields.get("published")),
                text="\n".join(body).strip(),
                raw=fields,
            )
        )
    return items


def _jina_target_status(body: str):
    """Return the HTTP status Jina says the target answered with, if it warns about one."""
    header = body.split("Markdown Content:", 1)[0]
    match = _JINA_TARGET_STATUS_RE.search(header)
    return int(match.group(1)) if match else None


def _parse_jina(url: str, body: str) -> dict:
    title = re.search(r"^Title:\s*(.*)$", body, re.M)
    published = re.search(r"^Published Time:\s*(.*)$", body, re.M)
    content = body.split("Markdown Content:", 1)[1] if "Markdown Content:" in body else body
    return make_item(
        title=title.group(1).strip() if title else None,
        url=url,
        published_at=published.group(1).strip() if published else None,
        text=content.strip(),
    )


class WebChannel(Channel):
    name = "web"
    description = "网页搜索与阅读（Agent 自带工具不可用时的保底）"

    level = "default"
    actions = (
        Action(
            "search",
            "Search the web (Exa semantic search)",
            (
                Param("query", "what to search for"),
                Param("limit", "max results", required=False, type=int, default=5),
            ),
            (("exa", "_exa_search"),),
            live_test={"query": "yt-dlp github repository", "limit": 2},
        ),
        Action(
            "read",
            "Read a web page as clean text; public WeChat and Zhihu articles use the dedicated browser first",
            (Param("target", "page URL"),),
            (("browser", "_browser_article_read"), ("jina", "_jina_read"), ("exa", "_exa_read")),
            live_test={"target": "https://example.com"},
        ),
    )

    def can_handle(self, url: str) -> bool:
        return True  # Fallback — handles any URL

    def backends_for(self, action: Action, params: dict) -> tuple[tuple[str, str], ...]:
        if action.name == "read" and not _article_target(params["target"]):
            return tuple(backend for backend in action.backends if backend[0] != "browser")
        return action.backends

    def read(self, url: str, timeout: float = 30) -> str:
        """通过 Jina Reader 读取网页，返回 Markdown 全文。"""
        url = normalize_public_http_url(url)
        jina_url = f"https://r.jina.ai/{url}"
        req = urllib.request.Request(
            jina_url,
            headers={"User-Agent": _UA, "Accept": "text/plain"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(_MAX_RESPONSE_BYTES + 1)
        if len(body) > _MAX_RESPONSE_BYTES:
            raise ValueError(
                f"Jina Reader response exceeds {_MAX_RESPONSE_BYTES} byte limit"
            )
        if _is_antibot_page(body):
            raise RuntimeError(
                "Jina Reader 返回了反爬验证页，未获取到目标内容；"
                "请改用站点专用工具或浏览器读取"
            )
        text = body.decode("utf-8")
        item = _parse_jina(url, text)
        content = item["text"] or ""
        _reject_reddit_block(url, content)
        _reject_article_verification(url, content, item["title"] or "")
        return text

    # ── unified entry backends ──

    def _exa_search(self, *, query: str, limit: int, timeout: float) -> list:
        text = _exa_call("web_search_exa", {"query": query, "objective": query, "numResults": limit}, timeout)
        items = _parse_exa_text(text)
        if not items:
            # Do not report an unrecognized response as a successful zero-hit
            # search. The hosted MCP does not give us a verified empty schema.
            raise ReachError(UPSTREAM_BROKEN, "Exa returned no recognizable search results")
        return items[:limit]

    def _exa_read(self, *, target: str, timeout: float) -> list:
        url = _public_url(target)
        text = _exa_call("web_fetch_exa", {"urls": [url], "maxCharacters": 20000}, timeout)
        items = _parse_exa_text(text)
        if items:
            items[0]["url"] = items[0]["url"] or url
            _reject_reddit_block(url, items[0].get("text") or "")
            _reject_article_verification(url, items[0].get("text") or "", items[0].get("title") or "")
            return items[:1]
        if not text.strip():
            raise ReachError(UPSTREAM_BROKEN, "Exa returned no content")
        content = _exa_body(text)
        _reject_reddit_block(url, content)
        _reject_article_verification(url, content, text.lstrip().splitlines()[0])
        return [make_item(url=url, text=text.strip())]

    def _browser_article_read(self, *, target: str, timeout: float) -> list:
        article = _article_target(target)
        if article is None:
            raise ReachError(BAD_INPUT, "Expected a public WeChat or Zhihu article URL")
        platform, url = article
        browser.ensure_running()
        if platform == "Zhihu":
            result = evaluate_page(url, _ZHIHU_ARTICLE, timeout=timeout, verification_urls=_ZHIHU_VERIFICATION_URLS)
        else:
            result = evaluate_page(url, _WECHAT_ARTICLE, timeout=timeout)
        if result.get("verification"):
            raise _article_verification(platform)
        if result.get("unavailable"):
            raise ReachError(NOT_FOUND, f"{platform} says this article is unavailable")
        if not result.get("title") or not result.get("text"):
            raise ReachError(UPSTREAM_BROKEN, f"No article body in the {platform} page")
        return [make_item(title=result["title"], url=url, text=result["text"],
                          author=result.get("author"), published_at=result.get("publishedAt"))]

    def _jina_read(self, *, target: str, timeout: float) -> list:
        url = _public_url(target)
        try:
            body = self.read(url, timeout=timeout)
        except RuntimeError as exc:
            raise ReachError(UPSTREAM_BROKEN, str(exc)) from None
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                # Jina Reader's own limit, not the site's or Exa's: pause only
                # this backend and let `read` fall back to the next reader.
                raise ReachError(UPSTREAM_BROKEN, "Jina Reader rate limit (HTTP 429)") from None
            raise
        status = _jina_target_status(body)
        if status in (404, 410):
            # Jina still returns the site's not-found page as content; don't
            # hand that back as the page the agent asked for.
            raise ReachError(NOT_FOUND, f"the page answered HTTP {status}")
        return [_parse_jina(url, body)]
