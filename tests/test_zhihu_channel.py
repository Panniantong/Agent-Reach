"""Zhihu URL routing, browser lifecycle and ordered answer feeds."""

import json
import shutil
import subprocess
from unittest.mock import Mock, call

import pytest

from agent_reach.backends import zhihu
from agent_reach.channels import get_channel
from agent_reach.runtime import cli
from agent_reach.runtime.dispatch import run_action

QUESTION = "https://www.zhihu.com/question/123"
ANSWER = QUESTION + "/answer/2109876543210987654"
ARTICLE = "https://zhuanlan.zhihu.com/p/123"


@pytest.fixture
def channel(monkeypatch):
    monkeypatch.setattr(zhihu.session_reuse, "prepare", Mock())
    monkeypatch.setattr(zhihu.cdp, "call", Mock())
    ch = get_channel("zhihu")
    assert ch.level == "optional"
    return ch


def _row(url):
    return {"type": "article" if "/p/" in url else "answer", "url": url,
            "id": url.split("/")[-1], "author": "作者", "text": "正文\n" * 500}


def _pages(*pages):
    zhihu.cdp.call.side_effect = [
        {"targetId": "test-tab"}, *({"result": {"value": page}} for page in pages), {},
    ]


@pytest.mark.parametrize("url", [ANSWER, ARTICLE])
def test_read_routes_and_preserves_full_text(channel, capsys, url):
    _pages({}, {"rows": [_row(url)]})
    assert cli.main(["read", url + "/?utm_source=ignored#fragment"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["channel"] == "zhihu"
    assert out["items"][0]["text"] == _row(url)["text"]
    assert out["items"][0]["url"] == url
    zhihu.session_reuse.prepare.assert_called_once_with("zhihu")
    assert zhihu.cdp.call.call_args_list[0] == call("Target.createTarget", {"url": url, "background": True})
    zhihu.cdp.call.assert_called_with("Target.closeTarget", {"targetId": "test-tab"})


@pytest.mark.parametrize("target", [
    "https://www.zhihu.com.evil.test/question/123/answer/456",
    "https://user@www.zhihu.com/question/123/answer/456",
    "https://zhihu.com:80/p/123",
    "https://zhihu.com/people/test", "https://evil.test/p/123",
    "file://www.zhihu.com/p/123", "https://zhihu.com/p/../123",
    "https://zhihu.com/question/123/answer/45a", QUESTION, "123",
])
def test_unsupported_read_does_not_start_browser(channel, target):
    assert not channel.can_handle(target)
    result = run_action(channel, "read", {"target": target})
    assert result["error"]["code"] == "BAD_INPUT"
    zhihu.session_reuse.prepare.assert_not_called()


@pytest.mark.parametrize("params", [
    {"target": ARTICLE}, {"target": "0"}, {"target": "123", "limit": 51},
    {"target": "123", "sort": "votes"}, {"target": "123", "limit": 0},
])
def test_invalid_list_args_before_setup(channel, params):
    assert run_action(channel, "answers", params)["error"]["code"] == "BAD_INPUT"
    zhihu.session_reuse.prepare.assert_not_called()


@pytest.mark.parametrize("target", ["123", QUESTION, ANSWER])
def test_paginate_in_site_order_without_leaking_cursor(channel, target):
    second = QUESTION + "/answer/2"
    _pages({"rows": [_row(ANSWER)], "next": "private-cursor"},
           {"rows": [_row(ANSWER), _row(second), _row(QUESTION + "/answer/1")]})
    out = run_action(channel, "answers", {"target": target, "limit": 2, "sort": "updated"})
    assert [i["url"] for i in out["items"]] == [ANSWER, second]
    assert [i["raw"]["rank"] for i in out["items"]] == [1, 2]
    assert "private-cursor" not in json.dumps(out)
    assert zhihu.cdp.call.call_args_list[0].args[1]["url"] == QUESTION + "/answers/updated"


@pytest.mark.parametrize(("error", "code"), [
    ("login", "NEED_LOGIN"), ("limited", "RATE_LIMITED"), ("blocked", "PLATFORM_BLOCKED"),
    ("missing", "NOT_FOUND"), ("unexpected", "UPSTREAM_BROKEN"),
])
def test_browser_errors_close_only_the_created_tab(channel, error, code):
    _pages({"error": error})
    assert run_action(channel, "read", {"target": ANSWER})["error"]["code"] == code
    zhihu.cdp.call.assert_called_with("Target.closeTarget", {"targetId": "test-tab"})


@pytest.mark.skipif(not shutil.which("node"), reason="browser channel requires Node")
def test_extractor_ignores_other_answers_and_untrusted_next_links():
    # Exercise the actual page script without a browser, account or network.
    script = """
const extract = (""" + zhihu._EXTRACT + """);
const url = """ + json.dumps(ANSWER) + """;
global.location = new URL(url);
global.document = {
  readyState: 'complete', body: {}, querySelector: () => null,
  querySelectorAll: () => ['https://www.zhihu.com/question/123/answer/1', url].map(link => ({
    querySelector: selector => selector.includes('itemprop="url"') ?
      {content:link} : {innerText:link === url ? 'requested' : 'unrelated'}
  }))
};
global.fetch = () => { throw Error('unexpected network access'); };
(async () => {
  const answer = await extract(url, 'answer');
  global.location = new URL('https://www.zhihu.com/question/123');
  const bad = await extract(location.href, 'answers', 'https://other.test/api/v4/questions/123/feeds');
  console.log(JSON.stringify([answer, bad]));
})();
"""
    result = subprocess.run(["node", "-e", script], capture_output=True, check=True, timeout=10)
    answer, bad = json.loads(result.stdout)
    assert [r["text"] for r in answer["rows"]] == ["requested"]
    assert answer["rows"][0]["id"] == "2109876543210987654"
    assert bad == {"error": "unexpected"}
