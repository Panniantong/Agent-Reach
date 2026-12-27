# -*- coding: utf-8 -*-
"""YouTube — video info, search, subtitles, comments (yt-dlp) and Whisper transcription."""

import html
import json
import os
import re
import shutil
import sys
import time
from urllib.parse import parse_qs, urlsplit

from agent_reach.runtime.result import (
    BAD_INPUT,
    NOT_FOUND,
    PLATFORM_BLOCKED,
    RATE_LIMITED,
    TIMEOUT,
    ReachError,
    make_item,
    unix_to_iso,
)
from agent_reach.runtime.run import CommandFailed, run_cmd
from agent_reach.utils.paths import private_temporary_directory

from .base import Action, Channel, Param

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_VTT_TIME_RE = re.compile(
    r"^(?:\d{2,}:)?\d{2}:\d{2}\.\d{3}[ \t]+-->[ \t]+"
    r"(?:\d{2,}:)?\d{2}:\d{2}\.\d{3}(?:[ \t]|$)"
)
_TAG_RE = re.compile(r"<[^>]+>")
_DEFAULT_LANGS = "zh-Hans,zh,en,en-orig"
_RAW_KEYS = ("id", "duration", "view_count", "like_count", "channel_id", "tags", "categories")
_MAX_COMMENTS = 100
_COMMENT_SORTS = ("top", "new")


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


def _single_video_url(target: str) -> str:
    """The plain watch link of the one video `target` names.

    yt-dlp's --no-playlist only helps when the link also names a video. A playlist or
    channel link would go through every video in it.
    """
    from agent_reach.utils.url import host_matches

    url = _video_url(target)
    parts = urlsplit(url)
    path = [p for p in parts.path.split("/") if p]
    video_id = ""
    if host_matches(url, "youtu.be"):
        video_id = path[0] if path else ""
    elif path == ["watch"]:
        video_id = parse_qs(parts.query).get("v", [""])[0]
    elif len(path) > 1 and path[0] in ("shorts", "live", "embed", "v"):
        video_id = path[1]
    # /embed/videoseries?list=... is a playlist, and "videoseries" has 11 characters too.
    if not _VIDEO_ID_RE.fullmatch(video_id) or video_id == "videoseries":
        raise ReachError(BAD_INPUT, "comments needs a link to one video, not a playlist or channel")
    return f"https://www.youtube.com/watch?v={video_id}"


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


def vtt_to_text(vtt: str) -> str:
    """Plain text from WebVTT: drop headers, timings, tags; collapse auto-caption repeats."""
    out: list[str] = []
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
        if _VTT_TIME_RE.match(s):
            in_cue = True
            continue
        if not in_cue:
            # Headers and optional cue identifiers precede the timing line.
            continue
        s = html.unescape(_TAG_RE.sub("", s)).strip()
        if s and (not out or out[-1] != s):
            out.append(s)
    return "\n".join(out)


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
            ),
            (("yt-dlp", "_ytdlp_subtitle"),),
            live_test={"target": "https://www.youtube.com/watch?v=jNQXAC9IVRw"},
        ),
        Action(
            "comments",
            "Top-level comments of a video (no replies); sort by top or new",
            (
                Param("target", "video link or id"),
                Param("limit", f"max comments (1..{_MAX_COMMENTS})", required=False, type=int, default=20),
                Param("sort", "top (default) or new", required=False, default="top"),
            ),
            (("yt-dlp", "_ytdlp_comments"),),
            live_test={"target": "https://www.youtube.com/watch?v=jNQXAC9IVRw", "limit": 3},
            timeout=120,
        ),
        Action(
            "transcribe",
            "Speech-to-text of a video's audio (uses Groq/OpenAI Whisper quota)",
            (Param("target", "video link or id"),),
            (("whisper", "_whisper_transcribe"),),
            timeout=1800,
        ),
    )

    def can_handle(self, url: str) -> bool:
        from agent_reach.utils.url import host_matches

        return host_matches(url, "youtube.com", "youtu.be")

    # ── unified entry backends ──

    def _ytdlp_read(self, *, target: str, timeout: float) -> list:
        out = _run_ytdlp(["--dump-json", "--skip-download", "--no-playlist", _video_url(target)], timeout)
        info = json.loads(out.splitlines()[-1])
        return [
            make_item(
                title=info.get("title"),
                url=info.get("webpage_url"),
                author=info.get("uploader") or info.get("channel"),
                published_at=_iso_date(info.get("upload_date")),
                text=info.get("description"),
                raw={k: info.get(k) for k in _RAW_KEYS},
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

    def _ytdlp_subtitle(self, *, target: str, lang: str, timeout: float) -> list:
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
                text = vtt_to_text(fh.read())
        return [make_item(title=info.get("title"), url=url, text=text, raw={"lang": code})]

    def validate_params(self, action, params):
        if action == "comments":
            if params["sort"] not in _COMMENT_SORTS:
                raise ReachError(BAD_INPUT, "sort must be 'top' or 'new'")
            if not 1 <= params["limit"] <= _MAX_COMMENTS:
                raise ReachError(BAD_INPUT, f"limit must be between 1 and {_MAX_COMMENTS}")

    def _ytdlp_comments(self, *, target: str, limit: int, sort: str, timeout: float) -> list:
        self.validate_params("comments", {"limit": limit, "sort": sort})
        url = _single_video_url(target)
        # max_comments=<total>,<parents>,<replies>,<replies per thread>: ask for top-level only.
        extractor_args = f"youtube:max_comments={limit},{limit},0,0;comment_sort={sort}"
        out = _run_ytdlp(
            ["--dump-json", "--skip-download", "--no-playlist", "--write-comments",
             "--extractor-args", extractor_args, url],
            timeout,
        )
        info = json.loads(out.splitlines()[-1])
        video_id = info.get("id")
        items = []
        for c in info.get("comments") or []:
            if c.get("parent") not in (None, "root"):
                continue
            cid = c.get("id")
            items.append(
                make_item(
                    url=f"https://www.youtube.com/watch?v={video_id}&lc={cid}" if video_id and cid else None,
                    author=c.get("author"),
                    published_at=unix_to_iso(c.get("timestamp")),
                    text=c.get("text"),
                    raw={
                        "id": cid,
                        "video_id": video_id,
                        "like_count": c.get("like_count"),
                        "is_pinned": c.get("is_pinned"),
                        "author_is_uploader": c.get("author_is_uploader"),
                        # YouTube only says "7 years ago"; yt-dlp turns that into a timestamp.
                        "time_text": c.get("_time_text"),
                        "timestamp_approximate": c.get("timestamp") is not None,
                    },
                )
            )
        return items[:limit]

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
