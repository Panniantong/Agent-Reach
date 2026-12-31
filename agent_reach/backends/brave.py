"""Extract web results from Brave Search's HTML response."""

import urllib.error
from html.parser import HTMLParser
from urllib.parse import urlencode

from agent_reach.runtime.result import UPSTREAM_BROKEN, ReachError, make_item
from agent_reach.runtime.run import http_request
from agent_reach.utils.url import host_matches, normalize_public_http_url

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


def _destination(value: str) -> str:
    # A /go/v1/ link and a breadcrumb are not enough to reconstruct a URL.
    if not value.startswith(("https://", "http://")) or host_matches(value, "search.brave.com"):
        return ""
    try:
        return normalize_public_http_url(value)
    except ValueError:
        return ""


class _Results(HTMLParser):
    def __init__(self, limit: int):
        super().__init__()
        self.limit = limit
        self.items: list[dict] = []
        self.seen: set[str] = set()
        self.stack: list[tuple[str, str]] = []
        self.url = ""
        self.fields: dict[str, list[str]] = {}

    def handle_starttag(self, tag, attrs):
        if len(self.items) >= self.limit or tag in _VOID:
            return
        attr = dict(attrs)
        classes = (attr.get("class") or "").split()
        if not self.stack:
            if tag != "div" or attr.get("data-type") not in (None, "web"):
                return
            if "snippet" not in classes and attr.get("data-type") != "web":
                return
            self.fields = {"title": [], "text": [], "cite": []}
            self.url = _destination(attr.get("data-url") or "")
            field = ""
        else:
            field = self.stack[-1][1]
            if tag == "a" and not self.fields["title"] and not self.url:
                self.url = _destination(attr.get("href") or "") or _destination(attr.get("data-url") or "")
            if tag == "cite":
                field = "cite"
            elif tag in ("h2", "h3") or "title" in classes or "search-snippet-title" in classes:
                field = "title"
            elif "snippet-description" in classes or "description" in classes or "content" in classes:
                field = "text"
            elif tag in ("script", "style"):
                field = ""
        self.stack.append((tag, field))

    def handle_data(self, data):
        if self.stack and self.stack[-1][1]:
            self.fields[self.stack[-1][1]].append(data)

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1][0] != tag:
            return
        self.stack.pop()
        if self.stack:
            return
        fields = {k: " ".join("".join(v).split()) for k, v in self.fields.items()}
        cite = fields["cite"]
        url = self.url or (_destination(cite) if not any(s in cite for s in ("…", "...", "›")) else "")
        if url and fields["title"] and url not in self.seen:
            self.seen.add(url)
            self.items.append(make_item(title=fields["title"], url=url, text=fields["text"]))


def brave_search(query: str, limit: int, timeout: float) -> list:
    try:
        html = http_request(
            "https://search.brave.com/search?" + urlencode({"q": query}),
            timeout=timeout, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html"},
        )
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            # The search endpoint failed. This says nothing about the query.
            raise ReachError(UPSTREAM_BROKEN, "Brave search endpoint returned HTTP 404") from None
        raise
    results = _Results(limit)
    results.feed(html.decode("utf-8", errors="replace"))
    results.close()
    if not results.items:
        raise ReachError(UPSTREAM_BROKEN, "Brave returned no recognizable public result URLs")
    return results.items
