# -*- coding: utf-8 -*-
"""linux.do (L站) — Discourse forum through the upstream OpenCLI adapter."""

import re

from agent_reach.backends.opencli import opencli_call, opencli_items
from agent_reach.channels._opencli_site import OpenCLISiteChannel
from agent_reach.runtime.result import BAD_INPUT, NOT_FOUND, ReachError

from .base import Action, Param

_LOGIN_HINT = (
    "Run `agent-reach login linuxdo` to open the Agent Reach dedicated browser. "
    "Reach first tries the existing local site login; the user completes any remaining login. "
    "Never ask for a password."
)
#: Discourse topic links look like /t/<slug>/<id> or /t/<id>; bare ids are accepted too.
_TOPIC_LINK = re.compile(r"/t/(?:[^/]+/)?(\d+)(?:\D|$)")
_MAX_LIMIT = 50


class LinuxDoChannel(OpenCLISiteChannel):
    name = "linuxdo"
    description = "linux.do(L 站)话题搜索、帖子与回复"

    level = "optional"
    site = "linux-do"
    domains = ("linux.do",)
    login_url = "https://linux.do/"
    #: Discourse sets this cookie only for logged-in users.
    login_cookie = "_discourse_session"
    login_hint = "linux.do"

    actions = (
        Action(
            "search",
            "Search topics on linux.do",
            (
                Param("query", "what to search for"),
                Param("limit", "max results", required=False, type=int, default=5),
            ),
            (("opencli", "_ld_search"),),
            live_test={"query": "AI", "limit": 2},
            public_web=("linux.do/",),
        ),
        Action(
            "read",
            "Read a topic: first-page posts and replies (Discourse loads more on scroll)",
            (
                Param("target", "topic id or linux.do topic link"),
                Param("limit", "max posts", required=False, type=int, default=20),
            ),
            (("opencli", "_ld_read"),),
            public_web=("linux.do/",),
        ),
        Action(
            "body",
            "Read the topic main post as Markdown",
            (Param("target", "topic id or linux.do topic link"),),
            (("opencli", "_ld_body"),),
        ),
        Action(
            "latest",
            "Topic feed; tag and category views need a logged-in session",
            (
                Param("view", "latest, tag or category", required=False, default="latest"),
                Param("tag", "tag name for view=tag", required=False),
                Param("category", "category slug for view=category", required=False),
                Param("limit", "max results", required=False, type=int, default=10),
            ),
            (("opencli", "_ld_latest"),),
            live_test={"view": "latest", "limit": 3},
        ),
    )

    def validate_params(self, action, params):
        if action in ("search", "read", "latest"):
            limit = params.get("limit")
            if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= _MAX_LIMIT:
                raise ReachError(BAD_INPUT, f"limit must be between 1 and {_MAX_LIMIT}")
        if action == "latest":
            view = params.get("view") or "latest"
            if view not in ("latest", "tag", "category"):
                raise ReachError(BAD_INPUT, "view must be one of latest, tag, category")
            if view == "tag" and not params.get("tag"):
                raise ReachError(BAD_INPUT, "view=tag needs a tag name")
            if view == "category" and not params.get("category"):
                raise ReachError(BAD_INPUT, "view=category needs a category slug")

    # ── unified entry backends ──

    def _ld_search(self, *, query: str, limit: int, timeout: float) -> list:
        rows = opencli_call(
            self.site, ["search", str(query), "--limit", str(limit)],
            timeout=timeout, login_hint=_LOGIN_HINT, channel=self.name,
        )
        items = opencli_items(rows)[:limit]
        if not items:
            raise ReachError(NOT_FOUND, "no topics matched the query")
        return items

    def _ld_read(self, *, target: str, limit: int, timeout: float) -> list:
        topic_id = self._topic_id(target)
        rows = opencli_call(
            self.site, ["topic", str(topic_id), "--limit", str(limit)],
            timeout=timeout, login_hint=_LOGIN_HINT, channel=self.name,
        )
        items = opencli_items(rows)
        if not items:
            raise ReachError(NOT_FOUND, f"topic {topic_id} returned no posts")
        for item in items:
            if not item.get("url"):
                item["url"] = f"https://linux.do/t/topic/{topic_id}"
        return items

    def _ld_body(self, *, target: str, timeout: float) -> list:
        topic_id = self._topic_id(target)
        rows = opencli_call(
            self.site, ["topic-content", str(topic_id)],
            timeout=timeout, login_hint=_LOGIN_HINT, channel=self.name,
        )
        items = opencli_items(rows)
        if not items:
            raise ReachError(NOT_FOUND, f"topic {topic_id} has no readable body")
        items[0]["url"] = f"https://linux.do/t/topic/{topic_id}"
        return items[:1]

    def _ld_latest(self, *, view: str, tag: str, category: str, limit: int, timeout: float) -> list:
        args = ["feed", "--view", str(view or "latest"), "--limit", str(limit)]
        if tag:
            args += ["--tag", str(tag)]
        if category:
            args += ["--category", str(category)]
        rows = opencli_call(self.site, args, timeout=timeout, login_hint=_LOGIN_HINT, channel=self.name)
        items = opencli_items(rows)[:limit]
        if not items:
            raise ReachError(
                NOT_FOUND,
                "feed returned nothing; tag and category views need a logged-in session",
            )
        return items

    @staticmethod
    def _topic_id(target) -> int:
        """Accept a bare topic id or any linux.do /t/<slug>/<id> link."""
        text = str(target).strip()
        if text.isdigit():
            return int(text)
        match = _TOPIC_LINK.search(text)
        if not match:
            raise ReachError(BAD_INPUT, "target must be a topic id or a linux.do /t/<id> link")
        return int(match.group(1))