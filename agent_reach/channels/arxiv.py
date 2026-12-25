# -*- coding: utf-8 -*-
"""arXiv — paper search and abstracts through the public arXiv API (no key, no login).

API: https://info.arxiv.org/help/api/user-manual.html. One request per action;
arXiv asks clients to stay under one request every three seconds.
"""

import re
import xml.etree.ElementTree as ET
from typing import Optional
from urllib.parse import urlencode, urlsplit

from agent_reach.runtime.result import BAD_INPUT, NOT_FOUND, UPSTREAM_BROKEN, ReachError, make_item
from agent_reach.runtime.run import http_request
from agent_reach.utils.url import host_matches

from .base import Action, Channel, Param

_API = "https://export.arxiv.org/api/query"
_MAX_BYTES = 2 * 1024 * 1024
_MAX_RESULTS = 50
_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
    "opensearch": "http://a9.com/-/spec/opensearch/1.1/",
}
_SORTS = {"relevance": "relevance", "date": "submittedDate", "updated": "lastUpdatedDate"}

# New-style ids (2007+): 1706.03762, 2501.01234v2. Old-style: hep-th/9901001, math.GT/0309136v1.
_ID = r"(?:\d{4}\.\d{4,5}|[a-z][a-z\-]*(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?"
_ID_RE = re.compile(rf"^(?:arxiv:)?({_ID})$", re.IGNORECASE)
_PATH_RE = re.compile(rf"^/(?:abs|pdf|html)/({_ID})(?:\.pdf)?/?$", re.IGNORECASE)


def _paper_id_from_url(url: str) -> Optional[str]:
    if not host_matches(url, "arxiv.org"):
        return None
    m = _PATH_RE.match(urlsplit(url).path)
    return m.group(1) if m else None


def _paper_id(target: str) -> str:
    """An arXiv id from an id, `arXiv:<id>`, or an arxiv.org abs/pdf/html link."""
    t = target.strip()
    m = _ID_RE.match(t)
    if m:
        return m.group(1)
    found = _paper_id_from_url(t if "://" in t else f"https://{t}")
    if found:
        return found
    raise ReachError(BAD_INPUT, "target must be an arXiv id (e.g. 1706.03762) or an arxiv.org/abs/<id> link")


def _text(el: Optional[ET.Element]) -> Optional[str]:
    if el is None or el.text is None:
        return None
    return " ".join(el.text.split()) or None


def _entry_item(entry: ET.Element) -> dict:
    abs_url = _text(entry.find("atom:id", _NS))
    pdf_url = next(
        (link.get("href") for link in entry.findall("atom:link", _NS) if link.get("title") == "pdf"),
        None,
    )
    authors = [a for a in (_text(n) for n in entry.findall("atom:author/atom:name", _NS)) if a]
    primary = entry.find("arxiv:primary_category", _NS)
    paper_id = abs_url.rsplit("/abs/", 1)[-1] if abs_url and "/abs/" in abs_url else None
    return make_item(
        title=_text(entry.find("atom:title", _NS)),
        url=abs_url.replace("http://", "https://", 1) if abs_url else None,
        author=", ".join(authors),
        published_at=_text(entry.find("atom:published", _NS)),
        text=_text(entry.find("atom:summary", _NS)),
        raw={
            "id": paper_id,
            "authors": authors,
            "categories": [c.get("term") for c in entry.findall("atom:category", _NS) if c.get("term")],
            "primary_category": primary.get("term") if primary is not None else None,
            "updated": _text(entry.find("atom:updated", _NS)),
            "pdf_url": pdf_url.replace("http://", "https://", 1) if pdf_url else None,
            "comment": _text(entry.find("arxiv:comment", _NS)),
            "journal_ref": _text(entry.find("arxiv:journal_ref", _NS)),
            "doi": _text(entry.find("arxiv:doi", _NS)),
        },
    )


def _query(params: dict, timeout: float) -> list:
    body = http_request(f"{_API}?{urlencode(params)}", timeout=timeout, max_bytes=_MAX_BYTES)
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        raise ReachError(UPSTREAM_BROKEN, "arXiv returned unreadable XML") from None
    entries = root.findall("atom:entry", _NS)
    for entry in entries:
        entry_id = _text(entry.find("atom:id", _NS)) or ""
        if "/api/errors" in entry_id:
            raise ReachError(BAD_INPUT, _text(entry.find("atom:summary", _NS)) or "arXiv rejected the query")
    return entries


class ArxivChannel(Channel):
    name = "arxiv"
    description = "arXiv 论文搜索与摘要"

    level = "optional"
    actions = (
        Action(
            "search",
            "Search papers; supports arXiv fields like au:, ti:, abs:, cat: (e.g. 'cat:cs.CL AND ti:attention')",
            (
                Param("query", "what to search for"),
                Param("limit", "max results", required=False, type=int, default=5),
                Param("sort", "relevance, date (newest submitted) or updated", required=False, default="relevance"),
            ),
            (("arxiv-api", "_api_search"),),
            live_test={"query": "attention is all you need", "limit": 2},
        ),
        Action(
            "read",
            "Title, authors, abstract, categories and PDF link of one paper",
            (Param("target", "arXiv id or arxiv.org abs/pdf link"),),
            (("arxiv-api", "_api_read"),),
            live_test={"target": "1706.03762"},
        ),
    )

    def can_handle(self, url: str) -> bool:
        # Only paper pages; listings and other arxiv.org pages stay with the web reader.
        return _paper_id_from_url(url) is not None

    def validate_params(self, action: str, params: dict) -> None:
        if action == "read":
            _paper_id(params.get("target", ""))
        elif action == "search" and params.get("sort", "relevance") not in _SORTS:
            raise ReachError(BAD_INPUT, f"sort must be one of: {', '.join(_SORTS)}")

    # ── unified entry backends ──

    def _api_search(self, *, query: str, limit: int, sort: str = "relevance", timeout: float) -> list:
        # Plain words search every field; arXiv field syntax (au:, ti:, cat:, AND/OR) passes through.
        search = query if re.search(r"\b(?:ti|au|abs|co|jr|cat|rn|id|all):", query) else f"all:{query}"
        entries = _query(
            {
                "search_query": search,
                "start": 0,
                "max_results": min(limit, _MAX_RESULTS),
                "sortBy": _SORTS[sort],
                "sortOrder": "descending",
            },
            timeout,
        )
        return [_entry_item(e) for e in entries[:limit]]

    def _api_read(self, *, target: str, timeout: float) -> list:
        paper_id = _paper_id(target)
        entries = _query({"id_list": paper_id}, timeout)
        if not entries or _text(entries[0].find("atom:title", _NS)) is None:
            raise ReachError(NOT_FOUND, f"arXiv paper not found: {paper_id}")
        return [_entry_item(entries[0])]
