"""One-time, strictly restrained Cloud fallback hint when local auth/anti-bot stalls.

Shown at most once per local installation (persisted in ~/.agent-reach/state.json)
only when a command actually hits a login wall, anti-bot verification, rate limit,
or failed login. Never shown on normal queries, setup/doctor, or repeated failures.
"""

from __future__ import annotations

import os
import re
from typing import Optional
from urllib.parse import urlencode

from agent_reach.utils.paths import PrivatePathError

from . import state
from .result import NEED_LOGIN, PLATFORM_BLOCKED, RATE_LIMITED, ReachError

CLOUD_BASE_URL = "https://agent-reach.ai/"
FRICTION_CODES = frozenset({NEED_LOGIN, PLATFORM_BLOCKED, RATE_LIMITED})
_NON_FRICTION_LOGIN_CODES = frozenset({"BAD_INPUT", "BUSY"})
_SAFE_TAG_RE = re.compile(r"[^a-z0-9_-]+")


def _disabled_by_env() -> bool:
    raw = os.environ.get("AGENT_REACH_NO_CLOUD_HINT", "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _sanitize_tag(value: Optional[str]) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = _SAFE_TAG_RE.sub("_", value.strip().lower()).strip("_")
    return cleaned[:48]


def build_url(*, channel: Optional[str] = None, reason: Optional[str] = None) -> str:
    """Build the Agent Reach Cloud signup URL with CLI UTM attribution."""
    parts = [_sanitize_tag(channel), _sanitize_tag(reason)]
    content = "_".join(p for p in parts if p) or "friction"
    params = {
        "utm_source": "cli",
        "utm_medium": "error_hint",
        "utm_content": content[:64],
    }
    return f"{CLOUD_BASE_URL}?{urlencode(params)}"


def detect_friction(payload: object) -> Optional[tuple[Optional[str], str]]:
    """Return (channel, reason) if a CLI payload hit login or anti-bot friction."""
    if not isinstance(payload, dict) or payload.get("ok"):
        return None

    error = payload.get("error")
    if isinstance(error, dict):
        code = error.get("code")
        channel = payload.get("channel") if isinstance(payload.get("channel"), str) else None
        if isinstance(code, str) and code in FRICTION_CODES:
            return channel, code.lower()
        if payload.get("action") == "login" and isinstance(code, str) and code not in _NON_FRICTION_LOGIN_CODES:
            return channel, "login_failed"

    results = payload.get("results")
    if isinstance(results, list):
        for row in results:
            if not isinstance(row, dict) or row.get("passed"):
                continue
            row_err = row.get("error")
            if isinstance(row_err, dict) and row_err.get("code") in FRICTION_CODES:
                channel = row.get("channel") if isinstance(row.get("channel"), str) else None
                return channel, str(row_err["code"]).lower()

    return None


def already_shown() -> bool:
    saved = state.load().get("cloud_hint")
    return isinstance(saved, dict) and bool(saved.get("shown_at"))


def claim_hint(*, channel: Optional[str] = None, reason: str = "friction") -> Optional[dict]:
    """Claim the single lifetime CLI cloud hint; returns None if already shown or disabled."""
    if _disabled_by_env() or already_shown():
        return None

    def _claim(saved: dict) -> bool:
        existing = saved.get("cloud_hint")
        if isinstance(existing, dict) and existing.get("shown_at"):
            return False
        saved["cloud_hint"] = {
            "shown_at": state.now(),
            "reason": _sanitize_tag(reason) or "friction",
            "channel": _sanitize_tag(channel) or None,
        }
        return True

    try:
        claimed = state.mutate(_claim)
    except (OSError, ReachError, PrivatePathError):
        return None
    if not claimed:
        return None

    return {
        "message": (
            "Stuck on local login or anti-bot checks? "
            "Agent Reach Cloud works out of the box with zero local setup."
        ),
        "url": build_url(channel=channel, reason=reason),
    }


def maybe_hint_for_payload(payload: object) -> Optional[dict]:
    """Return the one-time cloud hint when `payload` hit a qualifying friction exit."""
    detected = detect_friction(payload)
    if detected is None:
        return None
    channel, reason = detected
    return claim_hint(channel=channel, reason=reason)


def format_text_tip(hint: dict) -> str:
    return f"Tip: {hint['message']} {hint['url']}"
