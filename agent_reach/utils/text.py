"""Text helpers."""

from __future__ import annotations

import re

_URL_CREDENTIALS_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9+.\-]{0,19}://)[^/\s@]+@"
)
_BARE_USERINFO_RE = re.compile(
    r"(?<![A-Za-z0-9._%+\-])[^:/\s@]+:[^/\s@]+@(?=[A-Za-z0-9.\-\[])"
)
_URL_QUERY_SECRET_RE = re.compile(
    r"([?&#](?:"
    r"access[_-]?token|auth[_-]?token|token|bearer|"
    r"api[_-]?key|key|password|passwd|secret|"
    r"signature|sig|session(?:id)?|cookie|credential"
    r")=)[^&#\s]*",
    re.IGNORECASE,
)
_API_SECRET_RE = re.compile(
    r"\b(?:"
    r"sk-or-v1-[A-Za-z0-9_-]{8,}|"
    r"sk-(?:proj|svcacct|admin|ant)-[A-Za-z0-9_-]{8,}|"
    r"sk-[A-Za-z0-9]{16,}|"
    r"gsk_[A-Za-z0-9_-]{8,}|"
    r"ghp_[A-Za-z0-9_-]{8,}|"
    r"github_pat_[A-Za-z0-9_-]{8,}|"
    r"xox[baprs]-[A-Za-z0-9_-]{8,}"
    r")\b",
    re.IGNORECASE,
)


def scrub_url_credentials(text: object) -> str:
    """Redact URL userinfo and sensitive query/fragment values from text."""
    scrubbed = _URL_CREDENTIALS_RE.sub(r"\1***@", str(text))
    scrubbed = _BARE_USERINFO_RE.sub("***@", scrubbed)
    return _URL_QUERY_SECRET_RE.sub(r"\1***", scrubbed)


def scrub_secrets(text: object) -> str:
    """Redact common provider credentials from diagnostics and error envelopes."""
    return _API_SECRET_RE.sub("<redacted>", scrub_url_credentials(text))
