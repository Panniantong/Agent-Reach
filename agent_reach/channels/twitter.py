# -*- coding: utf-8 -*-
"""Twitter/X — OpenCLI in the Agent Reach browser (experimental).

`read` needs no login: it reads one public tweet from X's embed endpoint
(the JSON behind embedded tweets on other sites) and falls back to the Web
channel's Jina reader.
"""

import html
import json
import math
import re
import urllib.error
import urllib.request
from typing import Any, Optional
from urllib.parse import urlencode, urlsplit

from agent_reach.backends.opencli import opencli_call, opencli_items
from agent_reach.runtime.result import BAD_INPUT, NOT_FOUND, UPSTREAM_BROKEN, ReachError, make_item
from agent_reach.utils.url import host_matches

from .base import Action, Channel, Param

_TWITTER_LOGIN_HINT = (
    "Ask the user to log in to x.com in the Agent Reach dedicated browser. Never log in on their behalf."
)

_HOSTS = ("x.com", "twitter.com")
_UA = "agent-reach/1.0"
_SYNDICATION_URL = "https://cdn.syndication.twimg.com/tweet-result"
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
# /<user>/status/<id>, /i/status/<id>, /i/web/status/<id>; also the old /statuses/ form.
_TWEET_ID = r"[0-9]{1,25}"
_STATUS_PATH_RE = re.compile(rf"^/(?:i/web|i|[A-Za-z0-9_]{{1,50}})/status(?:es)?/({_TWEET_ID})(?:/|$)")


def _x(args, timeout: float) -> list:
    items = opencli_items(opencli_call("twitter", list(args), timeout=timeout, login_hint=_TWITTER_LOGIN_HINT))
    if not items:
        raise ReachError(UPSTREAM_BROKEN, "OpenCLI finished but returned no items")
    return items


def _status_id(url: str) -> Optional[str]:
    """The tweet id in an x.com/twitter.com status link, or None."""
    if not host_matches(url, *_HOSTS):
        return None
    match = _STATUS_PATH_RE.match(urlsplit(url).path)
    return match.group(1) if match else None


def _tweet_id(target: str) -> str:
    """Accept a bare tweet id or a status link (including /photo/1, /video/1 and query strings)."""
    t = str(target).strip()
    if re.fullmatch(_TWEET_ID, t):
        return t
    tweet_id = _status_id(t)
    if tweet_id:
        return tweet_id
    raise ReachError(
        BAD_INPUT,
        "target must be a tweet link (https://x.com/<user>/status/<id>) or a tweet id",
        hint="For a profile page, use `agent-reach read <profile link>`.",
    )


_BASE36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def _float_to_base36(value: float) -> str:
    """JavaScript's Number.prototype.toString(36) for a positive float below 2**53 (V8's algorithm)."""
    whole, fraction = int(value), value - int(value)
    delta = max(0.5 * (math.nextafter(value, math.inf) - value), math.nextafter(0.0, 1.0))
    digits: list[int] = []
    if fraction >= delta:
        while True:
            fraction *= 36
            delta *= 36
            digit = int(fraction)
            digits.append(digit)
            fraction -= digit
            if (fraction > 0.5 or (fraction == 0.5 and digit & 1)) and fraction + delta > 1:
                while True:  # round up, carrying into the integer part if needed
                    if not digits:
                        whole += 1
                        break
                    last = digits.pop() + 1
                    if last < 36:
                        digits.append(last)
                        break
                break
            if fraction < delta:
                break
    text = ""
    while whole:
        text = _BASE36[whole % 36] + text
        whole //= 36
    text = text or "0"
    return text + ("." + "".join(_BASE36[d] for d in digits) if digits else "")


def _syndication_token(tweet_id: str) -> str:
    """The token X's embed widget sends: ((id / 1e15) * Math.PI).toString(36).replace(/(0+|\\.)/g, "")."""
    return re.sub(r"0+|\.", "", _float_to_base36((int(tweet_id) / 1e15) * math.pi))


def _get_syndication(tweet_id: str, timeout: float) -> dict:
    query = urlencode({"id": tweet_id, "token": _syndication_token(tweet_id), "lang": "en"})
    req = urllib.request.Request(
        f"{_SYNDICATION_URL}?{query}", headers={"User-Agent": _UA, "Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=min(timeout, 15)) as resp:
            body = resp.read(_MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise ReachError(
                NOT_FOUND, "X has no public tweet with this id (deleted, protected, or a wrong id)"
            ) from None
        # A 429 here limits this public endpoint, not the user's X account, so it
        # must not put the whole channel in cooldown; the Jina fallback still runs.
        raise ReachError(UPSTREAM_BROKEN, f"X embed endpoint answered HTTP {exc.code}") from None
    if len(body) > _MAX_RESPONSE_BYTES:
        raise ReachError(UPSTREAM_BROKEN, "X embed endpoint response is too large")
    try:
        data = json.loads(body.decode("utf-8") or "null")
    except ValueError:
        raise ReachError(UPSTREAM_BROKEN, "X embed endpoint did not return JSON") from None
    if not isinstance(data, dict) or not data:
        raise ReachError(UPSTREAM_BROKEN, "X embed endpoint returned no tweet")
    if data.get("__typename") == "TweetTombstone":
        # Age-restricted or otherwise withheld from embeds; another reader may still see it.
        raise ReachError(UPSTREAM_BROKEN, "X does not allow this tweet to be embedded")
    if not isinstance(data.get("text"), str):
        raise ReachError(UPSTREAM_BROKEN, "X embed endpoint returned an invalid tweet")
    return data


def _expand_text(tweet: dict) -> str:
    """Tweet text with t.co links expanded and the trailing media links removed."""
    text = str(tweet.get("text") or "")
    entities = tweet.get("entities") or {}
    for link in entities.get("urls") or []:
        if link.get("url") and link.get("expanded_url"):
            text = text.replace(link["url"], link["expanded_url"])
    for media in entities.get("media") or []:
        if media.get("url"):
            text = text.replace(media["url"], "")
    return html.unescape(text).strip()


def _media(tweet: dict) -> list:
    out = []
    for media in tweet.get("mediaDetails") or []:
        kind = media.get("type") or "photo"
        url = media.get("media_url_https")
        variants = (media.get("video_info") or {}).get("variants") or []
        mp4 = [v for v in variants if v.get("content_type") == "video/mp4" and v.get("url")]
        if kind in {"video", "animated_gif"} and mp4:
            url = max(mp4, key=lambda v: v.get("bitrate") or 0)["url"]
        if url:
            out.append({"type": kind, "url": url, "alt_text": media.get("ext_alt_text") or None})
    return out


def _syndication_item(tweet: dict, tweet_id: str) -> dict:
    user = tweet.get("user") or {}
    handle = user.get("screen_name") or "i"
    text = _expand_text(tweet)
    quoted = tweet.get("quoted_tweet") if isinstance(tweet.get("quoted_tweet"), dict) else None
    quote: Optional[dict[str, Any]] = None
    # Long posts (over 280 characters): the endpoint only returns the first part.
    truncated = bool(tweet.get("note_tweet"))
    if truncated:
        text += (f"\n\n[Long post: only the start is shown. Full text: "
                 f"agent-reach twitter read {tweet.get('id_str') or tweet_id} --backend jina]")
    if quoted:
        quote_handle = (quoted.get("user") or {}).get("screen_name") or "unknown"
        quote = {"id": quoted.get("id_str"), "author": quote_handle, "text": _expand_text(quoted)}
        text += f"\n\nQuoting @{quote_handle}: {quote['text']}"
    media = _media(tweet)
    raw = {
        "source": "x-embed",
        "id": tweet.get("id_str") or tweet_id,
        "author_name": user.get("name"),
        "lang": tweet.get("lang"),
        "likes": tweet.get("favorite_count"),
        "replies": tweet.get("conversation_count"),
        "in_reply_to": tweet.get("in_reply_to_screen_name"),
        "in_reply_to_id": tweet.get("in_reply_to_status_id_str"),
        "media": media,
        "quoted": quote,
        "edited": bool(tweet.get("isEdited")),
        "truncated": truncated,
    }
    return make_item(
        title=f"{user.get('name') or handle} (@{handle}) on X",
        url=f"https://x.com/{handle}/status/{raw['id']}",
        author=handle,
        published_at=tweet.get("created_at"),
        text=text,
        raw=raw,
    )


class TwitterChannel(Channel):
    name = "twitter"
    description = "Twitter/X 推文"

    # twitter-cli is not used here: even with explicit credentials it re-reads
    # browser cookies whenever verification fails.
    level = "experimental"
    login_url = "https://x.com/i/flow/login"
    tools = ("opencli",)
    prereqs = ("node", "chrome")

    def setup_problems(self):
        from agent_reach.runtime.browser_binding import setup_problems

        return setup_problems(self.name)

    actions = (
        Action(
            "read",
            "One public tweet, no login: text, author, time, likes, media, quoted tweet",
            (Param("target", "tweet link or id"),),
            (("x-embed", "_embed_read"), ("jina", "_jina_read")),
            live_test={"target": "https://x.com/jack/status/20"},
        ),
        Action(
            "search",
            "Search tweets",
            (
                Param("query", "what to search for"),
                Param("limit", "max results", required=False, type=int, default=5),
            ),
            (("opencli", "_opencli_search"),),
            live_test={"query": "openai", "limit": 2},
            public_web=("x.com/", "twitter.com/"),
        ),
        Action(
            "profile",
            "A user's profile",
            (Param("username", "handle without @"),),
            (("opencli", "_opencli_profile"),),
            live_test={"username": "OpenAI"},
        ),
        Action(
            "tweets",
            "A user's recent tweets",
            (
                Param("username", "handle without @"),
                Param("limit", "max tweets", required=False, type=int, default=5),
            ),
            (("opencli", "_opencli_tweets"),),
        ),
        Action(
            "thread",
            "A tweet with its replies",
            (Param("target", "tweet id or link"),),
            (("opencli", "_opencli_thread"),),
        ),
    )

    def can_handle(self, url: str) -> bool:
        # Only tweet links: `agent-reach read` sends profile and other X pages to the Web channel.
        return _status_id(url) is not None

    def validate_params(self, action: str, params: dict) -> None:
        if action == "read":
            _tweet_id(params["target"])

    # ── unified entry backends ──

    def _embed_read(self, *, target: str, timeout: float) -> list:
        tweet_id = _tweet_id(target)
        return [_syndication_item(_get_syndication(tweet_id, timeout), tweet_id)]

    def _jina_read(self, *, target: str, timeout: float) -> list:
        from .web import WebChannel

        url = str(target).strip()
        if re.fullmatch(_TWEET_ID, url):
            url = f"https://x.com/i/status/{url}"
        return WebChannel()._jina_read(target=url, timeout=timeout)

    def _opencli_search(self, *, query: str, limit: int, timeout: float) -> list:
        return _x(["search", query, "--limit", str(limit)], timeout)[:limit]


    def _opencli_profile(self, *, username: str, timeout: float) -> list:
        return _x(["profile", username.lstrip("@")], timeout)[:1]

    def _opencli_tweets(self, *, username: str, limit: int, timeout: float) -> list:
        return _x(["tweets", username.lstrip("@"), "--limit", str(limit)], timeout)[:limit]

    def _opencli_thread(self, *, target: str, timeout: float) -> list:
        tweet_id = str(target).rstrip("/").split("/")[-1].split("?")[0]
        return _x(["thread", tweet_id], timeout)
