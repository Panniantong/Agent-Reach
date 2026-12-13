"""Read Zhihu in the shared Agent Reach browser."""

import re
from urllib.parse import urlsplit

from agent_reach.backends.zhihu import read_page
from agent_reach.runtime.result import BAD_INPUT, ReachError

from .base import Action, Channel, Param

_QUESTION = "https://www.zhihu.com/question/32048560"
_ID = r"[1-9][0-9]*"


def _target(value: str, *, question: bool = False) -> str:
    """Rebuild a first-party URL. Never forward tracking parameters or fragments."""
    if question and re.fullmatch(_ID, value):
        return f"https://www.zhihu.com/question/{value}"
    try:
        url = urlsplit(value)
    except ValueError:
        raise ReachError(BAD_INPUT, "Invalid Zhihu URL") from None
    if url.scheme in ("https", "http") and "\\" not in value:
        host = url.netloc.lower()
        if host in ("www.zhihu.com", "zhihu.com", "m.zhihu.com"):
            match = re.fullmatch(rf"/question/({_ID})(?:/answer/({_ID}))?/?", url.path)
            if match:
                base = f"https://www.zhihu.com/question/{match[1]}"
                if question:
                    return base
                if match[2]:
                    return f"{base}/answer/{match[2]}"
            if not question and re.fullmatch(rf"/answer/{_ID}/?", url.path):
                return "https://www.zhihu.com" + url.path.rstrip("/")
        if not question and host in ("zhuanlan.zhihu.com", "www.zhihu.com", "zhihu.com"):
            if re.fullmatch(rf"/p/{_ID}/?", url.path):
                return "https://zhuanlan.zhihu.com" + url.path.rstrip("/")
    expected = "question ID or question/answer URL" if question else "answer or article URL"
    raise ReachError(BAD_INPUT, f"Expected a Zhihu {expected}")


class ZhihuChannel(Channel):
    name = "zhihu"
    description = "知乎回答、专栏文章和问题下的回答列表"
    level = "optional"
    login_url = "https://www.zhihu.com/"
    domains = ("zhihu.com",)
    tools = ("opencli",)
    prereqs = ("node", "chrome")

    actions = (
        Action(
            "read", "Read one Zhihu answer or article",
            (Param("target", "answer or article URL"),),
            (("browser", "_read"),),
            live_test={"target": _QUESTION + "/answer/55697707"},
        ),
        Action(
            "answers", "List answer previews in the order shown on Zhihu",
            (Param("target", "question ID, question URL or answer URL"),
             Param("limit", "max answers (1..50)", required=False, type=int, default=10),
             Param("sort", "default or updated", required=False, default="default")),
            (("browser", "_answers"),),
            live_test={"target": _QUESTION, "limit": 2},
        ),
    )

    def can_handle(self, url: str) -> bool:
        try:
            _target(url)
            return True
        except ReachError:
            return False

    def validate_params(self, action, params):
        _target(params["target"], question=action == "answers")
        if action == "answers":
            if not 1 <= params["limit"] <= 50:
                raise ReachError(BAD_INPUT, "limit must be between 1 and 50")
            if params["sort"] not in ("default", "updated"):
                raise ReachError(BAD_INPUT, "sort must be default or updated")

    def _read(self, *, target, timeout):
        url = _target(target)
        return read_page(url, "article" if "/p/" in url else "answer", timeout=timeout)

    def _answers(self, *, target, sort, limit, timeout):
        url = _target(target, question=True)
        if sort == "updated":
            url += "/answers/updated"
        return read_page(url, "answers", limit=limit, timeout=timeout)
