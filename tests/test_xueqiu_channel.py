# -*- coding: utf-8 -*-
"""Dedicated tests for the ``xueqiu`` (雪球) channel.

Xueqiu wraps several public JSON endpoints and does real shaping of the
responses — normalising quotes, unwrapping the JSON-in-JSON hot-post
payload, stripping HTML, and ranking hot stocks. These tests stub the
shared ``_get_json`` helper so the parsing/precedence logic is exercised
offline. Follow-up to #331 — extends dedicated channel coverage after rss
(#360), github (#361), web (#363) and reddit (#364).
"""



import pytest

from agent_reach.channels import xueqiu
from agent_reach.channels.xueqiu import XueqiuChannel, _strip_html
from agent_reach.runtime.dispatch import run_action
from agent_reach.runtime.result import ReachError


def test_quote_routes_bare_920_symbol_to_beijing_exchange(monkeypatch):
    requests = []

    def fake_http_request(url, timeout):
        requests.append(url)
        if url != "https://qt.gtimg.cn/q=bj920008":
            return b'v_sh920008="";'
        fields = ["1", "成电光信", "920008", "12.34", "12.00", "12.10"]
        fields += [""] * 24
        fields += ["20261106150000", "0.34", "2.83", "12.50", "11.90"]
        return ("v_bj920008=\"" + "~".join(fields) + "\";").encode("gbk")

    monkeypatch.setattr("agent_reach.channels.xueqiu.http_request", fake_http_request)

    out = run_action(XueqiuChannel(), "quote", {"symbol": "920008"}, only_backend="tencent")

    assert out["ok"] is True
    assert requests == ["https://qt.gtimg.cn/q=bj920008"]
    assert out["items"][0]["title"] == "成电光信 (BJ920008)"
    assert out["items"][0]["raw"]["symbol"] == "BJ920008"


@pytest.mark.parametrize("backend", ["tencent", "xueqiu-api"])
@pytest.mark.parametrize(
    ("symbol", "market_code", "name"),
    [
        ("510300", "sh510300", "沪深300ETF"),
        ("SH510300", "sh510300", "沪深300ETF"),
        ("159919", "sz159919", "沪深300ETF"),
    ],
)
def test_quote_routes_mainland_fund_symbols(monkeypatch, symbol, market_code, name, backend):
    requests = []

    def fake_http_request(url, timeout):
        requests.append(url)
        if url != f"https://qt.gtimg.cn/q={market_code}":
            return b'v_unknown="";'
        fields = ["1", name, market_code[2:], "4.321", "4.300", "4.310"]
        fields += [""] * 24
        fields += ["20261116150000", "0.021", "0.49", "4.350", "4.290"]
        return (f'v_{market_code}="' + "~".join(fields) + '";').encode("gbk")

    def fake_xq_json(url):
        requests.append(url)
        expected_url = (
            "https://stock.xueqiu.com/v5/stock/quote.json"
            f"?symbol={market_code.upper()}&extend=detail"
        )
        if url != expected_url:
            return {"data": {}}
        quote = {"symbol": market_code.upper(), "name": name, "current": 4.321, "percent": 0.49}
        return {"data": {"quote": quote}}

    monkeypatch.setattr("agent_reach.channels.xueqiu.http_request", fake_http_request)
    monkeypatch.setattr("agent_reach.channels.xueqiu._xq_json", fake_xq_json)

    out = run_action(XueqiuChannel(), "quote", {"symbol": symbol}, only_backend=backend)

    expected_symbol = market_code.upper()
    expected_request = (
        f"https://qt.gtimg.cn/q={market_code}"
        if backend == "tencent"
        else "https://stock.xueqiu.com/v5/stock/quote.json"
        f"?symbol={expected_symbol}&extend=detail"
    )
    assert out["ok"] is True
    assert requests == [expected_request]
    assert out["items"][0]["title"] == f"{name} ({expected_symbol})"
    assert out["items"][0]["raw"]["symbol"] == expected_symbol


def test_quote_preserves_us_share_class_for_both_backends(monkeypatch):
    def fake_http_request(url, timeout):
        assert url == "https://qt.gtimg.cn/q=usBRK.B"
        fields = ["1", "伯克希尔B", "BRK.B.N", "570.89", "572.33", "562.07"]
        fields += [""] * 24
        fields += ["20261106160341", "-1.44", "-0.25", "575.12", "559.61"]
        return ("v_usBRK.B=\"" + "~".join(fields) + "\";").encode("gbk")

    requested = []

    def fake_get_json(url):
        requested.append(url)
        if "symbol=BRK.B&" in url:
            return {"data": {"quote": {
                "symbol": "BRK.B", "name": "伯克希尔-哈撒韦B", "current": 570.89, "percent": -0.25,
            }}}
        return {"data": {"quote": None}}

    monkeypatch.setattr("agent_reach.channels.xueqiu.http_request", fake_http_request)
    monkeypatch.setattr("agent_reach.channels.xueqiu._get_json", fake_get_json)

    tencent = run_action(XueqiuChannel(), "quote", {"symbol": "BRK.B"}, only_backend="tencent")
    xueqiu = run_action(XueqiuChannel(), "quote", {"symbol": "BRK.B"}, only_backend="xueqiu-api")

    assert requested == ["https://stock.xueqiu.com/v5/stock/quote.json?symbol=BRK.B&extend=detail"]
    assert tencent["ok"] is True
    assert xueqiu["ok"] is True, xueqiu
    for out in (tencent, xueqiu):
        assert out["items"][0]["url"] == "https://xueqiu.com/S/BRK.B"
        assert out["items"][0]["raw"]["symbol"] == "BRK.B"
    assert tencent["items"][0]["title"] == "伯克希尔B (BRK.B)"


@pytest.mark.parametrize(("symbol", "tencent_code"), [
    ("BRK.B", "BRK.B.N"),
    ("AAPL", "AAPL.OQ"),
    ("GLD", "GLD.AM"),
    ("NSRGY", "NSRGY.PS"),
])
def test_quote_and_search_drop_only_the_us_venue_suffix(monkeypatch, symbol, tencent_code):
    def fake_http_request(url, timeout):
        if "smartbox" in url:
            return f'v_hint="us~{tencent_code.lower()}~name~~GP";'.encode()
        fields = ["200", "name", tencent_code, "2", "1", "1"] + [""] * 24 + ["20261221160000", "1", "1", "2", "1"]
        return (f'v_us{symbol}="' + "~".join(fields) + '";').encode("gbk")

    monkeypatch.setattr("agent_reach.channels.xueqiu.http_request", fake_http_request)

    for action, params in (("quote", {"symbol": symbol}), ("search", {"query": symbol})):
        out = run_action(XueqiuChannel(), action, params, only_backend="tencent")
        assert out["items"][0]["raw"]["symbol"] == symbol
        assert out["items"][0]["url"] == f"https://xueqiu.com/S/{symbol}"


def test_search_preserves_us_share_class(monkeypatch):
    def fake_http_request(url, timeout):
        assert url == "https://smartbox.gtimg.cn/s3/?v=2&q=BRK.B&t=all"
        return 'v_usBRK.B="us~BRK.B~伯克希尔b~~GP";'.encode()

    monkeypatch.setattr("agent_reach.channels.xueqiu.http_request", fake_http_request)

    out = run_action(XueqiuChannel(), "search", {"query": "BRK.B"}, only_backend="tencent")

    assert out["ok"] is True
    assert out["items"][0]["title"] == "伯克希尔b (BRK.B)"
    assert out["items"][0]["url"] == "https://xueqiu.com/S/BRK.B"
    assert out["items"][0]["raw"]["symbol"] == "BRK.B"


# --- can_handle ---

def test_can_handle_matches_xueqiu_hosts():
    ch = XueqiuChannel()
    for url in ["https://xueqiu.com/S/SH600519", "https://XUEQIU.COM/u/123", "https://www.xueqiu.com"]:
        assert ch.can_handle(url) is True, url
    for url in ["https://example.com", "https://twitter.com", ""]:
        assert ch.can_handle(url) is False, url


# --- _strip_html (pure helper) ---

def test_strip_html_removes_tags_and_decodes_entities():
    assert _strip_html("<p>hello&nbsp;<b>world</b></p>") == "hello world"
    assert _strip_html("a &amp; b &lt;c&gt;") == "a & b <c>"
    assert _strip_html("   <br/>  padded  ") == "padded"


# --- check(): single public endpoint, items present/empty/error ---









# --- get_stock_quote: field mapping + missing-data fallback ---





# --- search_stock: mapping + limit ---





def test_hot_posts_use_the_current_homepage_feed(monkeypatch):
    from agent_reach.runtime import session_reuse

    preparation = []
    monkeypatch.setattr(session_reuse, "prepare", preparation.append)

    def evaluate(url, expression, *, timeout):
        assert url == "https://www.xueqiu.com/"
        assert "/statuses/hot/listV3.json?source=hot&page=1" in expression
        return {"status": 200, "data": {"list": [None, {
            "id": 21, "title": "热门帖子", "description": "<p>正文 &amp; 讨论</p>", "fav_count": 16,
            "user": {"id": 35, "screen_name": "作者"},
        }]}}

    monkeypatch.setattr(xueqiu, "evaluate_page", evaluate)
    items = XueqiuChannel()._xq_hot_posts(limit=1, timeout=5)

    assert preparation == ["xueqiu"]
    assert len(items) == 1
    assert items[0]["url"] == "https://www.xueqiu.com/35/21"
    assert items[0]["title"] == "热门帖子"
    assert items[0]["text"] == "正文 & 讨论"
    assert items[0]["raw"]["likes"] == 16


@pytest.mark.parametrize("response, code", [
    ({"status": 401}, "NEED_LOGIN"),
    ({"status": 403}, "PLATFORM_BLOCKED"),
    ({"status": 429}, "RATE_LIMITED"),
    ({"status": 200, "challenge": True}, "PLATFORM_BLOCKED"),
    ({"status": 200, "data": {"list": None}}, "UPSTREAM_BROKEN"),
])
def test_hot_posts_classify_homepage_errors(monkeypatch, response, code):
    monkeypatch.setattr(xueqiu, "evaluate_page", lambda *a, **kw: response)
    with pytest.raises(ReachError) as raised:
        xueqiu._current_hot_posts(5)
    assert raised.value.code == code















# --- get_hot_stocks: ranking + code/symbol fallback ---


@pytest.mark.parametrize("text,expected", [
    ("<p>&quot;A&quot; &#39;B&#39;</p>", "\"A\" 'B'"),
    ("<p>&#20013;&#x6587; &mdash; &#x1F680;</p>", "中文 — 🚀"),
    ("&amp;lt;b&amp;gt;literal&amp;lt;/b&amp;gt;", "&lt;b&gt;literal&lt;/b&gt;"),
    ("a&#160;b&#xA0;c", "a b c"),
])
def test_strip_html_decodes_named_and_numeric_entities_once(text, expected):
    assert _strip_html(text) == expected
