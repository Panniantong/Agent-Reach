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


# --- comments ---

def _comment(cid, text, parent="root", **extra):
    return {"id": cid, "text": text, "parent": parent, "author": f"@u{cid}",
            "timestamp": 1700000000, "like_count": 5, **extra}


def _run_comments(monkeypatch, comments, params=None):
    import json

    import pytest

    from agent_reach.channels import youtube
    from agent_reach.runtime.dispatch import run_action

    calls = []

    def fake(args, timeout, cwd=None):
        calls.append(args)
        return "noise\n" + json.dumps({"id": "jNQXAC9IVRw", "comments": comments})

    monkeypatch.setattr(youtube, "_run_ytdlp", fake)
    monkeypatch.setattr(youtube, "run_cmd", lambda *a, **k: pytest.fail("unexpected subprocess"))
    result = run_action(YouTubeChannel(), "comments",
                        {"target": "jNQXAC9IVRw", **(params or {})}, only_backend="yt-dlp")
    return result, calls


def test_comments_map_fields_and_skip_replies(monkeypatch):
    result, _ = _run_comments(monkeypatch, [
        _comment("a1", "first", is_pinned=True, author_is_uploader=True),
        _comment("a1.r1", "a reply", parent="a1"),
        _comment("b2", "second"),
    ])
    assert result["ok"]
    first, second = result["items"]
    assert [first["text"], second["text"]] == ["first", "second"]
    assert first["author"] == "@ua1"
    assert first["published_at"] == "2023-11-14T22:13:20Z"
    assert first["url"] == "https://www.youtube.com/watch?v=jNQXAC9IVRw&lc=a1"
    assert first["raw"] == {"id": "a1", "video_id": "jNQXAC9IVRw", "like_count": 5,
                            "is_pinned": True, "author_is_uploader": True,
                            "time_text": None, "timestamp_approximate": True}


def test_comments_keep_youtube_relative_time(monkeypatch):
    result, _ = _run_comments(monkeypatch, [
        _comment("a1", "dated", _time_text="7 years ago"),
        _comment("b2", "undated", timestamp=None),
    ])
    dated, undated = result["items"]
    assert dated["raw"]["time_text"] == "7 years ago" and dated["raw"]["timestamp_approximate"]
    assert not undated["published_at"] and undated["raw"]["timestamp_approximate"] is False


def test_comments_stay_on_one_video_and_refuse_playlists(monkeypatch):
    _, calls = _run_comments(monkeypatch, [], {"target": "https://www.youtube.com/watch?v=jNQXAC9IVRw&list=PL1"})
    assert "--no-playlist" in calls[0]
    result, calls = _run_comments(monkeypatch, [], {"target": "https://www.youtube.com/playlist?list=PL1"})
    assert result["error"]["code"] == "BAD_INPUT" and calls == []


def test_comments_pass_limit_and_sort_to_ytdlp(monkeypatch):
    _, calls = _run_comments(monkeypatch, [], {"limit": 7, "sort": "new"})
    args = calls[0]
    assert "--write-comments" in args and "--skip-download" in args
    assert args[args.index("--extractor-args") + 1] == "youtube:max_comments=7,7,0,0;comment_sort=new"
    assert args[-1] == "https://www.youtube.com/watch?v=jNQXAC9IVRw"


def test_comments_default_to_top_sorted_twenty(monkeypatch):
    _, calls = _run_comments(monkeypatch, [])
    args = calls[0]
    assert args[args.index("--extractor-args") + 1] == "youtube:max_comments=20,20,0,0;comment_sort=top"


def test_comments_are_capped_at_limit(monkeypatch):
    result, _ = _run_comments(monkeypatch, [_comment(f"c{i}", f"t{i}") for i in range(5)], {"limit": 2})
    assert [i["text"] for i in result["items"]] == ["t0", "t1"]


def test_comments_empty_or_disabled_returns_no_items(monkeypatch):
    for comments in ([], None):
        result, _ = _run_comments(monkeypatch, comments)
        assert result["ok"] and result["items"] == []


def test_comments_reject_bad_sort_and_limit(monkeypatch):
    for params in ({"sort": "hot"}, {"limit": 101}, {"limit": 0}):
        result, calls = _run_comments(monkeypatch, [], params)
        assert result["error"]["code"] == "BAD_INPUT", params
        assert calls == []
