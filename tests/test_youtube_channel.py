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

import json as _json
from pathlib import Path

import pytest

from agent_reach.channels import youtube as youtube_mod
from agent_reach.channels.youtube import YouTubeChannel
from agent_reach.runtime.result import BAD_INPUT, ReachError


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


# --- playlist and channel links (#1141) ---

def _record_ytdlp(monkeypatch, output: str) -> list:
    calls = []

    def fake_run(args, timeout, cwd=None):
        calls.append(list(args))
        return output

    monkeypatch.setattr(youtube_mod, "_run_ytdlp", fake_run)
    return calls


def test_read_fetches_only_the_video_of_a_link_with_a_playlist(monkeypatch):
    info = {"title": "the linked video", "webpage_url": "https://www.youtube.com/watch?v=aaaaaaaaaaa"}
    calls = _record_ytdlp(monkeypatch, _json.dumps(info) + "\n")
    url = "https://www.youtube.com/watch?v=aaaaaaaaaaa&list=PLxyz&index=3"

    items = YouTubeChannel()._ytdlp_read(target=url, timeout=10)

    assert "--no-playlist" in calls[0]
    assert calls[0][-1] == url
    assert items[0]["title"] == "the linked video"


def test_subtitle_fetches_only_the_video_of_a_link_with_a_playlist(monkeypatch, tmp_path):
    calls = []

    def fake_run(args, timeout, cwd=None):
        calls.append(list(args))
        Path(cwd, "aaaaaaaaaaa.en.vtt").write_text("WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nhello\n", encoding="utf-8")
        return "the linked video\n"

    monkeypatch.setattr(youtube_mod, "_run_ytdlp", fake_run)

    items = YouTubeChannel()._ytdlp_subtitle(
        target="https://www.youtube.com/watch?v=aaaaaaaaaaa&list=RDaaaaaaaaaaa", lang="en", timeout=10
    )

    assert "--no-playlist" in calls[0]
    assert items[0]["text"] == "hello"


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/playlist?list=PLxyz",
        "https://www.youtube.com/watch?list=PLxyz",
        "https://www.youtube.com/@somechannel",
        "https://www.youtube.com/@somechannel/videos",
        "https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv",
        "https://www.youtube.com/c/SomeName",
        "https://www.youtube.com/user/somename",
        "youtube.com/playlist?list=PLxyz",
    ],
)
def test_read_and_subtitle_reject_playlist_and_channel_pages(monkeypatch, url):
    calls = _record_ytdlp(monkeypatch, "")
    ch = YouTubeChannel()

    for call in (
        lambda: ch._ytdlp_read(target=url, timeout=10),
        lambda: ch._ytdlp_subtitle(target=url, lang="en", timeout=10),
    ):
        with pytest.raises(ReachError) as excinfo:
            call()
        assert excinfo.value.code == BAD_INPUT
    assert calls == []


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=aaaaaaaaaaa",
        "https://m.youtube.com/watch?v=aaaaaaaaaaa&list=PLxyz",
        "https://youtu.be/aaaaaaaaaaa?list=PLxyz",
        "https://www.youtube.com/shorts/aaaaaaaaaaa",
        "https://www.youtube.com/live/aaaaaaaaaaa",
    ],
)
def test_video_links_are_passed_through(url):
    assert youtube_mod._video_url(url) == url
