"""按已安装的 OpenCLI 元数据发现和转发只读站点命令。"""

from __future__ import annotations

import json
import re
from typing import Sequence

from agent_reach.backends.opencli import opencli_call, opencli_items
from agent_reach.channels.base import Action, Channel

from .dispatch import DEFAULT_TIMEOUT, run_action
from .result import BAD_INPUT, UPSTREAM_BROKEN, ReachError
from .run import CommandFailed, run_cmd

_NAME = re.compile(r"[a-z][a-z0-9-]*")
_RESERVED_OPTIONS = {
    "execute", "format", "help", "keep-tab", "profile", "site-session", "trace", "verbose", "window",
}


def _metadata(args: Sequence[str]) -> dict:
    try:
        data = json.loads(run_cmd(["opencli", *args, "-f", "json"], timeout=10))
    except CommandFailed as exc:
        raise ReachError(BAD_INPUT, "OpenCLI could not discover this command; run `agent-reach opencli list <site>`.") from exc
    except ValueError as exc:
        raise ReachError(UPSTREAM_BROKEN, "OpenCLI did not return JSON command metadata.") from exc
    if not isinstance(data, dict) or data.get("ok") is False:
        raise ReachError(UPSTREAM_BROKEN, "OpenCLI did not return usable command metadata.")
    return data


def _site(channel: Channel) -> str:
    if not channel.login_url or "opencli" not in channel.tools:
        raise ReachError(BAD_INPUT, "This entry only supports Agent Reach browser channels backed by OpenCLI.")
    return channel.name


def discover(channel: Channel) -> dict:
    site = _site(channel)
    commands = []
    offset = 0
    for _ in range(10):
        page = _metadata(["list", "--site", site, "--limit", "100", "--offset", str(offset)]).get("data")
        if not isinstance(page, dict) or not isinstance(page.get("commands"), list):
            raise ReachError(UPSTREAM_BROKEN, "OpenCLI did not return a command listing.")
        for row in page["commands"]:
            if not isinstance(row, dict) or row.get("access") != "read":
                continue
            name = row.get("command")
            if isinstance(name, str) and name.startswith(f"{site} ") and _NAME.fullmatch(name[len(site) + 1:]):
                commands.append(name)
        next_offset = page.get("nextOffset")
        if next_offset is None:
            return {"site": site, "commands": commands}
        if type(next_offset) is not int or next_offset <= offset:
            break
        offset = next_offset
    raise ReachError(UPSTREAM_BROKEN, "OpenCLI command listing did not finish within the discovery limit.")


def describe(channel: Channel, name: str) -> dict:
    site = _site(channel)
    if not _NAME.fullmatch(name):
        raise ReachError(BAD_INPUT, "Expected a single OpenCLI action name.")
    data = _metadata([site, name, "--help"])
    if (data.get("site") != site or data.get("name") != name or data.get("access") != "read"
            or data.get("browser") is not True or not isinstance(data.get("command_options"), list)):
        raise ReachError(BAD_INPUT, "Only commands explicitly marked as read-only browser adapters are allowed.")
    return data


def validate_options(data: dict, argv: Sequence[str]) -> None:
    allowed = {
        option["name"] for option in data["command_options"]
        if isinstance(option, dict) and isinstance(option.get("name"), str) and _NAME.fullmatch(option["name"])
    } - _RESERVED_OPTIONS
    for arg in argv:
        if arg.startswith("-") and (not arg.startswith("--") or arg.partition("=")[0][2:] not in allowed):
            raise ReachError(BAD_INPUT, "Only long options declared by the OpenCLI adapter can be forwarded.")


class _OpenCLIAction(Channel):
    def __init__(self, channel: Channel, action: str, argv: Sequence[str]):
        self.name = channel.name
        self._argv = (action, *argv)
        self.actions = (Action(action, "", (), (("opencli", "_invoke"),)),)

    def can_handle(self, url: str) -> bool:
        return False

    def _invoke(self, *, timeout: float) -> list[dict]:
        rows = opencli_call(self.name, self._argv, timeout=timeout,
                            login_hint=f"Run `agent-reach login {self.name}` and complete login yourself.")
        return opencli_items(rows)


def invoke(channel: Channel, name: str, argv: Sequence[str], *, timeout: float = DEFAULT_TIMEOUT) -> dict:
    data = describe(channel, name)
    validate_options(data, argv)
    # 复用正常查询路径的并发队列、搜索节流、平台冷却和结果格式。
    return run_action(_OpenCLIAction(channel, name, argv), name, {}, timeout=timeout, only_backend="opencli")
