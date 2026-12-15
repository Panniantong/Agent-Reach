# -*- coding: utf-8 -*-
"""Dedicated tests for the ``youtube`` channel.

YouTube's readiness is layered: yt-dlp must probe alive (missing / broken /
unrunnable are distinct), a JS runtime is mandatory (deno works out of the
box, Node needs an explicit ``--js-runtimes`` config), and transcription
readiness (whisper provider + ffmpeg/ffprobe) is surfaced for ``doctor`` without
gating the backend. These tests stub ``probe_command`` / ``shutil.which``
so every branch runs offline. Follow-up to #331 — extends dedicated
channel coverage after rss (#360), github (#361), web (#363),
reddit (#364), xueqiu (#365) and v2ex (#366).
"""

from pathlib import Path

from agent_reach.channels.youtube import YouTubeChannel


def _which(*present):
    """shutil.which side effect: returns a path for the named tools present."""
    return lambda name: f"/usr/bin/{name}" if name in present else None


# --- can_handle ---

def test_can_handle_matches_youtube_hosts():
    ch = YouTubeChannel()
    for url in [
        "https://www.youtube.com/watch?v=abc",
        "https://youtu.be/abc",
        "https://m.youtube.com/watch?v=abc",
        "https://YOUTUBE.COM/shorts/x",
    ]:
        assert ch.can_handle(url) is True, url
    for url in ["https://example.com", "https://vimeo.com/123", ""]:
        assert ch.can_handle(url) is False, url


# --- _has_js_runtime_config ---









# --- check(): yt-dlp probe states ---







# --- check(): JS runtime gating (backend stays yt-dlp once the probe is ok) ---











def test_constraints_pin_ytdlp_to_current_stable_release():
    constraints = Path(__file__).parents[1] / "constraints.txt"
    pin = next(
        line
        for line in constraints.read_text(encoding="utf-8").splitlines()
        if line.startswith("yt-dlp==")
    )

    assert pin == "yt-dlp==2026.8.19"


def test_project_installs_official_ytdlp_default_dependencies():
    root = Path(__file__).parents[1]
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    constraints = (root / "constraints.txt").read_text(encoding="utf-8")

    assert '"yt-dlp[default]==2026.8.19"' in pyproject
    assert "yt-dlp-ejs==0.8.0" in constraints




# --- check(): transcription readiness surfaced (deno present so JS path is ok) ---









# --- TLS trust store ---

def test_ytdlp_uses_system_trust_store_when_ssl_cert_file_is_set(monkeypatch):
    from agent_reach.channels import youtube

    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)
    assert "no-certifi" not in youtube._ytdlp_argv("--version")
    monkeypatch.setenv("SSL_CERT_FILE", "/etc/ssl/corp-bundle.pem")
    argv = youtube._ytdlp_argv("--version")
    assert argv[argv.index("--compat-options") + 1] == "no-certifi"


# --- subtitle timestamps and chapters ---

_ROLLING_VTT = (
    "WEBVTT\nKind: captions\nLanguage: en\n\n"
    "00:00:01.000 --> 00:00:03.000\nhello world\n\n"
    "00:00:03.000 --> 00:00:05.000\nhello world\nsecond line\n\n"
    "00:00:12.000 --> 00:00:14.000\nsecond line\nthird &amp; last\n\n"
    "00:00:31.000 --> 00:00:33.000\nnext paragraph\n\n"
    "00:01:05.500 --> 00:01:07.000\n<c>much later</c>\n"
)


def test_timestamped_text_groups_cues_into_30_second_paragraphs():
    from agent_reach.channels.youtube import vtt_to_timestamped_text

    assert vtt_to_timestamped_text(_ROLLING_VTT) == (
        "[0:01] hello world second line third & last\n"
        "[0:31] next paragraph\n"
        "[1:05] much later"
    )


def test_timestamped_text_switches_to_hours_after_one_hour():
    from agent_reach.channels.youtube import vtt_to_timestamped_text

    vtt = (
        "WEBVTT\n\n"
        "00:59:58.000 --> 01:00:00.000\nalmost\n\n"
        "01:00:40.000 --> 01:00:42.000\nthere\n\n"
        "02:03:04.000 --> 02:03:06.000\nlate\n"
    )
    assert vtt_to_timestamped_text(vtt) == "[59:58] almost\n[1:00:40] there\n[2:03:04] late"


def test_timestamped_text_of_empty_vtt_is_empty():
    from agent_reach.channels.youtube import vtt_to_timestamped_text

    assert vtt_to_timestamped_text("WEBVTT\n") == ""


def test_plain_text_is_unchanged_by_timestamp_support():
    from agent_reach.channels.youtube import vtt_to_text

    assert vtt_to_text(_ROLLING_VTT) == (
        "hello world\nsecond line\nthird & last\nnext paragraph\nmuch later"
    )


def _fake_subtitle_run(monkeypatch, vtt):
    from agent_reach.channels import youtube

    def fake(args, timeout, cwd=None):
        Path(cwd, "abcdefghijk.en.vtt").write_text(vtt, encoding="utf-8")
        return "A title\n"

    monkeypatch.setattr(youtube, "_run_ytdlp", fake)


def test_subtitle_timestamps_param_is_optional_and_off_by_default():
    action = next(a for a in YouTubeChannel.actions if a.name == "subtitle")
    param = next(p for p in action.params if p.name == "timestamps")
    assert (param.required, param.type, param.default) == (False, int, 0)


def test_subtitle_output_is_plain_by_default(monkeypatch):
    _fake_subtitle_run(monkeypatch, _ROLLING_VTT)
    [item] = YouTubeChannel()._ytdlp_subtitle(target="abcdefghijk", lang="en", timeout=5)
    assert item["text"].splitlines()[0] == "hello world"
    assert "[" not in item["text"]
    assert item["raw"] == {"lang": "en"}


def test_subtitle_timestamps_flag_adds_time_prefixes(monkeypatch):
    _fake_subtitle_run(monkeypatch, _ROLLING_VTT)
    [item] = YouTubeChannel()._ytdlp_subtitle(target="abcdefghijk", lang="en", timeout=5, timestamps=1)
    assert item["text"].splitlines()[0] == "[0:01] hello world second line third & last"


def _fake_read_run(monkeypatch, info):
    import json

    from agent_reach.channels import youtube

    monkeypatch.setattr(youtube, "_run_ytdlp", lambda args, timeout, cwd=None: json.dumps(info))


def test_read_includes_chapters_in_raw_and_text(monkeypatch):
    _fake_read_run(monkeypatch, {
        "title": "T", "webpage_url": "https://www.youtube.com/watch?v=abcdefghijk",
        "description": "About this video",
        "chapters": [
            {"title": "Intro", "start_time": 0.0, "end_time": 62.0},
            {"title": "Deep dive", "start_time": 62.0, "end_time": 4000.0},
            {"title": "Outro", "start_time": 3725.4, "end_time": 4000.0},
        ],
    })
    [item] = YouTubeChannel()._ytdlp_read(target="abcdefghijk", timeout=5)
    assert item["raw"]["chapters"] == [
        {"title": "Intro", "start_time": 0},
        {"title": "Deep dive", "start_time": 62},
        {"title": "Outro", "start_time": 3725},
    ]
    assert item["text"] == "About this video\n\nChapters:\n0:00 Intro\n1:02 Deep dive\n1:02:05 Outro"
    assert item["raw"]["id"] is None  # existing raw keys are still there


def test_read_without_chapters_leaves_text_unchanged(monkeypatch):
    for info_chapters in (None, []):
        _fake_read_run(monkeypatch, {
            "title": "T", "description": "About this video", "chapters": info_chapters,
        })
        [item] = YouTubeChannel()._ytdlp_read(target="abcdefghijk", timeout=5)
        assert item["text"] == "About this video"
        assert item["raw"]["chapters"] is None


def test_timestamped_paragraph_edge_is_exact():
    from agent_reach.channels.youtube import vtt_to_timestamped_text

    vtt = "WEBVTT\n\n00:02.001 --> 00:03.000\na\n\n00:32.001 --> 00:33.000\nb\n"
    assert vtt_to_timestamped_text(vtt) == "[0:02] a\n[0:32] b"


def test_subtitle_timestamps_must_be_zero_or_one():
    import pytest

    from agent_reach.runtime.result import ReachError

    ch = YouTubeChannel()
    ch.validate_params("subtitle", {"target": "jNQXAC9IVRw", "timestamps": 1})
    with pytest.raises(ReachError):
        ch.validate_params("subtitle", {"target": "jNQXAC9IVRw", "timestamps": 2})


def test_read_skips_chapter_block_when_description_lists_them():
    from agent_reach.channels.youtube import _lists_chapters

    chapters = [{"title": "Intro", "start_time": 0}, {"title": "Main", "start_time": 75}]
    assert _lists_chapters("0:00 Intro\n1:15 Main", chapters)
    assert not _lists_chapters("A video about things", chapters)
