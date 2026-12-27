# -*- coding: utf-8 -*-
"""YouTube — video info, search, subtitles (yt-dlp) and Whisper transcription."""

import html
import json
import os
import re
import shutil
import sys
import time

from agent_reach.runtime.result import (
    BAD_INPUT,
    NOT_FOUND,
    PLATFORM_BLOCKED,
    RATE_LIMITED,
    TIMEOUT,
    ReachError,
    make_item,
)
from agent_reach.runtime.run import CommandFailed, run_cmd
from agent_reach.utils.paths import private_temporary_directory

from .base import Action, Channel, Param

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_VTT_TIME_RE = re.compile(
    r"^((?:\d{2,}:)?\d{2}:\d{2}\.\d{3})[ \t]+-->[ \t]+"
    r"(?:\d{2,}:)?\d{2}:\d{2}\.\d{3}(?:[ \t]|$)"
)
_TAG_RE = re.compile(r"<[^>]+>")
_CLOCK_RE = re.compile(r"(?<![\d:])(?:\d{1,2}:)?\d{1,2}:\d{2}(?![\d:])")
_DEFAULT_LANGS = "zh-Hans,zh,en,en-orig"
_RAW_KEYS = ("id", "duration", "view_count", "like_count", "channel_id", "tags", "categories")


def ytdlp_tls_args() -> list:
    """yt-dlp trusts its bundled certifi and ignores SSL_CERT_FILE; behind a TLS-inspecting
    proxy (corporate, school) every request then fails CERTIFICATE_VERIFY_FAILED."""
    if os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR"):
        return ["--compat-options", "no-certifi"]
    return []


def _ytdlp_argv(*args: str) -> list:
    """Run the yt-dlp installed with Agent Reach (one of its dependencies)."""
    runtime = []
    if shutil.which("deno") is None and shutil.which("node"):
        runtime = ["--js-runtimes", "node"]
    return [sys.executable, "-m", "yt_dlp", "--no-warnings", *ytdlp_tls_args(), *runtime, *args]


def _video_url(target: str) -> str:
    from agent_reach.utils.url import host_matches

    t = str(target).strip()
    if _VIDEO_ID_RE.match(t):
        return f"https://www.youtube.com/watch?v={t}"
    candidate = t if "://" in t else f"https://{t}"
    if host_matches(candidate, "youtube.com", "youtu.be"):
        return candidate
    raise ReachError(BAD_INPUT, "target must be a YouTube link or 11-character video id")


def _run_ytdlp(args: list, timeout: float, cwd=None) -> str:
    try:
        return run_cmd(_ytdlp_argv(*args), timeout=timeout, cwd=cwd, label="yt-dlp")
    except CommandFailed as exc:
        err = exc.stderr.lower()
        if any(s in err for s in ("video unavailable", "private video", "has been removed", "does not exist")):
            raise ReachError(NOT_FOUND, exc.message) from None
        if "sign in to confirm" in err or "not a bot" in err:
            raise ReachError(
                PLATFORM_BLOCKED,
                exc.message,
                hint="YouTube returned a verification challenge. Stop this request; this does not establish that the public video requires login.",
            ) from None
        if "429" in err or "too many requests" in err:
            raise ReachError(RATE_LIMITED, exc.message) from None
        raise


def _is_machine_translated(formats: list) -> bool:
    return any("tlang=" in str(f.get("url", "")) for f in formats or [])


def _compile_lang_patterns(wanted: list[str]) -> list[tuple[bool, re.Pattern[str] | None]]:
    """Validate and compile yt-dlp `--sub-langs` entries into (exclude, regex | None for `all`)."""
    compiled: list[tuple[bool, re.Pattern[str] | None]] = []
    for entry in wanted:
        exclude = entry.startswith("-")
        pattern = entry.removeprefix("-")
        if pattern == "all":
            compiled.append((exclude, None))
            continue
        try:
            compiled.append((exclude, re.compile(pattern, re.I)))
        except re.error:
            raise ReachError(BAD_INPUT, f"lang is not a valid pattern: {entry}") from None
    return compiled


def _match_langs(
    patterns: list[tuple[bool, re.Pattern[str] | None]],
    available: list[str],
    *,
    match_orig: bool = False,
) -> list[str]:
    """Codes in `available` chosen by compiled `patterns`, in order, like yt-dlp `--sub-langs`.
    When `match_orig` is true, each pattern matches both `code` and `code` without a trailing `-orig`."""
    picked: list[str] = []
    for exclude, regex in patterns:
        if regex is None:
            codes = list(available)
        elif match_orig:
            exact = [c for c in available if regex.fullmatch(c)]
            orig = [
                c for c in available
                if c not in exact and c.lower().endswith("-orig") and regex.fullmatch(c[:-5])
            ]
            codes = exact + orig
        else:
            codes = [c for c in available if regex.fullmatch(c)]
        if exclude:
            picked = [c for c in picked if c not in codes]
        else:
            picked += [c for c in codes if c not in picked]
    return picked


def _pick_subtitle_track(
    info: dict,
    wanted: list[str],
    *,
    compiled: list[tuple[bool, re.Pattern[str] | None]] | None = None,
):
    """Return (code, automatic) for the one track to download, or None.

    1. subtitles written by a person, in the wanted order;
    2. YouTube's captions of the spoken language, in the wanted order (`en` also finds `en-orig`);
    3. with the default languages only: whatever language the video is spoken in;
    4. machine translations, which YouTube answers with HTTP 429 much sooner.
    """
    patterns = _compile_lang_patterns(wanted) if compiled is None else compiled
    manual = {k: v for k, v in (info.get("subtitles") or {}).items() if k != "live_chat" and v}
    auto = {k: v for k, v in (info.get("automatic_captions") or {}).items() if v}
    spoken = [c for c in auto if not _is_machine_translated(auto[c])]

    for code in _match_langs(patterns, list(manual)):
        return code, False
    for code in _match_langs(patterns, spoken, match_orig=True):
        return code, True
    if ",".join(wanted) == _DEFAULT_LANGS:
        for code in sorted(spoken, key=lambda c: not c.endswith("-orig")):
            human = code.removesuffix("-orig")
            return (human, False) if human in manual else (code, True)
    for code in _match_langs(patterns, list(auto)):
        return code, True
    return None


def _iso_date(yyyymmdd) -> str:
    s = str(yyyymmdd or "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 and s.isdigit() else ""


def _vtt_ms(stamp: str) -> int:
    """Milliseconds from a WebVTT timestamp ([hh:]mm:ss.ttt); integers keep paragraph edges exact."""
    *hm, sec = stamp.split(":")
    whole, _, frac = sec.partition(".")
    total = 0
    for part in hm:
        total = total * 60 + int(part)
    return (total * 60 + int(whole)) * 1000 + int(frac or 0)


def _clock(seconds: float) -> str:
    """m:ss, or h:mm:ss from one hour on."""
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _vtt_cues(vtt: str) -> list:
    """(start ms, text line) per caption line; collapses auto-caption repeats."""
    out: list[tuple[int, str]] = []
    start = 0
    in_cue = False
    block_start = True
    metadata = False
    for line in vtt.splitlines():
        s = line.strip()
        if not s:
            in_cue, block_start, metadata = False, True, False
            continue
        if block_start:
            block_start = False
            metadata = s in {"NOTE", "STYLE", "REGION"} or s.startswith(("NOTE ", "NOTE\t"))
        if metadata:
            continue
        timing = _VTT_TIME_RE.match(s)
        if timing:
            in_cue = True
            start = _vtt_ms(timing.group(1))
            continue
        if not in_cue:
            # Headers and optional cue identifiers precede the timing line.
            continue
        s = html.unescape(_TAG_RE.sub("", s)).strip()
        if s and (not out or out[-1][1] != s):
            out.append((start, s))
    return out


def vtt_to_text(vtt: str) -> str:
    """Plain text from WebVTT: drop headers, timings, tags; collapse auto-caption repeats."""
    return "\n".join(line for _, line in _vtt_cues(vtt))


def vtt_to_timestamped_text(vtt: str, interval: int = 30) -> str:
    """Like vtt_to_text, but grouped into paragraphs of about `interval` seconds, each led by `[m:ss]`."""
    paragraphs: list[str] = []
    began = 0
    words: list[str] = []
    for start, line in _vtt_cues(vtt):
        if words and start - began >= interval * 1000:
            paragraphs.append(" ".join(words))
            words = []
        if not words:
            began = start
            words.append(f"[{_clock(start // 1000)}]")
        words.append(line)
    if words:
        paragraphs.append(" ".join(words))
    return "\n".join(paragraphs)


def _chapters(info: dict) -> list:
    """Compact [{title, start_time}] from yt-dlp's `chapters` (None when the video has none)."""
    out = []
    for ch in info.get("chapters") or []:
        title = str(ch.get("title") or "").strip()
        start = ch.get("start_time")
        if title and isinstance(start, (int, float)) and not isinstance(start, bool):
            out.append({"title": title, "start_time": int(start)})
    return out


def _lists_chapters(description, chapters: list) -> bool:
    """Whether every chapter has a description line with its time and title.

    YouTube builds chapters from such lines; don't repeat them.
    """
    lines = [
        ({_seconds(t) for t in _CLOCK_RE.findall(line)}, line.casefold())
        for line in str(description or "").splitlines()
    ]
    return all(
        any(c["start_time"] in times and c["title"].casefold() in line for times, line in lines)
        for c in chapters
    )


def _seconds(clock: str) -> int:
    total = 0
    for part in clock.split(":"):
        total = total * 60 + int(part)
    return total


class YouTubeChannel(Channel):
    name = "youtube"
    description = "YouTube 视频和字幕"

    level = "default"
    #: transcribe re-encodes and chunks audio
    prereqs = ("ffmpeg",)
    actions = (
        Action(
            "read",
            "Video title, channel, date and description",
            (Param("target", "video link or id"),),
            (("yt-dlp", "_ytdlp_read"),),
            live_test={"target": "https://www.youtube.com/watch?v=jNQXAC9IVRw"},
        ),
        Action(
            "search",
            "Search videos",
            (
                Param("query", "what to search for"),
                Param("limit", "max results", required=False, type=int, default=5),
            ),
            (("yt-dlp", "_ytdlp_search"),),
            live_test={"query": "python tutorial", "limit": 2},
        ),
        Action(
            "subtitle",
            "Full subtitle text of a video (manual or auto captions)",
            (
                Param("target", "video link or id"),
                Param("lang", "preferred languages, comma separated; by default falls back to the spoken language", required=False, default=_DEFAULT_LANGS),
                Param(
                    "timestamps", "1 = paragraphs of about 30 s, each led by [m:ss]",
                    required=False, type=int, default=0,
                ),
            ),
            (("yt-dlp", "_ytdlp_subtitle"),),
            live_test={"target": "https://www.youtube.com/watch?v=jNQXAC9IVRw"},
        ),
        Action(
            "transcribe",
            "Speech-to-text of a video's audio (uses Groq/OpenAI Whisper quota)",
            (Param("target", "video link or id"),),
            (("whisper", "_whisper_transcribe"),),
            timeout=1800,
        ),
    )

    def validate_params(self, action, params):
        if action == "subtitle" and params.get("timestamps", 0) not in (0, 1):
            raise ReachError(BAD_INPUT, "timestamps must be 0 or 1")

    def can_handle(self, url: str) -> bool:
        from agent_reach.utils.url import host_matches

        return host_matches(url, "youtube.com", "youtu.be")

    # ── unified entry backends ──

    def _ytdlp_read(self, *, target: str, timeout: float) -> list:
        out = _run_ytdlp(["--dump-json", "--skip-download", "--no-playlist", _video_url(target)], timeout)
        info = json.loads(out.splitlines()[-1])
        chapters = _chapters(info)
        text = info.get("description")
        if chapters and not _lists_chapters(text, chapters):
            listing = "\n".join(f"{_clock(c['start_time'])} {c['title']}" for c in chapters)
            text = f"{text}\n\nChapters:\n{listing}" if text else f"Chapters:\n{listing}"
        return [
            make_item(
                title=info.get("title"),
                url=info.get("webpage_url"),
                author=info.get("uploader") or info.get("channel"),
                published_at=_iso_date(info.get("upload_date")),
                text=text,
                raw={**{k: info.get(k) for k in _RAW_KEYS}, "chapters": chapters or None},
            )
        ]

    def _ytdlp_search(self, *, query: str, limit: int, timeout: float) -> list:
        out = _run_ytdlp(["--flat-playlist", "--dump-json", f"ytsearch{limit}:{query}"], timeout)
        items = []
        for line in out.splitlines():
            if not line.strip():
                continue
            info = json.loads(line)
            vid = info.get("id")
            items.append(
                make_item(
                    title=info.get("title"),
                    url=info.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else None),
                    author=info.get("channel") or info.get("uploader"),
                    text=info.get("description"),
                    raw={k: info.get(k) for k in _RAW_KEYS},
                )
            )
        return items

    def _ytdlp_subtitle(self, *, target: str, lang: str, timeout: float, timestamps: int = 0) -> list:
        url = _video_url(target)
        wanted = [x.strip() for x in lang.split(",") if x.strip()]
        compiled = _compile_lang_patterns(wanted)
        with private_temporary_directory(prefix="agent-reach-subs-") as tmp:
            info_path = os.path.join(tmp, "info.json")
            deadline = time.monotonic() + timeout  # one budget for both yt-dlp calls
            info = json.loads(_run_ytdlp(["-J", "--no-playlist", url], timeout))
            with open(info_path, "w", encoding="utf-8") as fh:
                json.dump(info, fh)
            choice = _pick_subtitle_track(info, wanted, compiled=compiled)
            if choice is None:
                raise ReachError(NOT_FOUND, f"no subtitles in {', '.join(wanted)} for this video")
            code, automatic = choice
            left = deadline - time.monotonic()
            if left <= 0:
                raise ReachError(TIMEOUT, f"finding the subtitle track used the whole {timeout:.0f}s")
            _run_ytdlp(
                [
                    "--load-info-json", info_path,
                    "--skip-download", "--no-simulate",
                    "--write-auto-subs" if automatic else "--write-subs",
                    "--sub-langs", re.escape(code), "--sub-format", "vtt",
                    "-o", "%(id)s.%(ext)s",
                ],
                left,
                cwd=tmp,
            )
            files = [f for f in os.listdir(tmp) if f.endswith(".vtt")]
            if not files:
                raise ReachError(NOT_FOUND, f"no subtitles in {', '.join(wanted)} for this video")
            with open(os.path.join(tmp, files[0]), encoding="utf-8", errors="replace") as fh:
                convert = vtt_to_timestamped_text if timestamps else vtt_to_text
                text = convert(fh.read())
        return [make_item(title=info.get("title"), url=url, text=text, raw={"lang": code})]

    def _whisper_transcribe(self, *, target: str, timeout: float) -> list:
        from agent_reach.transcribe import NoProviderConfigured, TranscribeError
        from agent_reach.transcribe import transcribe as _transcribe

        url = _video_url(target)
        try:
            text = _transcribe(url)
        except NoProviderConfigured:
            raise ReachError(
                "NEED_SETUP", "no Whisper API key configured",
                hint="Ask the user for a free key from https://console.groq.com, then run `agent-reach configure groq-key`.",
            ) from None
        except TranscribeError as exc:
            raise ReachError("UPSTREAM_BROKEN", str(exc)[:300]) from None
        return [make_item(url=url, text=text)]
