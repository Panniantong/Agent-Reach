# -*- coding: utf-8 -*-
"""Unit tests for the SJTU Shuiyuan (Discourse) read-only channel."""

import io
import json
import time
import urllib.error
from email.message import Message

import pytest

from agent_reach.channels import get_channel
from agent_reach.channels.shuiyuan import (
    ShuiyuanChannel,
    _html_to_text,
    _parse_topic_target,
    _validate_api_url,
)
from agent_reach.runtime import browser, cdp
from agent_reach.runtime.result import BAD_INPUT, NEED_LOGIN, NOT_FOUND, RATE_LIMITED, ReachError


class _FakeResponse:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self, n: int = -1) -> bytes:
        return self._raw if n < 0 else self._raw[:n]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def test_shuiyuan_registered_and_url_matching():
    ch = get_channel("shuiyuan")
    assert isinstance(ch, ShuiyuanChannel)
    assert ch.can_handle("https://shuiyuan.sjtu.edu.cn/t/topic/12345")
    assert ch.can_handle("https://shuiyuan.sjtu.edu.cn/t/topic/12345/6")
    assert not ch.can_handle("https://shuiyuan.sjtu.edu.cn.evil.test/t/topic/1")
    assert not ch.can_handle("https://user:pass@shuiyuan.sjtu.edu.cn/t/topic/1")
    assert not ch.can_handle("https://v2ex.com/t/123")


def test_parse_topic_target_and_validate_api_url():
    assert _parse_topic_target("12345") == (12345, None)
    assert _parse_topic_target("https://shuiyuan.sjtu.edu.cn/t/topic/12345") == (12345, None)
    assert _parse_topic_target("https://shuiyuan.sjtu.edu.cn/t/some-slug/98765/4") == (98765, 4)

    for bad in ("0", "https://example.com/t/topic/1", "https://shuiyuan.sjtu.edu.cn/categories", "http://shuiyuan.sjtu.edu.cn/t/topic/1"):
        with pytest.raises(ReachError) as exc:
            _parse_topic_target(bad)
        assert exc.value.code == BAD_INPUT

    _validate_api_url("https://shuiyuan.sjtu.edu.cn/search.json?q=test")
    with pytest.raises(ValueError):
        _validate_api_url("https://evil.example/search.json")


def test_html_to_text_preserves_structure():
    cooked = "<p>第一段&amp;重点</p><p>第二行<br>换行</p><ul><li>条目一</li><li>条目二</li></ul>"
    assert _html_to_text(cooked) == "第一段&重点\n第二行\n换行\n- 条目一\n- 条目二"


def test_search_uses_saved_session_cookies_without_starting_browser(monkeypatch):
    from agent_reach.channels import shuiyuan as mod

    browser.browser_root().mkdir(parents=True, exist_ok=True)
    future = time.time() + 86400
    (browser.browser_root() / "session.json").write_text(
        json.dumps(
            {
                "cookies": [
                    {"name": "_t", "value": "SECRET_TOKEN", "domain": "shuiyuan.sjtu.edu.cn", "path": "/", "expires": future},
                    {"name": "keepalive", "value": "k1", "domain": "shuiyuan.sjtu.edu.cn", "path": "/", "expires": future},
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(browser, "is_running", lambda: False)

    seen_req = {}

    class _FakeOpener:
        def open(self, req, timeout=None):
            seen_req["url"] = req.full_url
            seen_req["cookie"] = req.get_header("Cookie")
            return _FakeResponse(
                {
                    "topics": [
                        {
                            "id": 42001,
                            "title": "Naive AI 上海实习内推",
                            "posts_count": 12,
                            "reply_count": 11,
                            "like_count": 25,
                            "views": 600,
                            "category_id": 88,
                            "tags": ["实习"],
                            "created_at": "2026-12-28T08:00:00.000Z",
                        }
                    ],
                    "posts": [
                        {
                            "id": 1001,
                            "topic_id": 42001,
                            "post_number": 1,
                            "username": "alice",
                            "created_at": "2026-12-28T08:00:00.000Z",
                            "blurb": "上海团队招世界模型实习生，可每周三天线下",
                        },
                        {
                            "id": 1002,
                            "topic_id": 42001,
                            "post_number": 3,
                            "username": "bob",
                            "created_at": "2026-12-28T09:00:00.000Z",
                            "blurb": "重复同帖楼层应被去重",
                        },
                    ],
                }
            )

    monkeypatch.setattr(mod.urllib.request, "build_opener", lambda *a, **k: _FakeOpener())

    items = ShuiyuanChannel()._api_search(query="Naive AI 实习", limit=5, order="latest", timeout=15.0)
    assert "order%3Alatest" in seen_req["url"]
    assert "_t=SECRET_TOKEN" in seen_req["cookie"]
    assert len(items) == 1
    assert items[0]["title"] == "Naive AI 上海实习内推"
    assert items[0]["url"] == "https://shuiyuan.sjtu.edu.cn/t/topic/42001"
    assert items[0]["author"] == "alice"
    assert "世界模型" in items[0]["text"]


def test_read_topic_formats_op_and_replies(monkeypatch):
    from agent_reach.channels import shuiyuan as mod

    monkeypatch.setattr(
        mod,
        "_get_json",
        lambda path, **k: {
            "id": 555,
            "title": "交大校友具身实习直推",
            "created_at": "2026-12-29T10:00:00.000Z",
            "views": 320,
            "posts_count": 2,
            "like_count": 10,
            "category_id": 42,
            "tags": ["具身智能"],
            "post_stream": {
                "posts": [
                    {
                        "post_number": 1,
                        "username": "mentor_sjtu",
                        "created_at": "2026-12-29T10:00:00.000Z",
                        "cooked": "<p>欢迎本科大三投递，上海3天线下。</p>",
                    },
                    {
                        "post_number": 2,
                        "username": "student_x",
                        "created_at": "2026-12-29T11:00:00.000Z",
                        "cooked": "<p>已发简历，请问支持27春吗？</p>",
                    },
                ]
            },
        },
    )

    items = ShuiyuanChannel()._api_read(target="https://shuiyuan.sjtu.edu.cn/t/topic/555", limit=10, timeout=15.0)
    assert len(items) == 1
    assert items[0]["title"] == "交大校友具身实习直推"
    assert "欢迎本科大三投递" in items[0]["text"]
    assert "--- #2 @student_x (2026-12-29) ---" in items[0]["text"]
    assert items[0]["raw"]["exhaustive"] is True


def test_missing_cookie_and_403_return_need_login_without_leaking_secrets(monkeypatch):
    from agent_reach.channels import shuiyuan as mod
    from agent_reach.runtime import session_reuse

    monkeypatch.setattr(browser, "is_running", lambda: False)
    monkeypatch.setattr(session_reuse, "prepare", lambda *a, **k: {"source": "saved-profile", "copied_cookies": 0})
    with pytest.raises(ReachError) as exc:
        ShuiyuanChannel()._api_search(query="实习", limit=5, order="", timeout=15.0)
    assert exc.value.code == NEED_LOGIN

    # With a stale _t cookie, HTTP 403 not_logged_in maps to NEED_LOGIN.
    monkeypatch.setattr(browser, "is_running", lambda: True)
    monkeypatch.setattr(
        cdp,
        "cookies",
        lambda domain: [{"name": "_t", "value": "STALE_SECRET", "domain": "shuiyuan.sjtu.edu.cn", "expires": -1}],
    )

    class _403Opener:
        def open(self, req, timeout=None):
            raise urllib.error.HTTPError(
                req.full_url,
                403,
                "Forbidden",
                Message(),
                io.BytesIO(b'{"errors":["\xe6\x82\xa8\xe9\x9c\x80\xe8\xa6\x81\xe7\x99\xbb\xe5\xbd\x95"],"error_type":"not_logged_in"}'),
            )

    monkeypatch.setattr(mod.urllib.request, "build_opener", lambda *a, **k: _403Opener())
    with pytest.raises(ReachError) as exc2:
        ShuiyuanChannel()._api_search(query="实习", limit=5, order="", timeout=15.0)
    assert exc2.value.code == NEED_LOGIN
    assert "STALE_SECRET" not in exc2.value.message


def test_429_and_empty_search_and_categories(monkeypatch):
    from agent_reach.channels import shuiyuan as mod

    monkeypatch.setattr(mod, "_resolve_cookie_header", lambda: "_t=ok")

    class _429Opener:
        def open(self, req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", Message(), io.BytesIO(b""))

    monkeypatch.setattr(mod.urllib.request, "build_opener", lambda *a, **k: _429Opener())
    with pytest.raises(ReachError) as exc:
        ShuiyuanChannel()._api_latest(category="", limit=5, timeout=15.0)
    assert exc.value.code == RATE_LIMITED

    monkeypatch.setattr(mod, "_get_json", lambda path, **k: {"topics": [], "posts": []})
    with pytest.raises(ReachError) as exc_nf:
        ShuiyuanChannel()._api_search(query="unlikely-xyz", limit=5, order="", timeout=15.0)
    assert exc_nf.value.code == NOT_FOUND

    monkeypatch.setattr(
        mod,
        "_get_json",
        lambda path, **k: {
            "category_list": {
                "categories": [
                    {"id": 64, "name": "就业招聘", "slug": "jobs", "topic_count": 500, "description_text": "实习与校招"}
                ]
            }
        }
        if path == "/categories.json"
        else {
            "users": [{"id": 7, "username": "sjtu_hr"}],
            "topic_list": {
                "topics": [
                    {"id": 999, "title": "上海AI实习", "posts_count": 3, "views": 120, "like_count": 4, "posters": [{"user_id": 7}]}
                ]
            },
        },
    )
    cats = ShuiyuanChannel()._api_categories(limit=10, timeout=15.0)
    assert cats[0]["title"] == "就业招聘"
    assert cats[0]["url"] == "https://shuiyuan.sjtu.edu.cn/c/jobs/64"

    latest = ShuiyuanChannel()._api_latest(category="就业招聘", limit=5, timeout=15.0)
    assert latest[0]["title"] == "上海AI实习"
    assert latest[0]["author"] == "sjtu_hr"
