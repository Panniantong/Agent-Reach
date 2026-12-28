# -*- coding: utf-8 -*-
"""Offline tests for the arxiv channel: id/URL parsing, Atom parsing, query building, errors."""

from urllib.parse import parse_qs, urlsplit

import pytest

from agent_reach.channels import get_channel
from agent_reach.channels.arxiv import ArxivChannel, _paper_id
from agent_reach.runtime.dispatch import run_action
from agent_reach.runtime.result import ReachError

_FEED = """<?xml version='1.0' encoding='UTF-8'?>
<feed xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/" xmlns:arxiv="http://arxiv.org/schemas/atom"
      xmlns="http://www.w3.org/2005/Atom">
  <opensearch:totalResults>{total}</opensearch:totalResults>
  {entries}
</feed>"""

_ENTRY = """<entry>
    <id>http://arxiv.org/abs/1706.03762v7</id>
    <title>Attention Is All
      You Need</title>
    <updated>2023-08-02T00:41:18Z</updated>
    <link href="https://arxiv.org/abs/1706.03762v7" rel="alternate" type="text/html"/>
    <link href="https://arxiv.org/pdf/1706.03762v7" rel="related" type="application/pdf" title="pdf"/>
    <summary>  The dominant sequence
      transduction models.  </summary>
    <category term="cs.CL" scheme="http://arxiv.org/schemas/atom"/>
    <category term="cs.LG" scheme="http://arxiv.org/schemas/atom"/>
    <published>2017-06-12T17:57:34Z</published>
    <arxiv:comment>15 pages, 5 figures</arxiv:comment>
    <arxiv:primary_category term="cs.CL"/>
    <author><name>Ashish Vaswani</name></author>
    <author><name>Noam Shazeer</name></author>
  </entry>"""

_ERROR_ENTRY = """<entry>
    <id>https://arxiv.org/api/errors#incorrect_id_format_for_x</id>
    <title>Error</title>
    <summary>incorrect id format for x</summary>
  </entry>"""


def _feed(*entries: str) -> bytes:
    return _FEED.format(total=len(entries), entries="".join(entries)).encode("utf-8")


@pytest.fixture
def fake_api(monkeypatch):
    calls = []

    def install(body: bytes):
        def fake_http_request(url, timeout, max_bytes):
            calls.append(parse_qs(urlsplit(url).query))
            assert url.startswith("https://export.arxiv.org/api/query?")
            return body

        monkeypatch.setattr("agent_reach.channels.arxiv.http_request", fake_http_request)
        return calls

    return install


def test_registered_as_optional_without_tools_or_login():
    ch = get_channel("arxiv")
    assert isinstance(ch, ArxivChannel)
    assert ch.level == "optional"
    assert not ch.tools and not ch.session and not ch.login_url and not ch.needs_key


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("1706.03762", "1706.03762"),
        ("1706.03762v5", "1706.03762v5"),
        ("2501.01234", "2501.01234"),
        ("arXiv:1706.03762", "1706.03762"),
        ("hep-th/9711200", "hep-th/9711200"),
        ("math.GT/0309136v1", "math.GT/0309136v1"),
        ("https://arxiv.org/abs/1706.03762", "1706.03762"),
        ("https://arxiv.org/pdf/1706.03762v7.pdf", "1706.03762v7"),
        ("https://arxiv.org/html/2501.01234v2/", "2501.01234v2"),
        ("https://export.arxiv.org/abs/hep-th/9711200", "hep-th/9711200"),
        ("arxiv.org/abs/1706.03762", "1706.03762"),
    ],
)
def test_paper_id_forms(target, expected):
    assert _paper_id(target) == expected


@pytest.mark.parametrize(
    "target",
    [
        "notanid",
        "17060.3762",
        "https://arxiv.org/list/cs.AI/recent",
        "https://arxiv.org.evil.test/abs/1706.03762",
        "https://user@arxiv.org/abs/1706.03762",
        "https://evil.test/abs/1706.03762",
    ],
)
def test_paper_id_rejects_non_papers_and_lookalikes(target):
    with pytest.raises(ReachError) as exc:
        _paper_id(target)
    assert exc.value.code == "BAD_INPUT"


def test_can_handle_only_paper_pages():
    ch = ArxivChannel()
    assert ch.can_handle("https://arxiv.org/abs/1706.03762")
    assert ch.can_handle("https://arxiv.org/pdf/1706.03762")
    assert ch.can_handle("https://export.arxiv.org:443/abs/1706.03762")
    # Listings and other pages stay with the web reader.
    assert not ch.can_handle("https://arxiv.org/list/cs.AI/recent")
    assert not ch.can_handle("https://arxiv.org/")
    assert not ch.can_handle("https://arxiv.org.evil.test/abs/1706.03762")
    assert not ch.can_handle("https://arxiv.org@evil.test/abs/1706.03762")
    assert not ch.can_handle("ftp://arxiv.org/abs/1706.03762")


def test_read_parses_the_atom_entry(fake_api):
    calls = fake_api(_feed(_ENTRY))
    out = run_action(ArxivChannel(), "read", {"target": "https://arxiv.org/abs/1706.03762"})
    assert out["ok"] is True
    assert calls == [{"id_list": ["1706.03762"]}]
    item = out["items"][0]
    assert item["title"] == "Attention Is All You Need"
    assert item["url"] == "https://arxiv.org/abs/1706.03762v7"
    assert item["author"] == "Ashish Vaswani, Noam Shazeer"
    assert item["published_at"] == "2017-06-12T17:57:34Z"
    assert item["text"] == "The dominant sequence transduction models."
    raw = item["raw"]
    assert raw["id"] == "1706.03762v7"
    assert raw["authors"] == ["Ashish Vaswani", "Noam Shazeer"]
    assert raw["categories"] == ["cs.CL", "cs.LG"]
    assert raw["primary_category"] == "cs.CL"
    assert raw["pdf_url"] == "https://arxiv.org/pdf/1706.03762v7"
    assert raw["comment"] == "15 pages, 5 figures"
    assert raw["doi"] is None


def test_read_of_a_missing_paper_is_not_found(fake_api):
    fake_api(_feed())
    out = run_action(ArxivChannel(), "read", {"target": "2501.99999"})
    assert out["ok"] is False
    assert out["error"]["code"] == "NOT_FOUND"


def test_read_rejects_a_bad_id_before_any_request(fake_api):
    calls = fake_api(_feed(_ENTRY))
    out = run_action(ArxivChannel(), "read", {"target": "notanid"})
    assert out["error"]["code"] == "BAD_INPUT"
    assert calls == []


def test_api_error_entry_is_bad_input(fake_api):
    fake_api(_feed(_ERROR_ENTRY))
    out = run_action(ArxivChannel(), "search", {"query": "x"})
    assert out["error"]["code"] == "BAD_INPUT"
    assert "incorrect id format" in out["error"]["message"]


def test_unreadable_xml_is_upstream_broken(fake_api):
    fake_api(b"<html>maintenance</html")
    out = run_action(ArxivChannel(), "search", {"query": "x"})
    assert out["error"]["code"] == "UPSTREAM_BROKEN"


def test_search_wraps_plain_words_and_maps_sort(fake_api):
    calls = fake_api(_feed(_ENTRY, _ENTRY, _ENTRY))
    out = run_action(ArxivChannel(), "search", {"query": "attention is all you need", "limit": 2, "sort": "date"})
    assert out["ok"] is True
    assert len(out["items"]) == 2
    assert calls == [{
        "search_query": ["all:attention is all you need"],
        "start": ["0"],
        "max_results": ["2"],
        "sortBy": ["submittedDate"],
        "sortOrder": ["descending"],
    }]


@pytest.mark.parametrize("query", ["au:Hinton", "cat:cs.CL AND ti:attention", "ti:\"large language\""])
def test_search_passes_arxiv_field_syntax_through(fake_api, query):
    calls = fake_api(_feed(_ENTRY))
    run_action(ArxivChannel(), "search", {"query": query})
    assert calls[0]["search_query"] == [query]
    assert calls[0]["sortBy"] == ["relevance"]


def test_search_caps_max_results(fake_api):
    calls = fake_api(_feed(_ENTRY))
    run_action(ArxivChannel(), "search", {"query": "x", "limit": 500})
    assert calls[0]["max_results"] == ["50"]


def test_search_rejects_an_unknown_sort_before_any_request(fake_api):
    calls = fake_api(_feed(_ENTRY))
    out = run_action(ArxivChannel(), "search", {"query": "x", "sort": "popular"})
    assert out["error"]["code"] == "BAD_INPUT"
    assert calls == []
