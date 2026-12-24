# -*- coding: utf-8 -*-
"""Reddit browser actions supplement public web search and reading.

Public posts and some comments can be available through an agent's existing
web tools without Reddit login. A blocked anonymous JSON endpoint does not
establish a site-wide login requirement. These actions use managed browser
sessions; request authentication only when the selected path requires it.
"""

import time
from urllib.parse import urlencode

from agent_reach.backends.browser_page import evaluate_page
from agent_reach.backends.opencli import opencli_call, opencli_items
from agent_reach.runtime.result import (
    BAD_INPUT,
    PLATFORM_BLOCKED,
    UPSTREAM_BROKEN,
    ReachError,
    make_item,
)

from .base import Action, Channel, Param

_REDDIT_LOGIN_HINT = (
    "Ask the user to log in to reddit.com in the Agent Reach dedicated browser. Never log in on their behalf."
)

_SEARCH_CARDS = """(() => {
    if (location.pathname !== '/search/' || document.readyState === 'loading') return null;
    const posts = [];
    for (const card of document.querySelectorAll('[data-testid="search-post-unit"]')) {
        const links = [...card.querySelectorAll('a[href*="/comments/"]')];
        const link = links.find(a => a.getAttribute('data-testid') === 'post-title')
            || links.find(a => a.textContent.trim().length > 2);
        if (!link || !link.textContent.trim() || new URL(link.href).origin !== location.origin) continue;
        posts.push({title: link.textContent.trim(), url: link.href});
    }
    if (posts.length) return {posts};
    if (/blocked by network security|no (?:results|posts) found/i.test(document.body?.innerText || '')) {
        return {posts: []};
    }
    return null;
})()"""


def _search_cards(query: str, limit: int, timeout: float) -> list:
    url = "https://www.reddit.com/search/?" + urlencode({"q": query, "type": "posts"})
    result = evaluate_page(url, _SEARCH_CARDS, timeout=timeout)
    rows = {row["url"]: row["title"] for row in result["posts"]}
    return [make_item(title=title, url=url, raw={"content_scope": "search_result"})
            for url, title in list(rows.items())[:limit]]


def _reddit(args, timeout: float) -> list:
    items = opencli_items(opencli_call("reddit", list(args), timeout=timeout, login_hint=_REDDIT_LOGIN_HINT))
    if not items:
        raise ReachError(UPSTREAM_BROKEN, "OpenCLI finished but returned no items")
    return items


class RedditChannel(Channel):
    name = "reddit"
    description = "Reddit 帖子和评论"

    level = "optional"
    login_url = "https://www.reddit.com/login/"
    tools = ("opencli",)
    prereqs = ("node", "chrome")

    def setup_problems(self):
        from agent_reach.runtime.browser_binding import setup_problems

        return setup_problems(self.name)

    actions = (
        Action(
            "search",
            "Search public posts first; --backend opencli uses site search",
            (
                Param("query", "what to search for"),
                Param("limit", "max results", required=False, type=int, default=5),
            ),
            (("opencli", "_opencli_search"),),
            live_test={"query": "python", "limit": 2},
            public_web=("reddit.com/r/",),
        ),
        Action(
            "read",
            "Read public page text first; --backend opencli requests the post and top comments",
            (Param("target", "post link or id"),),
            (("opencli", "_opencli_read"),),
            public_web=("reddit.com/r/", "redd.it/"),
        ),
        Action(
            "subreddit",
            "Latest posts in a subreddit",
            (
                Param("name", "subreddit name without r/, e.g. python"),
                Param("limit", "max posts", required=False, type=int, default=5),
            ),
            (("opencli", "_opencli_subreddit"),),
            live_test={"name": "python", "limit": 2},
        ),
    )

    def can_handle(self, url: str) -> bool:
        from agent_reach.utils.url import host_matches

        return host_matches(url, "reddit.com", "redd.it")

    # ── unified entry backends ──

    def _opencli_search(self, *, query: str, limit: int, timeout: float) -> list:
        started = time.monotonic()
        try:
            return _reddit(["search", query, "--limit", str(limit)], timeout)[:limit]
        except ReachError as error:
            # The search listing is readable when only the bulk detail request is denied.
            # Use that listing without requesting the denied detail endpoint again.
            left = timeout - (time.monotonic() - started)
            if error.code != PLATFORM_BLOCKED or "/by_id post hydration" not in error.message or left <= 0:
                raise
            try:
                cards = _search_cards(query, limit, left)
            except ReachError:
                raise error from None
            if not cards:
                raise
            return cards


    def _opencli_read(self, *, target: str, timeout: float) -> list:
        t = str(target).strip()
        if not (self.can_handle(t) or t.isalnum()):
            raise ReachError(BAD_INPUT, "target must be a reddit.com post link or post id")
        items = _reddit(["read", t, "--limit", "20"], timeout)
        post, comments = items[0], items[1:]
        if comments:
            lines = [post["text"] or ""] + [f"\n@{c['author'] or ''}: {c['text'] or ''}" for c in comments]
            post["text"] = "\n".join(lines).strip()
            post["raw"] = {"post": post["raw"], "comments": [c["raw"] for c in comments]}
        return [post]

    def _opencli_subreddit(self, *, name: str, limit: int, timeout: float) -> list:
        return _reddit(["subreddit", name.removeprefix("r/"), "--limit", str(limit)], timeout)[:limit]
