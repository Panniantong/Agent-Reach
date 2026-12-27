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
        if "-J" in args:
            return json.dumps({"title": "A title", "subtitles": {"en": _track()}})
        Path(cwd, "abcdefghijk.en.vtt").write_text(vtt, encoding="utf-8")
        return ""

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
    assert _lists_chapters("Chapters\n- 00:00 - Intro\n- (01:15) main", chapters)
    assert not _lists_chapters("A video about things", chapters)
    # Times that only contain a chapter's, times without the titles, and half a list.
    assert not _lists_chapters("Intro: started at 10:00.\nMain part stopped at 11:15.", chapters)
    assert not _lists_chapters("Doors at 0:00, music from 1:15", chapters)
    assert not _lists_chapters("0:00 Intro", chapters)
