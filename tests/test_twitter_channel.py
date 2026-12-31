# -*- coding: utf-8 -*-
"""Tests for the no-login `twitter read` action (X embed endpoint, then Jina)."""

import io
import json
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from agent_reach.channels import twitter as tw
from agent_reach.channels.twitter import TwitterChannel
from agent_reach.runtime.dispatch import run_action
from agent_reach.runtime.result import BAD_INPUT, NOT_FOUND, UPSTREAM_BROKEN, ReachError, make_item

TWEET = {
    "__typename": "Tweet",
    "id_str": "2130037478379663637",
    "created_at": "2026-12-07T20:31:00.000Z",
    "lang": "en",
    "favorite_count": 55678,
    "conversation_count": 935,
    "text": "First look at @NASARoman&#39;s view. Dive in: https://t.co/abc https://t.co/pic",
    "entities": {
        "urls": [{"url": "https://t.co/abc", "expanded_url": "https://www.nasa.gov/RomanFirstImages/"}],
        "media": [{"url": "https://t.co/pic"}],
    },
    "mediaDetails": [
        {"type": "photo", "media_url_https": "https://pbs.twimg.com/media/a.jpg", "ext_alt_text": "A nebula"},
        {
            "type": "video",
            "media_url_https": "https://pbs.twimg.com/thumb.jpg",
            "video_info": {"variants": [
                {"content_type": "application/x-mpegURL", "url": "https://video.twimg.com/v.m3u8"},
                {"content_type": "video/mp4", "bitrate": 832000, "url": "https://video.twimg.com/low.mp4"},
                {"content_type": "video/mp4", "bitrate": 2176000, "url": "https://video.twimg.com/high.mp4"},
            ]},
        },
    ],
    "user": {"screen_name": "NASA", "name": "NASA"},
    "quoted_tweet": {"id_str": "99", "text": "Quoted &amp; text", "user": {"screen_name": "NASARoman"}},
}


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _respond(body):
    return _Resp(json.dumps(body).encode("utf-8") if not isinstance(body, bytes) else body)


# --- routing ---

@pytest.mark.parametrize("url", [
    "https://x.com/NASA/status/2130037478379663637",
    "https://twitter.com/jack/status/20?s=20",
    "https://x.com/NASA/status/2130037478379663637/photo/1",
    "https://mobile.twitter.com/i/web/status/20",
    "https://x.com/i/status/20",
])
def test_can_handle_tweet_links(url):
    assert TwitterChannel().can_handle(url)


@pytest.mark.parametrize("url", [
    "https://x.com/NASA",  # profiles stay with the Web channel's reader
    "https://x.com/search?q=nasa",
    "https://x.com/NASA/status/",
    "https://x.com/NASA/status/１２３",
    "https://x.com.evil.test/NASA/status/1",
    "https://example.com/NASA/status/1",
])
def test_can_handle_rejects_non_tweet_links(url):
    assert not TwitterChannel().can_handle(url)


@pytest.mark.parametrize(("target", "expected"), [
    ("20", "20"),
    (" https://x.com/NASA/status/2130037478379663637/video/1 ", "2130037478379663637"),
    ("https://twitter.com/jack/statuses/20", "20"),
])
def test_tweet_id_parsing(target, expected):
    assert tw._tweet_id(target) == expected


@pytest.mark.parametrize("target", ["https://x.com/NASA", "²", "1" * 26])
def test_read_rejects_invalid_targets_before_any_request(target):
    with patch.object(tw.urllib.request, "urlopen") as urlopen:
        out = run_action(TwitterChannel(), "read", {"target": target})
    assert out["ok"] is False and out["error"]["code"] == BAD_INPUT
    urlopen.assert_not_called()


# --- embed endpoint ---

def test_token_matches_the_embed_widget_formula():
    # Expected values from Node: ((id / 1e15) * Math.PI).toString(36).replace(/(0+|\.)/g, "")
    assert tw._syndication_token("20") == "6dq1a2xwd93"
    assert tw._syndication_token("1") == "bhi2ay3f28n"
    assert tw._syndication_token("2130037478379663637") == "55vpka55ny9"
    assert tw._syndication_token("1234567890123456789") == "2zqic77uqyk"


def test_read_shapes_the_embed_tweet():
    with patch.object(tw.urllib.request, "urlopen", return_value=_respond(TWEET)) as urlopen:
        out = run_action(TwitterChannel(), "read", {"target": "https://x.com/NASA/status/2130037478379663637"})

    assert out["ok"] is True and out["backend"] == "x-embed"
    request = urlopen.call_args.args[0]
    query = parse_qs(urlsplit(request.full_url).query)
    assert request.full_url.startswith("https://cdn.syndication.twimg.com/tweet-result?")
    assert query["id"] == ["2130037478379663637"] and query["token"]
    assert request.get_header("User-agent").startswith("agent-reach/")

    item = out["items"][0]
    assert item["url"] == "https://x.com/NASA/status/2130037478379663637"
    assert item["author"] == "NASA"
    assert item["published_at"] == "2026-12-07T20:31:00.000Z"
    assert item["text"].startswith("First look at @NASARoman's view. Dive in: https://www.nasa.gov/RomanFirstImages/")
    assert "t.co" not in item["text"]
    assert item["text"].endswith("Quoting @NASARoman: Quoted & text")
    raw = item["raw"]
    assert raw["likes"] == 55678 and raw["replies"] == 935
    assert raw["media"] == [
        {"type": "photo", "url": "https://pbs.twimg.com/media/a.jpg", "alt_text": "A nebula"},
        {"type": "video", "url": "https://video.twimg.com/high.mp4", "alt_text": None},
    ]
    assert raw["quoted"] == {"id": "99", "author": "NASARoman", "text": "Quoted & text"}


def test_long_post_says_it_is_truncated():
    tweet = {**TWEET, "note_tweet": {"id": "Tm90ZQ=="}, "quoted_tweet": None}
    with patch.object(tw.urllib.request, "urlopen", return_value=_respond(tweet)):
        out = run_action(TwitterChannel(), "read", {"target": "2130037478379663637"})
    item = out["items"][0]
    assert item["raw"]["truncated"] is True
    assert "agent-reach twitter read 2130037478379663637 --backend jina" in item["text"]
    assert TWEET["user"]["screen_name"] == item["author"]


def test_short_post_is_not_marked_truncated():
    with patch.object(tw.urllib.request, "urlopen", return_value=_respond(TWEET)):
        out = run_action(TwitterChannel(), "read", {"target": "20"})
    assert out["items"][0]["raw"]["truncated"] is False
    assert "Long post" not in out["items"][0]["text"]


def test_missing_tweet_is_not_found_and_skips_jina():
    error = HTTPError("u", 404, "Not Found", {}, None)
    with patch.object(tw.urllib.request, "urlopen", side_effect=error), \
         patch.object(TwitterChannel, "_jina_read") as jina:
        out = run_action(TwitterChannel(), "read", {"target": "1"})
    assert out["ok"] is False and out["error"]["code"] == NOT_FOUND
    jina.assert_not_called()


@pytest.mark.parametrize("failure", [
    HTTPError("u", 429, "Too Many Requests", {}, None),
    HTTPError("u", 503, "Unavailable", {}, None),
    None,  # tombstone
    b"",   # empty body
    {"error": "tweet unavailable"},
])
def test_embed_failures_fall_back_to_jina(failure):
    if isinstance(failure, HTTPError):
        kwargs = {"side_effect": failure}
    elif failure is None:
        kwargs = {"return_value": _respond({"__typename": "TweetTombstone"})}
    else:
        kwargs = {"return_value": _respond(failure)}
    jina_item = make_item(url="https://x.com/jack/status/20", text="just setting up my twttr")
    with patch.object(tw.urllib.request, "urlopen", **kwargs), \
         patch.object(TwitterChannel, "_jina_read", return_value=[jina_item]):
        out = run_action(TwitterChannel(), "read", {"target": "https://x.com/jack/status/20"})
    assert out["ok"] is True and out["backend"] == "jina"
    assert out["meta"]["attempts"][0]["result"] == UPSTREAM_BROKEN
    # A limit on the public endpoint must not cool down the logged-in actions.
    from agent_reach.runtime.dispatch import cooldown
    assert cooldown("twitter") is None


def test_jina_fallback_reads_a_tweet_url_for_bare_ids():
    with patch("agent_reach.channels.web.WebChannel._jina_read", return_value=[make_item(text="t")]) as jina:
        TwitterChannel()._jina_read(target="20", timeout=5)
    assert jina.call_args.kwargs["target"] == "https://x.com/i/status/20"


def test_bad_json_is_upstream_broken():
    with patch.object(tw.urllib.request, "urlopen", return_value=_respond(b"<html>")):
        with pytest.raises(ReachError) as exc:
            tw._get_syndication("20", 5)
    assert exc.value.code == UPSTREAM_BROKEN


@pytest.mark.parametrize("backend,expected", [
    (None, "twitter"), ("x-embed", "twitter"), ("jina", "twitter"), ("exa", "web"),
])
def test_read_sends_an_explicit_exa_backend_to_the_web_channel(monkeypatch, capsys, backend, expected):
    from agent_reach.runtime import cli

    monkeypatch.setattr(cli, "run_action", lambda ch, action, params, **kwargs: {"ok": True, "channel": ch.name})
    argv = ["read", "https://x.com/jack/status/20"] + (["--backend", backend] if backend else [])
    assert cli.main(argv) == 0
    assert json.loads(capsys.readouterr().out)["channel"] == expected
