"""Optional append-only JSONL read receipts for citation and audit.

Off by default. Enable in either of these ways:

- Set ``AGENT_REACH_RECEIPT_LOG`` to a file path. The values ``1``, ``true``,
  ``yes`` or ``on`` use ``~/.agent-reach/read-receipts.jsonl``; ``0``,
  ``false``, ``no``, ``off`` or an empty value disable receipts even when the
  config enables them.
- Set ``receipt_log`` in ``config.yaml`` to a path, or to ``true`` for the
  default file.

One JSON object is appended per successful read item with only these fields:
``url``, ``channel``, ``action``, ``fetched_at``, ``auth`` (``public`` or
``login``) and ``backend``. Page text, cookies, tokens and query/fragment
secrets never enter the log; URL credentials are scrubbed. Receipt failures
are swallowed so they can never change or fail an action result.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Optional

from agent_reach.utils.paths import (
    ensure_no_symlink_path,
    make_private_dir,
    set_private_mode,
)
from agent_reach.utils.text import scrub_url_credentials

#: Actions whose result is content the caller may cite.
READ_ACTIONS = frozenset({"read", "subtitle", "transcribe"})
_TRUTHY = frozenset({"1", "true", "yes", "on"})
_FALSY = frozenset({"", "0", "false", "no", "off"})
_DEFAULT_FILENAME = "read-receipts.jsonl"


def default_path() -> Path:
    """The default receipt log, inside the Agent Reach directory."""
    from . import state

    return state.root() / _DEFAULT_FILENAME


def _setting_path(value: Any) -> Optional[Path]:
    """Interpret a receipt_log setting (bool or path string); None means disabled."""
    if isinstance(value, bool):
        return default_path() if value else None
    if isinstance(value, str):
        raw = value.strip()
        if raw.lower() in _FALSY:
            return None
        if raw.lower() in _TRUTHY:
            return default_path()
        return Path(raw).expanduser()
    return None


def log_path() -> Optional[Path]:
    """The configured receipt file, or None when receipts are disabled."""
    raw = os.environ.get("AGENT_REACH_RECEIPT_LOG")
    if raw is not None:
        return _setting_path(raw)
    try:
        from agent_reach.config import Config

        value = Config(read_only=True).get("receipt_log")
    except Exception:  # noqa: BLE001 - unreadable config must not break actions
        return None
    return _setting_path(value)


def auth_level(channel: Any, action: str, item: dict) -> str:
    """Whether this item came from public web content or a site/login path."""
    raw = item.get("raw")
    if isinstance(raw, dict) and raw.get("access") == "public":
        return "public"
    name = getattr(channel, "name", "")
    # Public actions of channels that also have a login mechanism.
    if name == "bilibili" and action in {"search", "read", "hot"}:
        return "public"
    if name == "xueqiu" and action in {"quote", "search"}:
        return "public"
    if not any(getattr(channel, attr, None) for attr in ("login_url", "login_argv", "session")):
        return "public"
    return "login"


def _url(value: Any) -> Optional[str]:
    if not isinstance(value, str) or not value.strip():
        return None
    return scrub_url_credentials(value.strip())


def _remember_owned(path: Path) -> None:
    """Let uninstall remove a receipt file kept inside the Reach directory."""
    from . import state

    try:
        path.absolute().relative_to(state.root().absolute())
    except ValueError:
        return
    ensure_no_symlink_path(path, "read receipt log")
    if not state.owned_path(path):
        state.remember_path(path, "read receipts")


def _append(path: Path, lines: list[str]) -> None:
    is_default = path == default_path()
    if is_default:
        make_private_dir(path.parent)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
    ensure_no_symlink_path(path, "read receipt log")
    _remember_owned(path)
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_APPEND
        | getattr(os, "O_NOFOLLOW", 0)
    )
    fd = os.open(path, flags, 0o600)
    try:
        if sys.platform != "win32":
            set_private_mode(fd, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            fd = -1
            handle.write("".join(lines))
            handle.flush()
    finally:
        if fd >= 0:
            os.close(fd)


def record_result(channel: Any, action: str, backend: Optional[str], items: Any) -> None:
    """Append one receipt per read item. Never raises and never alters the result."""
    if action not in READ_ACTIONS or not isinstance(items, list):
        return
    try:
        path = log_path()
        if path is None:
            return
        from . import state

        fetched_at = state.now()
        lines = []
        for item in items:
            if not isinstance(item, dict):
                continue
            receipt = {
                "url": _url(item.get("url")),
                "channel": getattr(channel, "name", None) or str(channel),
                "action": action,
                "fetched_at": fetched_at,
                "auth": auth_level(channel, action, item),
                "backend": backend,
            }
            lines.append(json.dumps(receipt, ensure_ascii=False, separators=(",", ":")) + "\n")
        if lines:
            _append(path, lines)
    except Exception:  # noqa: BLE001 - receipts are optional and must not break reads
        return
