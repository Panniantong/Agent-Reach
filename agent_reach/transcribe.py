# -*- coding: utf-8 -*-
"""Whisper audio transcription with explicit provider routing.

Downloads audio (yt-dlp), compresses + chunks (ffmpeg), and posts to a
Whisper-compatible API. Auto mode selects the first configured provider and
only sends audio to another provider when the caller explicitly opts in.

Public entry point:
    transcribe(
        source,
        *,
        provider="auto",
        out_dir=None,
        config=None,
        allow_provider_fallback=False,
    ) -> str

Designed to be importable from channels (e.g. YouTubeChannel.transcribe).
"""

from __future__ import annotations

import ipaddress
import json
import math
import os
import re
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlparse

import requests

from agent_reach.config import Config, valid_openrouter_key
from agent_reach.runtime.result import BAD_INPUT, NEED_SETUP, RATE_LIMITED, TIMEOUT, UPSTREAM_BROKEN
from agent_reach.runtime.run import _USER_AGENT
from agent_reach.utils.text import scrub_secrets

# Whisper API limit is 25MB; leave headroom for multipart overhead.
SIZE_LIMIT_BYTES = 24 * 1024 * 1024
# OpenRouter's multipart limit is 25 MB. Reserve 1 decimal MB for framing.
OPENROUTER_AUDIO_BYTES = 24_000_000
_MAX_RESPONSE_BYTES = 1024 * 1024
CHUNK_SECONDS = 600  # 10 min — small enough that boundary cuts rarely lose meaning
CHUNK_SPLIT_GRACE_SECONDS = 2
MAX_SOURCE_BYTES = 512 * 1024 * 1024
MAX_CHUNKS = 24  # 4 hours at the standard 10-minute segment size
MAX_TOTAL_CHUNK_BYTES = 96 * 1024 * 1024
MAX_AUDIO_SECONDS = MAX_CHUNKS * CHUNK_SECONDS
PROBE_TIMEOUT_SECONDS = 30

PROVIDERS = {
    "groq": {
        "endpoint": "https://api.groq.com/openai/v1/audio/transcriptions",
        "model": "whisper-large-v3",
        "key_field": "groq_api_key",
    },
    "openai": {
        "endpoint": "https://api.openai.com/v1/audio/transcriptions",
        "model": "whisper-1",
        "key_field": "openai_api_key",
    },
    "openrouter": {
        "endpoint": "https://openrouter.ai/api/v1/audio/transcriptions",
        "model": "openai/whisper-large-v3",
        "key_field": "openrouter_api_key",
    },
}


class TranscribeError(RuntimeError):
    """Raised when transcription cannot complete."""

    def __init__(
        self,
        message: str,
        *,
        code: str = UPSTREAM_BROKEN,
        hint: str | None = None,
        retry_after_seconds: int | None = None,
    ):
        super().__init__(scrub_secrets(message))
        self.code = code
        self.hint = scrub_secrets(hint) if hint else hint
        self.retry_after_seconds = retry_after_seconds


class MissingDependency(TranscribeError):
    """Raised when a required external binary is missing."""


class NoProviderConfigured(TranscribeError):
    """Raised when no provider has an API key configured."""


def _media_subprocess_env() -> dict[str, str]:
    """Keep provider credentials out of yt-dlp and ffmpeg child environments."""
    env = os.environ.copy()
    secret_names = {"GROQ_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY"}
    for name in list(env):
        if name.upper() in secret_names:
            env.pop(name, None)
    return env


_BLOCKED_HOSTS = {
    "localhost",
    "metadata.google.internal",
}


def _bin(binary: str) -> str:
    """Our private copy (e.g. the ffmpeg `agent-reach add` installs) first, then PATH."""
    from agent_reach.runtime.tools import resolve

    return resolve(binary) or binary


def _require(binary: str) -> None:
    from agent_reach.runtime.tools import resolve

    if not resolve(binary):
        raise MissingDependency(f"{binary} not found (run `agent-reach add youtube`)")


def _safe_detail(value: object, limit: int = 300) -> str:
    """Redact diagnostics before applying their display limit."""
    return scrub_secrets(str(value or "").strip())[:limit]


def _require_size_at_most(path: Path, limit: int, label: str) -> int:
    """Return file size or fail before expensive downstream processing."""
    size = path.stat().st_size
    if size > limit:
        if limit == OPENROUTER_AUDIO_BYTES:
            raise TranscribeError(
                f"{label} exceeds safety limit of 24,000,000 bytes / 24 MB",
                code=BAD_INPUT,
            )
        limit_mib = limit / (1024 * 1024)
        raise TranscribeError(f"{label} exceeds safety limit of {limit_mib:g} MiB", code=BAD_INPUT)
    return size


_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")
_OPENROUTER_DUPLICATE_HINT = (
    "Check connectivity and OpenRouter activity before resubmitting to avoid duplicate charges."
)


def _probe_audio_duration(path: Path) -> float:
    """Return duration in seconds or fail closed before media generation.

    Read from `ffmpeg -i` (no ffprobe: the private ffmpeg Agent Reach installs
    ships only ffmpeg). Without an output file ffmpeg exits 1 after printing
    the input's details, so the exit code is not checked.
    """
    _require("ffmpeg")
    cmd = [_bin("ffmpeg"), "-hide_banner", "-i", str(path)]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=PROBE_TIMEOUT_SECONDS,
            env=_media_subprocess_env(),
        )
    except subprocess.TimeoutExpired:
        raise TranscribeError(
            "ffmpeg timed out while reading audio duration "
            f"after {PROBE_TIMEOUT_SECONDS}s"
        ) from None
    except OSError as exc:
        raise TranscribeError(
            f"ffmpeg could not read audio duration: {_safe_detail(exc)}"
        ) from None

    m = _DURATION_RE.search(proc.stderr or "")
    if not m:
        raise TranscribeError("ffmpeg could not parse a valid audio duration")
    duration = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    if not math.isfinite(duration) or duration <= 0:
        raise TranscribeError(
            "ffmpeg could not parse a valid positive audio duration"
        )
    return duration


def _require_duration_within_budget(path: Path) -> float:
    """Reject audio that cannot fit within the bounded chunk budget."""
    duration = _probe_audio_duration(path)
    if duration > MAX_AUDIO_SECONDS:
        max_minutes = MAX_AUDIO_SECONDS // 60
        raise TranscribeError(
            f"audio duration exceeds safety limit of {max_minutes} minutes", code=BAD_INPUT
        )
    return duration


def _run(cmd: List[str], timeout: int = 600) -> None:
    """Run a subprocess, raising TranscribeError on nonzero exit or timeout.

    cmd carries user-supplied URLs/paths into yt-dlp/ffmpeg — a stalled
    network read or a hung probe must not block the CLI forever.
    """
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_media_subprocess_env(),
        )
    except subprocess.TimeoutExpired:
        raise TranscribeError(f"{cmd[0]} timed out after {timeout}s")
    if proc.returncode != 0:
        detail = _safe_detail(proc.stderr)
        raise TranscribeError(
            f"{cmd[0]} failed (exit {proc.returncode}): {detail}"
        )


def _literal_ip(host: str):
    """Return the address a literal host denotes, or None for a real hostname.

    ``ipaddress`` only accepts the canonical dotted-quad form, but the C
    resolver behind yt-dlp accepts the whole ``inet_aton`` grammar: ``127.1``,
    ``2130706433``, ``0x7f000001`` and ``0177.0.0.1`` all reach 127.0.0.1, and
    ``0xA9FEA9FE`` reaches the cloud metadata endpoint. Parsing with the same
    grammar keeps those shorthands from slipping past the private-address
    check. This is literal parsing only — no name is resolved here.
    """
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass
    try:
        packed = socket.inet_aton(host)
    except OSError:
        return None
    return ipaddress.IPv4Address(packed)


def _is_private_ip(value: str) -> bool:
    ip = _literal_ip(value)
    if ip is None:
        return False
    return any(
        (
            ip.is_private,
            ip.is_loopback,
            ip.is_link_local,
            ip.is_reserved,
            ip.is_multicast,
            ip.is_unspecified,
        )
    )


def _assert_safe_public_url(url: str) -> None:
    """Reject literal local/internal URLs without DNS-resolving public hosts."""
    if "://" not in url:
        before_slash = url.split("/", 1)[0]
        if ":" in before_slash:
            host_part, port_part = before_slash.rsplit(":", 1)
            if not host_part or not port_part.isdigit():
                raise TranscribeError("SSRF blocked: only public http(s) URLs are allowed")
        normalized_url = f"https://{url}"
        parsed = urlparse(normalized_url)
    else:
        normalized_url = url
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise TranscribeError("SSRF blocked: only public http(s) URLs are allowed")

    raw_authority = normalized_url.split("://", 1)[1]
    raw_authority = raw_authority.split("/", 1)[0]
    raw_authority = raw_authority.split("?", 1)[0]
    raw_authority = raw_authority.split("#", 1)[0]
    if "\\" in raw_authority or "%" in raw_authority:
        raise TranscribeError("SSRF blocked: encoded or ambiguous URL host")

    raw_host = (parsed.hostname or "").strip().rstrip(".")
    if not raw_host:
        raise TranscribeError("SSRF blocked: URL host is missing")
    try:
        host = raw_host.encode("idna").decode("ascii").lower().rstrip(".")
    except UnicodeError:
        raise TranscribeError("SSRF blocked: URL host is invalid") from None
    if host in _BLOCKED_HOSTS or host.endswith(".localhost"):
        raise TranscribeError("SSRF blocked: internal host is not allowed")
    if _is_private_ip(host):
        raise TranscribeError("SSRF blocked: private/internal IP is not allowed")


def download_audio(url: str, out_dir: Path) -> Path:
    """Download audio with yt-dlp into out_dir; return the resulting file path."""
    _assert_safe_public_url(url)
    import sys

    from agent_reach.channels.youtube import ytdlp_tls_args

    template = out_dir / "source.%(ext)s"
    _run(
        [
            sys.executable, "-m", "yt_dlp",
            *ytdlp_tls_args(),
            "-x",
            "--audio-format",
            "m4a",
            "--audio-quality",
            "0",
            "--no-playlist",
            "--ffmpeg-location",
            _bin("ffmpeg"),
            "--max-filesize",
            str(MAX_SOURCE_BYTES),
            "-o",
            str(template),
            "--",
            url,
        ],
        timeout=1800,  # long podcasts over slow networks — generous but bounded
    )
    files = sorted(out_dir.glob("source.*"))
    if not files:
        limit_mib = MAX_SOURCE_BYTES // (1024 * 1024)
        raise TranscribeError(
            f"yt-dlp produced no output file (source may exceed {limit_mib} MiB limit)"
        )
    audio = files[0]
    _require_size_at_most(audio, MAX_SOURCE_BYTES, "downloaded source")
    return audio


def compress_audio(src: Path, out_dir: Path) -> Path:
    """Re-encode to mono / 16kHz / 32kbps m4a — keeps most content under 25MB."""
    _require("ffmpeg")
    dst = out_dir / "compressed.m4a"
    _run(
        [
            _bin("ffmpeg"),
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(src),
            "-t",
            str(MAX_AUDIO_SECONDS),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-b:a",
            "32k",
            str(dst),
        ]
    )
    return dst


def chunk_audio(src: Path, out_dir: Path, segment_seconds: int = CHUNK_SECONDS) -> List[Path]:
    """Split src into segments. Re-encodes each segment so cuts align to keyframes."""
    if segment_seconds <= 0:
        raise TranscribeError("chunk segment duration must be positive")
    possible_chunks = (
        MAX_AUDIO_SECONDS + segment_seconds - 1
    ) // segment_seconds
    if possible_chunks > MAX_CHUNKS:
        raise TranscribeError(
            f"chunk generation safety limit is {MAX_CHUNKS}; "
            f"segment duration {segment_seconds}s could create "
            f"{possible_chunks} chunks"
        )
    _require("ffmpeg")
    pattern = out_dir / "chunk_%03d.m4a"
    _run(
        [
            _bin("ffmpeg"),
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(src),
            "-t",
            str(MAX_AUDIO_SECONDS),
            "-f",
            "segment",
            "-segment_time",
            str(segment_seconds),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-b:a",
            "32k",
            str(pattern),
        ]
    )
    chunks = sorted(out_dir.glob("chunk_*.m4a"))
    if not chunks:
        raise TranscribeError("ffmpeg produced no chunks")
    return chunks


def _provider_key(provider: str, config: Config) -> Optional[str]:
    field = PROVIDERS[provider]["key_field"]
    val = config.get(field)
    if provider == "openrouter":
        if val in (None, ""):
            return None
        if not valid_openrouter_key(val):
            raise NoProviderConfigured(
                "openrouter API key is malformed",
                code=NEED_SETUP,
                hint="Enter one OpenRouter key in your own terminal, without quotes or a Bearer prefix.",
            )
    return val or None


def _openrouter_error(status: int, retry_after: str | None = None) -> TranscribeError:
    # Never include the response body, reason phrase or headers in diagnostics.
    code = UPSTREAM_BROKEN
    hint = "Check OpenRouter status and account activity before trying again."
    retry_after_seconds: int | None = None
    if status in (400, 415, 422):
        code, hint = BAD_INPUT, "Check that the input contains valid audio convertible to M4A."
    elif status == 401:
        code, hint = NEED_SETUP, "Check OPENROUTER_API_KEY or run `agent-reach configure openrouter-key` in your terminal."
    elif status == 402:
        code, hint = NEED_SETUP, "Check your OpenRouter credits and key spending limit."
    elif status == 403:
        code, hint = NEED_SETUP, "Check OpenRouter key permissions, model access and account policies."
    elif status == 413:
        code, hint = BAD_INPUT, "OpenRouter rejected the upload size. The limit is 24,000,000 bytes / 24 MB."
    elif status == 429:
        code, hint = RATE_LIMITED, f"Wait for the OpenRouter rate limit to reset. {_OPENROUTER_DUPLICATE_HINT}"
        if retry_after and retry_after.strip().isdecimal():
            try:
                retry_after_seconds = int(retry_after) or None
            except ValueError:  # Too many digits for int().
                pass
    elif status in (408, 504):
        code = TIMEOUT
    return TranscribeError(
        f"OpenRouter returned HTTP {status}",
        code=code,
        hint=hint,
        retry_after_seconds=retry_after_seconds,
    )


class _MultipartBody:
    """A bounded-read multipart stream with a fixed length."""

    _BLOCK_SIZE = 64 * 1024

    def __init__(self, audio, size: int, prefix: bytes, suffix: bytes):
        self._audio = audio
        self._remaining = size
        self._prefix = prefix
        self._suffix = suffix
        self._length = len(prefix) + size + len(suffix)

    def __len__(self) -> int:
        return self._length

    def read(self, amount: int = -1) -> bytes:
        if self._audio.closed:  # Don't finish the multipart boundary after cancellation.
            raise TimeoutError
        if amount is None or amount < 0:
            amount = self._BLOCK_SIZE
        amount = min(amount, self._BLOCK_SIZE)
        if self._prefix:
            block, self._prefix = self._prefix[:amount], self._prefix[amount:]
        elif self._remaining:
            block = self._audio.read(min(amount, self._remaining))
            if amount and not block:
                raise TranscribeError("Incomplete OpenRouter audio chunk", code=BAD_INPUT)
            self._remaining -= len(block)
        else:
            block, self._suffix = self._suffix[:amount], self._suffix[amount:]
        return block


def _read_openrouter_response(response: requests.Response) -> bytearray:
    """Read a bounded, decoded response and verify its wire length."""
    length = response.headers.get("Content-Length")
    if length is not None:
        if not length.strip().isdecimal():
            raise TranscribeError("OpenRouter response length is invalid", hint=_OPENROUTER_DUPLICATE_HINT)
        if int(length) > _MAX_RESPONSE_BYTES and not response.headers.get("Content-Encoding"):
            raise TranscribeError(
                "OpenRouter response exceeds the size limit", hint=_OPENROUTER_DUPLICATE_HINT
            )

    body = bytearray()
    for block in response.iter_content(chunk_size=64 * 1024):
        if len(body) + len(block) > _MAX_RESPONSE_BYTES:
            raise TranscribeError(
                "OpenRouter response exceeds the size limit", hint=_OPENROUTER_DUPLICATE_HINT
            )
        body.extend(block)
    if length is not None and response.raw.tell() != int(length):
        raise TranscribeError("OpenRouter response length is invalid", hint=_OPENROUTER_DUPLICATE_HINT)
    return body


def _is_timeout_error(error: BaseException) -> bool:
    seen: set[int] = set()
    pending: list[object] = [error]
    while pending:
        current = pending.pop()
        if not isinstance(current, BaseException) or id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, (requests.Timeout, socket.timeout, TimeoutError)):
            return True
        pending.extend((current.__cause__, current.__context__, getattr(current, "reason", None)))
    return False


def _openrouter_transcribe(chunk: Path, key: str, timeout: float) -> str:
    """Stream a single fixed-length multipart body without buffering the audio."""
    info = PROVIDERS["openrouter"]
    size = _require_size_at_most(chunk, OPENROUTER_AUDIO_BYTES, "OpenRouter audio")
    boundary = secrets.token_hex(16)
    prefix = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="model"\r\n\r\n{info["model"]}\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="response_format"\r\n\r\njson\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="audio.m4a"\r\n'
        'Content-Type: audio/mp4\r\n\r\n'
    ).encode("ascii")
    suffix = f"\r\n--{boundary}--\r\n".encode("ascii")

    timeout = max(timeout, 0.001)
    outcome: bytearray | BaseException = bytearray()

    def authorize(request):
        # An explicit auth hook keeps requests from consulting netrc.
        request.headers["Authorization"] = f"Bearer {key}"
        return request

    def request() -> None:
        nonlocal outcome
        try:
            with requests.Session() as session, session.post(
                info["endpoint"],
                auth=authorize,
                headers={
                    "User-Agent": _USER_AGENT,
                    "Content-Type": f"multipart/form-data; boundary={boundary}",
                    "Content-Length": str(len(body)),
                },
                data=body, timeout=timeout, stream=True, allow_redirects=False,
            ) as response:
                if not 200 <= response.status_code < 300:
                    raise _openrouter_error(response.status_code, response.headers.get("Retry-After"))
                outcome = _read_openrouter_response(response)
        except BaseException as exc:  # noqa: BLE001 - forwarded without upstream text
            outcome = exc

    # Closing the file stops new upload reads without waiting on the response reader's lock.
    with chunk.open("rb") as audio:
        body = _MultipartBody(audio, size, prefix, suffix)
        worker = threading.Thread(target=request, daemon=True)
        worker.start()
        worker.join(timeout)
        result = TimeoutError() if worker.is_alive() else outcome
    if isinstance(result, TranscribeError):
        raise result
    if isinstance(result, BaseException):
        timed_out = _is_timeout_error(result)
        raise TranscribeError(
            "OpenRouter request timed out" if timed_out else "OpenRouter network error",
            code=TIMEOUT if timed_out else UPSTREAM_BROKEN,
            hint=_OPENROUTER_DUPLICATE_HINT,
        ) from None
    try:
        data = json.loads(result)
    except (ValueError, RecursionError):
        raise TranscribeError("OpenRouter returned invalid JSON", hint=_OPENROUTER_DUPLICATE_HINT) from None
    if not isinstance(data, dict) or data.get("error"):
        raise TranscribeError(
            "OpenRouter returned an invalid transcript", hint=_OPENROUTER_DUPLICATE_HINT
        )
    text = data.get("text")
    if not isinstance(text, str) or key in text:
        raise TranscribeError(
            "OpenRouter returned an invalid transcript", hint=_OPENROUTER_DUPLICATE_HINT
        )
    return text


def transcribe_chunk(
    chunk: Path,
    provider: str,
    *,
    config: Optional[Config] = None,
    timeout: float = 120,
) -> str:
    """Transcribe one chunk via the named provider. Raises TranscribeError on failure."""
    if provider not in PROVIDERS:
        raise TranscribeError("unknown provider", code=BAD_INPUT)
    cfg = config or Config()
    key = _provider_key(provider, cfg)
    if not key:
        hint = None
        if provider == "groq":
            hint = "Ask the user for a free key from https://console.groq.com, then run `agent-reach configure groq-key`."
        raise NoProviderConfigured(
            f"{provider}: missing {PROVIDERS[provider]['key_field']} "
            f"(configure with `agent-reach configure {provider}-key`)",
            code=NEED_SETUP,
            hint=hint,
        )

    if provider == "openrouter":
        return _openrouter_transcribe(chunk, key, timeout)

    info = PROVIDERS[provider]
    with chunk.open("rb") as fh:
        try:
            resp = requests.post(
                info["endpoint"],
                headers={"Authorization": f"Bearer {key}"},
                files={"file": (chunk.name, fh, "audio/m4a")},
                data={"model": info["model"], "response_format": "text"},
                timeout=timeout,
            )
        except requests.RequestException as e:
            raise TranscribeError(f"{provider}: network error: {_safe_detail(e)}") from None

    if not resp.ok:
        raise TranscribeError(f"{provider}: HTTP {resp.status_code}: {_safe_detail(resp.text)}")
    return resp.text


def _provider_order(provider: str) -> List[str]:
    if provider == "auto":
        return ["groq", "openai"]
    if provider in PROVIDERS:
        return [provider]
    raise TranscribeError("unknown provider (use auto, groq, openai or openrouter)", code=BAD_INPUT)


def configured_providers(provider: str, config: Config) -> List[str]:
    """Select only consented providers and check credentials before any media work."""
    candidates = _provider_order(provider)
    configured = [p for p in candidates if _provider_key(p, config)]
    if not configured:
        names = ", ".join(PROVIDERS[p]["key_field"] for p in candidates)
        commands = " or ".join(f"`agent-reach configure {p}-key`" for p in candidates)
        if provider in {"auto", "groq"}:
            hint = "Ask the user for a free key from https://console.groq.com, then run `agent-reach configure groq-key`."
        else:
            hint = f"Have the user run {commands} in their own terminal."
        raise NoProviderConfigured(
            f"No valid provider key configured (need one of: {names})", code=NEED_SETUP,
            hint=hint,
        )
    return configured


def transcribe(
    source: str,
    *,
    provider: str = "auto",
    out_dir: Optional[Path] = None,
    config: Optional[Config] = None,
    allow_provider_fallback: bool = False,
    timeout: float | None = None,
) -> str:
    """Transcribe a URL or local file path. Returns the joined transcript text.

    `provider` is one of `auto`, `groq`, `openai`, or `openrouter`. Auto mode selects the
    first configured provider (Groq, then OpenAI). In auto mode only, set
    `allow_provider_fallback=True` to permit sending failed chunks to the next
    configured provider; using the flag with an explicit provider is rejected.
    `out_dir` defaults to a fresh temp directory; intermediate files stay there.
    """
    if allow_provider_fallback and provider != "auto":
        raise TranscribeError(
            "allow_provider_fallback requires provider='auto'"
        )
    cfg = config or Config()
    order = configured_providers(provider, cfg)
    if not allow_provider_fallback:
        order = order[:1]

    deadline = None if timeout is None else time.monotonic() + timeout
    if out_dir:
        return _transcribe_in_dir(source, order, cfg, Path(out_dir), deadline)

    from agent_reach.utils.paths import private_temporary_directory

    with private_temporary_directory(prefix="transcribe-") as tmp:
        return _transcribe_in_dir(source, order, cfg, Path(tmp), deadline)


def _transcribe_in_dir(
    source: str, order: List[str], cfg: Config, work_dir: Path, deadline: float | None,
) -> str:
    work_dir.mkdir(parents=True, exist_ok=True)

    src_path = Path(source)
    if src_path.is_file():
        audio = src_path
    else:
        audio = download_audio(source, work_dir)

    _require_size_at_most(audio, MAX_SOURCE_BYTES, "source")
    duration = _require_duration_within_budget(audio)
    compressed = compress_audio(audio, work_dir)
    limit = OPENROUTER_AUDIO_BYTES if order[0] == "openrouter" else SIZE_LIMIT_BYTES
    split_for_duration = (
        order[0] == "openrouter" and duration > CHUNK_SECONDS + CHUNK_SPLIT_GRACE_SECONDS
    )
    if compressed.stat().st_size <= limit and not split_for_duration:
        chunks = [compressed]
    else:
        chunks = chunk_audio(compressed, work_dir)

    if len(chunks) > MAX_CHUNKS:
        max_minutes = MAX_CHUNKS * CHUNK_SECONDS // 60
        raise TranscribeError(
            f"audio produced {len(chunks)} chunks; safety limit is "
            f"{MAX_CHUNKS} (~{max_minutes} minutes)", code=BAD_INPUT
        )
    chunk_sizes = [
        _require_size_at_most(chunk, limit, f"chunk {chunk.name}")
        for chunk in chunks
    ]
    total_chunk_bytes = sum(chunk_sizes)
    if total_chunk_bytes > MAX_TOTAL_CHUNK_BYTES:
        limit_mib = MAX_TOTAL_CHUNK_BYTES / (1024 * 1024)
        raise TranscribeError(
            f"audio chunks total {total_chunk_bytes} bytes; "
            f"safety limit is {limit_mib:g} MiB", code=BAD_INPUT
        )

    pieces: List[str] = []
    for number, chunk in enumerate(chunks, 1):
        try:
            text = _transcribe_with_fallback(chunk, order, cfg, deadline)
        except TranscribeError as exc:
            if (
                order[0] == "openrouter"
                and len(chunks) > 1
                and _OPENROUTER_DUPLICATE_HINT in (exc.hint or "")
            ):
                raise TranscribeError(
                    str(exc),
                    code=exc.code,
                    hint=(
                        f"OpenRouter part {number} of {len(chunks)} failed. "
                        f"Earlier parts may have been charged. {exc.hint}"
                    ),
                    retry_after_seconds=exc.retry_after_seconds,
                ) from None
            raise
        pieces.append(text.strip())
    if order[0] == "openrouter" and not any(pieces):
        hint = _OPENROUTER_DUPLICATE_HINT
        if len(chunks) > 1:
            hint = f"All {len(chunks)} OpenRouter parts were uploaded. Earlier parts may have been charged. {hint}"
        raise TranscribeError("OpenRouter returned only blank transcripts", code=UPSTREAM_BROKEN, hint=hint)
    return "\n".join(p for p in pieces if p)


def _transcribe_with_fallback(
    chunk: Path, order: List[str], config: Config, deadline: float | None = None,
) -> str:
    """Try each provider in order; return first success or raise the last error."""
    last_err: Optional[Exception] = None
    for p in order:
        if not _provider_key(p, config):
            # Skip silently — caller already validated at least one is configured.
            continue
        # A dispatcher timeout must not leave the worker starting new paid requests.
        timeout = 120.0 if deadline is None else min(120.0, deadline - time.monotonic())
        if timeout <= 0:
            raise TranscribeError("Transcription timed out before upload", code=TIMEOUT)
        try:
            return transcribe_chunk(chunk, p, config=config, timeout=timeout)
        except TranscribeError as e:
            if len(order) == 1:
                raise
            last_err = e
            continue
    raise TranscribeError(f"all providers failed for {chunk.name}: {last_err}")
