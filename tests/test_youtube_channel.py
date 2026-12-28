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

import json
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












# --- playlist links ---
#
# A link opened from a playlist or a Mix looks like watch?v=<id>&list=<playlist>.
# Without --no-playlist yt-dlp extracts every entry of the playlist, so `read`
# would return another video's metadata and `subtitle` another video's captions.

PLAYLIST_LINK = "https://www.youtube.com/watch?v=jNQXAC9IVRw&list=PLAYLIST1"


def test_read_of_a_playlist_link_asks_ytdlp_for_the_single_video(monkeypatch):
    import json

    import agent_reach.channels.youtube as yt

    seen = {}

    def fake_run(argv, **kwargs):
        seen["argv"] = argv
        return json.dumps({"id": "jNQXAC9IVRw", "title": "Me at the zoo",
                           "webpage_url": "https://www.youtube.com/watch?v=jNQXAC9IVRw"})

    monkeypatch.setattr(yt, "run_cmd", fake_run)
    items = YouTubeChannel()._ytdlp_read(target=PLAYLIST_LINK, timeout=30)

    assert items[0]["title"] == "Me at the zoo"
    assert "--no-playlist" in seen["argv"]


def test_subtitle_of_a_playlist_link_asks_ytdlp_for_the_single_video(monkeypatch):
    import agent_reach.channels.youtube as yt

    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        if "-J" in argv:
            return json.dumps({"id": "jNQXAC9IVRw", "title": "Me at the zoo",
                               "subtitles": {"en": [{"ext": "vtt", "url": "https://example.com/en"}]}})
        Path(kwargs["cwd"], "jNQXAC9IVRw.en.vtt").write_text(
            "WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nzoo words\n", encoding="utf-8")
        return ""

    monkeypatch.setattr(yt, "run_cmd", fake_run)
    items = YouTubeChannel()._ytdlp_subtitle(target=PLAYLIST_LINK, lang="en", timeout=30)

    # The playlist question is settled when the metadata is fetched; the download reuses it.
    lookup, download = calls
    assert "--no-playlist" in lookup and PLAYLIST_LINK in lookup
    assert PLAYLIST_LINK not in download
    assert (items[0]["title"], items[0]["text"]) == ("Me at the zoo", "zoo words")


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


# --- subtitle track choice ---

def _track(translated=False):
    tail = "&tlang=zh-Hans" if translated else ""
    return [{"ext": "vtt", "url": f"https://www.youtube.com/api/timedtext?v=x{tail}"}]


def test_subtitle_prefers_manual_track_over_machine_translation():
    from agent_reach.channels.youtube import _pick_subtitle_track

    info = {
        "subtitles": {"en": _track()},
        "automatic_captions": {"en": _track(), "en-orig": _track(), "zh-Hans": _track(translated=True)},
    }

    assert _pick_subtitle_track(info, ["zh-Hans", "zh", "en", "en-orig"]) == ("en", False)


def test_subtitle_prefers_original_auto_captions_over_translated_ones():
    from agent_reach.channels.youtube import _pick_subtitle_track

    info = {"automatic_captions": {"en-orig": _track(), "zh-Hans": _track(translated=True)}}

    assert _pick_subtitle_track(info, ["zh-Hans", "en-orig"]) == ("en-orig", True)


def test_subtitle_reads_lang_as_its_orig_track_when_youtube_lists_lang_as_translations():
    from agent_reach.channels.youtube import _pick_subtitle_track

    info = {"automatic_captions": {"en": _track(translated=True), "en-orig": _track()}}

    assert _pick_subtitle_track(info, ["en"]) == ("en-orig", True)


def test_subtitle_falls_back_to_translated_track_and_ignores_live_chat():
    from agent_reach.channels.youtube import _pick_subtitle_track

    info = {
        "subtitles": {"live_chat": _track()},
        "automatic_captions": {"zh-Hans": _track(translated=True)},
    }

    assert _pick_subtitle_track(info, ["live_chat", "zh-Hans"]) == ("zh-Hans", True)
    assert _pick_subtitle_track(info, ["fr"]) is None


def test_subtitle_downloads_only_the_chosen_track(monkeypatch):
    from agent_reach.channels import youtube

    info = {
        "title": "Demo",
        "subtitles": {"en": _track()},
        "automatic_captions": {"zh-Hans": _track(translated=True)},
    }
    calls = []

    def fake_run(args, timeout, cwd=None):
        calls.append(args)
        if "-J" in args:
            return json.dumps(info)
        Path(cwd, "x.en.vtt").write_text("WEBVTT\n\n00:00.000 --> 00:01.000\nhello\n", encoding="utf-8")
        return ""

    monkeypatch.setattr(youtube, "_run_ytdlp", fake_run)
    items = YouTubeChannel()._ytdlp_subtitle(target="C33hJGt-ySg", lang="zh-Hans,zh,en,en-orig", timeout=30)

    download = calls[-1]
    assert download[download.index("--sub-langs") + 1] == "en"
    assert "--write-subs" in download and "--write-auto-subs" not in download
    assert (items[0]["title"], items[0]["text"], items[0]["raw"]) == ("Demo", "hello", {"lang": "en"})


def test_subtitle_without_wanted_track_is_not_found_and_skips_download(monkeypatch):
    from agent_reach.channels import youtube
    from agent_reach.runtime.result import NOT_FOUND, ReachError

    calls = []

    def fake_run(args, timeout, cwd=None):
        calls.append(args)
        return json.dumps({"subtitles": {"de": _track()}})

    monkeypatch.setattr(youtube, "_run_ytdlp", fake_run)
    with pytest.raises(ReachError) as caught:
        YouTubeChannel()._ytdlp_subtitle(target="C33hJGt-ySg", lang="en", timeout=30)

    assert caught.value.code == NOT_FOUND
    assert len(calls) == 1


@pytest.mark.parametrize(("wanted", "expected"), [
    (["en.*"], ("en-GB", False)),
    (["EN-gb"], ("en-GB", False)),
    (["all", "-en.*"], ("de", False)),
    (["fr"], ("fr", True)),
])
def test_subtitle_lang_accepts_ytdlp_patterns(wanted, expected):
    from agent_reach.channels.youtube import _pick_subtitle_track

    info = {
        "subtitles": {"en-GB": _track(), "de": _track()},
        "automatic_captions": {"en": _track(), "en-orig": _track(), "fr": _track(translated=True)},
    }

    assert _pick_subtitle_track(info, wanted) == expected


@pytest.mark.parametrize("lang", ["(?i)en.*", "(?i)en"])
def test_subtitle_lang_inline_global_flags_match_orig_track(monkeypatch, lang):
    from agent_reach.channels import youtube

    info = {"title": "Spoken", "automatic_captions": {"en-orig": _track(), "zh-Hans": _track(translated=True)}}

    def fake_run(args, timeout, cwd=None):
        if "-J" in args:
            return json.dumps(info)
        Path(cwd, "x.en-orig.vtt").write_text("WEBVTT\n\n00:00.000 --> 00:01.000\nspoken line\n", encoding="utf-8")
        return ""

    monkeypatch.setattr(youtube, "_run_ytdlp", fake_run)
    items = YouTubeChannel()._ytdlp_subtitle(target="jNQXAC9IVRw", lang=lang, timeout=30.0)

    assert items[0]["raw"]["lang"] == "en-orig"
    assert items[0]["text"] == "spoken line"


@pytest.mark.parametrize("info", [
    pytest.param({"subtitles": {"en": _track()}}, id="with-subtitles"),
    pytest.param({}, id="without-subtitles"),
])
def test_subtitle_rejects_an_invalid_lang_pattern(info):
    from agent_reach.channels.youtube import _pick_subtitle_track
    from agent_reach.runtime.result import BAD_INPUT, ReachError

    with pytest.raises(ReachError) as caught:
        _pick_subtitle_track(info, ["en["])

    assert caught.value.code == BAD_INPUT


@pytest.mark.parametrize("info", [
    pytest.param({"title": "Has subs", "subtitles": {"en": _track()}}, id="with-subtitles"),
    pytest.param({"title": "No subs"}, id="without-subtitles"),
])
def test_subtitle_rejects_an_invalid_lang_pattern_before_network(monkeypatch, info):
    from agent_reach.channels import youtube
    from agent_reach.runtime.result import BAD_INPUT, ReachError

    calls = []

    def fake_run(args, timeout, cwd=None):
        calls.append(args)
        return json.dumps(info)

    monkeypatch.setattr(youtube, "_run_ytdlp", fake_run)
    with pytest.raises(ReachError) as caught:
        YouTubeChannel()._ytdlp_subtitle(target="jNQXAC9IVRw", lang="en[", timeout=30.0)

    assert caught.value.code == BAD_INPUT
    assert calls == []


def test_default_langs_prefer_the_spoken_language_over_a_translation():
    from agent_reach.channels.youtube import _DEFAULT_LANGS, _pick_subtitle_track

    info = {"automatic_captions": {
        "ar": _track(), "ar-orig": _track(), "en": _track(translated=True), "zh-Hans": _track(translated=True)}}
    default = _DEFAULT_LANGS.split(",")

    assert _pick_subtitle_track(info, default) == ("ar-orig", True)
    assert _pick_subtitle_track({**info, "subtitles": {"ar": _track()}}, default) == ("ar", False)
    # Spoken auto captions without an -orig key still beat machine translations on defaults.
    no_orig = {"automatic_captions": {"ja": _track(), "en": _track(translated=True), "zh-Hans": _track(translated=True)}}
    assert _pick_subtitle_track(no_orig, default) == ("ja", True)
    # An explicit language is a request for that language, translated or not.
    assert _pick_subtitle_track(info, ["en"]) == ("en", True)


@pytest.mark.parametrize("spent", [18.0, 31.0])
def test_subtitle_calls_share_one_time_budget(monkeypatch, spent):
    from agent_reach.channels import youtube
    from agent_reach.runtime.result import TIMEOUT, ReachError

    now, budgets = [100.0], []

    def fake_run(args, timeout, cwd=None):
        budgets.append(timeout)
        if "-J" in args:
            now[0] += spent
            return json.dumps({"title": "Demo", "subtitles": {"en": _track()}})
        Path(cwd, "x.en.vtt").write_text("WEBVTT\n\n00:00.000 --> 00:01.000\nhello\n", encoding="utf-8")
        return ""

    monkeypatch.setattr(youtube.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(youtube, "_run_ytdlp", fake_run)
    call = dict(target="C33hJGt-ySg", lang="en", timeout=30.0)
    if spent > 30:
        with pytest.raises(ReachError) as caught:
            YouTubeChannel()._ytdlp_subtitle(**call)
        assert caught.value.code == TIMEOUT and budgets == [30.0]
    else:
        assert YouTubeChannel()._ytdlp_subtitle(**call)[0]["text"] == "hello"
        assert budgets == [30.0, 12.0]


# --- playlist and channel pages (#1141) ---

def _record_ytdlp(monkeypatch, output: str) -> list:
    calls = []

    def fake_run(args, timeout, cwd=None):
        calls.append(list(args))
        return output

    monkeypatch.setattr(youtube_mod, "_run_ytdlp", fake_run)
    return calls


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
