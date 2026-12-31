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


def scrub_url_credentials(text: object) -> str:
    """Redact URL userinfo and sensitive query/fragment values from text."""
    scrubbed = _URL_CREDENTIALS_RE.sub(r"\1***@", str(text))
    scrubbed = _BARE_USERINFO_RE.sub("***@", scrubbed)
    return _URL_QUERY_SECRET_RE.sub(r"\1***", scrubbed)


# Invisible characters that can spell out text only a model reads:
# arXiv:2603.00164 (tag characters, zero-width bits), arXiv:2510.05025 (variation selectors).
# Flags such as England's are built from tags, so a black flag may keep its region code.
# A lone \udb40 is half of a tag character and could pair up again once its neighbours go.
_TAGS_RE = re.compile(
    "(\U0001f3f4[\U000e0030-\U000e0039\U000e0061-\U000e007a]{3,6}\U000e007f)"
    "|[\U000e0000-\U000e007f\udb40]+"
)
# One selector picks a glyph for the character before it; a run of them only carries data.
# Emoji, Persian and Thai need single zero-width characters; eight in a row can encode a byte.
_RUN_RE = re.compile("[\ufe00-\ufe0f\U000e0100-\U000e01ef]{2,}|[\u200b-\u200d\u2060\ufeff]{8,}")


def strip_hidden_text(text: str) -> str:
    """Remove invisible characters that carry a message people cannot see."""
    return _RUN_RE.sub("", _TAGS_RE.sub(lambda m: m[1] or "", text))
