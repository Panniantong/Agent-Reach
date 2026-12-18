"""Version notices from an explicit update --check only; no background process."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

from agent_reach import __version__
from agent_reach.utils.paths import (
    PrivatePathError,
    atomic_write_private_text,
    make_private_dir,
    read_small_text_no_follow,
)

from . import state

REPO = "Panniantong/Agent-Reach"
FETCH_TIMEOUT = 10.0
NOTES_MAX = 2000


def cache_path() -> Path:
    return state.root() / "update-check.json"


def version_tuple(v: str) -> tuple:
    try:
        return tuple(int(x) for x in str(v).strip().lstrip("v").split("."))
    except ValueError:
        return ()


def _stored_github_token() -> str:
    """The token saved for the GitHub channel, read the same way its REST fallback does."""
    try:
        from agent_reach.config import Config

        return Config(read_only=True).get("github_token") or ""
    except Exception:
        return ""


def _github_token() -> str:
    """GH_TOKEN/GITHUB_TOKEN when set, else the stored channel token. Never logged."""
    return os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or _stored_github_token()


def _release_info(rel: dict) -> dict:
    return {"latest": str(rel.get("tag_name", "")).lstrip("v"), "notes": (rel.get("body") or "")[:NOTES_MAX]}


#: Same read-only controls the GitHub channel runs gh with: no telemetry, no device-id state file.
_GH_READ_ONLY_ENV = {
    "GH_TELEMETRY": "false",
    "DO_NOT_TRACK": "true",
    "GH_NO_UPDATE_NOTIFIER": "1",
    "GH_NO_EXTENSION_UPDATE_NOTIFIER": "1",
}


def _fetch_latest_via_gh(timeout: float) -> dict:
    """Latest release through a logged-in gh CLI (authenticated quota instead of the anonymous 60/hour)."""
    gh = shutil.which("gh")
    if not gh:
        raise OSError("gh CLI not found")
    proc = subprocess.run([gh, "api", f"repos/{REPO}/releases/latest"], capture_output=True, text=True,
                          timeout=timeout, env={**os.environ, **_GH_READ_ONLY_ENV})
    if proc.returncode != 0:
        raise OSError(f"gh api failed: {proc.stderr.strip()}")
    return _release_info(json.loads(proc.stdout))


def fetch_latest(timeout: float = FETCH_TIMEOUT) -> dict:
    """{latest, notes} of the latest GitHub release. Raises on network errors.

    Sends a Bearer token when one is configured (GH_TOKEN/GITHUB_TOKEN or the saved
    GitHub channel token) so shared egress IPs do not burn the anonymous rate limit;
    when GitHub still refuses (401/403/429), falls back to a logged-in gh CLI.
    """
    headers = {"User-Agent": "agent-reach", "Accept": "application/vnd.github+json"}
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest", headers=headers)
    if token := _github_token():
        # Unredirected: never forward credentials if the release endpoint redirects elsewhere.
        req.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            rel = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        if exc.code not in (401, 403, 429):
            raise
        try:
            return _fetch_latest_via_gh(timeout)
        except Exception:
            raise exc from None
    return _release_info(rel)


def write_cache(info: dict) -> None:
    make_private_dir(state.root())
    state.remember_path(cache_path(), "explicit update check")
    atomic_write_private_text(cache_path(), json.dumps(
        {"checked_at": state.now(), "latest": info["latest"], "notes": info["notes"]}, ensure_ascii=False))


def read_cache() -> Optional[dict]:
    try:
        data = json.loads(read_small_text_no_follow(cache_path(), max_bytes=64 * 1024) or "null")
    except (OSError, ValueError, PrivatePathError):
        return None
    return data if isinstance(data, dict) else None


def notice() -> Optional[dict]:
    """{current, latest, notes} when the cached latest release is newer than this version."""
    data = read_cache()
    if not data:
        return None
    latest = str(data.get("latest") or "")
    current = version_tuple(__version__)
    if not current or version_tuple(latest) <= current:
        return None
    return {"current": __version__, "latest": latest, "notes": str(data.get("notes") or "")}
