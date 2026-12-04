"""Douyin channel over the official douyin-open-cli, without network access."""

import hashlib
import io
import json
import os
import tarfile

import pytest

from agent_reach.channels import douyin, get_channel
from agent_reach.runtime import sessions, tools
from agent_reach.runtime.result import ReachError
from agent_reach.runtime.run import CommandFailed

VID = "7700892208563868239"


def _ok(data):
    return json.dumps({"ok": True, "data": data, "meta": {"schema_version": "1"}})


def _api(data):
    return _ok({"err_no": 0, "err_msg": "success", "data": data})


@pytest.fixture
def cli(monkeypatch):
    """Answer douyin-open-cli calls from a dict keyed by the first two arguments."""
    answers, calls = {}, []

    def fake(argv, **kwargs):
        calls.append(argv[1:])
        assert kwargs["env"]["DOUYIN_OPEN_CLI_AUTH_DIR"].endswith("auth")
        out = answers[" ".join(argv[1:3])]
        if isinstance(out, Exception):
            raise out
        return out(argv) if callable(out) else out

    monkeypatch.setattr(douyin, "run_cmd", fake)
    return answers, calls


def test_search_maps_results_and_passes_the_time_window(cli):
    answers, calls = cli
    answers["search video"] = _api({"video_list": [
        {"item_id": "1", "title": "手冲 #咖啡", "nickname": "老姜", "create_time": 1796033126,
         "duration": 7000, "statistics": {"digg_count": 647}},
        {"item_id": "2", "title": "second"},
    ]})
    items = douyin.DouyinChannel()._search(query="咖啡", limit=1, days=7, timeout=10)
    assert calls[0] == ["search", "video", "--keyword", "咖啡", "--count", "1", "--publish-time", "7"]
    assert len(items) == 1
    assert items[0]["url"] == "https://www.douyin.com/video/1"
    assert items[0]["author"] == "老姜"
    assert items[0]["published_at"].startswith("2026-")
    assert items[0]["raw"]["digg_count"] == 647


def test_read_returns_douyin_full_text_and_the_matching_author(cli):
    answers, _ = cli
    answers["video get"] = _api({"VideoInfo": {VID: {
        "ItemInfo": {"BaseInfo": {"OpenUserId": "author", "Desc": "懒人版手冲法", "CreateTime": 1796033126},
                     "StatisticsInfo": {"DiggCountI64": 5, "CommentCountI64": 2}},
        "RelatedUserInfo": {
            f"{VID}.1": {"BaseInfo": {"OpenId": "music-owner", "Nickname": "原声作者"}},
            f"{VID}.2": {"BaseInfo": {"OpenId": "author", "Nickname": "咖啡实验室", "UniqueId": "lab"}},
        },
    }}})
    answers["video text"] = _api({"high_quality_text": "研磨好十八克咖啡粉。"})
    [item] = douyin.DouyinChannel()._read(target=f"https://www.douyin.com/video/{VID}?x=1", timeout=10)
    assert item["author"] == "咖啡实验室"
    assert item["title"] == "懒人版手冲法"
    assert item["text"] == "研磨好十八克咖啡粉。"
    assert item["raw"]["full_text"] is True and item["raw"]["comment_count"] == 2


def test_read_without_video_text_falls_back_to_the_caption(cli):
    answers, _ = cli
    answers["video get"] = _api({"VideoInfo": {VID: {"ItemInfo": {"BaseInfo": {"Desc": "只有文案"}}}}})
    answers["video text"] = _api({"high_quality_text": ""})
    [item] = douyin.DouyinChannel()._read(target=VID, timeout=10)
    assert item["text"] == "只有文案" and item["raw"]["full_text"] is False


def test_missing_video_is_not_found(cli):
    answers, _ = cli
    answers["video get"] = _api({"VideoInfo": {}, "NotExistVideos": [int(VID)]})
    with pytest.raises(ReachError) as err:
        douyin.DouyinChannel()._read(target=VID, timeout=10)
    assert err.value.code == "NOT_FOUND"


def test_comments_read_the_wrapped_result(cli):
    answers, calls = cli
    body = {"err_no": 0, "data": {"total": 49, "comments": [
        {"cid": "c1", "text": "好喝", "create_time": 1796177838, "digg_count": 4, "user": {"nickname": "小仙女"}},
    ]}}
    answers["comment list"] = _ok({"http_responses": [{"body": body}], "result": body})
    [item] = douyin.DouyinChannel()._comments(target=VID, limit=3, timeout=10)
    assert calls[0] == ["comment", "list", "--video-id", VID, "--page-size", "3"]
    assert (item["author"], item["text"], item["raw"]["total"]) == ("小仙女", "好喝", 49)


@pytest.mark.parametrize("code, expected", [
    ("AUTH_REQUIRED", "NEED_LOGIN"), ("REQUEST_TIMEOUT", "TIMEOUT"), ("HTTP_ERROR", "UPSTREAM_BROKEN"),
])
def test_cli_error_envelope_maps_to_unified_codes(cli, code, expected):
    answers, _ = cli
    stdout = json.dumps({"ok": False, "error": {"code": code, "message": f"{code}: boom"}})
    answers["search video"] = CommandFailed("UPSTREAM_BROKEN", "exit 1", stdout=stdout)
    with pytest.raises(ReachError) as err:
        douyin.DouyinChannel()._search(query="x", limit=1, timeout=10)
    assert err.value.code == expected
    if expected == "NEED_LOGIN":
        assert "agent-reach login douyin" in err.value.hint


def test_platform_error_number_is_not_reported_as_empty_success(cli):
    answers, _ = cli
    answers["search video"] = _ok({"err_no": 2190008, "err_msg": "access denied"})
    with pytest.raises(ReachError) as err:
        douyin.DouyinChannel()._search(query="x", limit=1, timeout=10)
    assert err.value.code == "UPSTREAM_BROKEN" and "2190008" in err.value.message


@pytest.mark.parametrize("target", [
    VID, f"https://www.douyin.com/video/{VID}", f"https://www.douyin.com/jingxuan?modal_id={VID}",
    f"https://www.iesdouyin.com/share/video/{VID}/?region=CN",
])
def test_video_id_from_ids_and_links(target):
    assert douyin._video_id(target, 5) == VID


def test_only_douyin_short_links_are_resolved(monkeypatch):
    monkeypatch.setattr(douyin.urllib.request, "urlopen", lambda *a, **k: pytest.fail("must not fetch"))
    with pytest.raises(ReachError) as err:
        douyin._video_id("https://example.com/abc", 5)
    assert err.value.code == "BAD_INPUT"


def test_days_and_comment_limit_are_validated():
    ch = douyin.DouyinChannel()
    for action, params in (("search", {"days": 3}), ("comments", {"limit": 51})):
        with pytest.raises(ReachError):
            ch.validate_params(action, params)
    ch.validate_params("search", {"days": 180})


def test_login_returns_the_qr_image_then_completes(cli):
    answers, calls = cli
    answers["auth status"] = _ok({"logged_in": False})
    answers["auth login"] = lambda argv: (
        json.dumps({"ok": False, "error": {"code": "AUTH_NO_PENDING", "message": "no pending login"}})
        if argv[3] == "--complete" else _ok({"status": "pending", "qr_image_path": "/tmp/qr.png", "expires_at": "soon"}))
    first = douyin.DouyinChannel().sync_login()
    assert first["logged_in"] is False and first["qr_image"] == "/tmp/qr.png"
    assert [c[2] for c in calls if c[0] == "auth" and c[1] == "login"] == ["--complete", "--begin"]

    answers["auth status"] = _ok({"logged_in": True})
    assert douyin.DouyinChannel().sync_login() == {"logged_in": True}


def test_pending_qr_file_is_not_a_login_but_a_token_is():
    auth = sessions.session_dir("douyin-open-cli") / "auth"
    auth.mkdir()
    (auth / "a.json").write_text(json.dumps({"device_code": "x", "user_info": {}}), encoding="utf-8")
    assert sessions.has_login_state("douyin-open-cli") is False
    (auth / "a.json").write_text(json.dumps({"access_token": "t"}), encoding="utf-8")
    assert sessions.has_login_state("douyin-open-cli") is True


def test_login_stays_inside_the_session_directory():
    env = sessions.session_env("douyin-open-cli")
    assert env["DOUYIN_OPEN_CLI_AUTH_DIR"].startswith(env["HOME"])


def test_registered_as_default_and_handles_douyin_links():
    ch = get_channel("douyin")
    assert ch.level == "default" and ch.tools == ("douyin-open-cli",)
    assert ch.can_handle("https://v.douyin.com/abc/") and not ch.can_handle("https://example.com")


def _release(binary=b"#!/bin/sh\necho douyin-open-cli version 1.0.8\n"):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        info = tarfile.TarInfo("douyin-open-cli")
        info.size = len(binary)
        tf.addfile(info, io.BytesIO(binary))
    return buf.getvalue()


@pytest.fixture
def release(monkeypatch):
    monkeypatch.setattr(tools.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(tools.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(tools, "_WIN", False)
    archive = _release()
    files = {"douyin-open-cli-1.0.8-darwin-arm64.tar.gz": archive,
             "SHA256SUMS-1.0.8": f"{hashlib.sha256(archive).hexdigest()}  douyin-open-cli-1.0.8-darwin-arm64.tar.gz\n".encode()}
    monkeypatch.setattr(tools, "_download", lambda url, dest, timeout=600: dest.write_bytes(files[url.rsplit("/", 1)[1]]))
    return files


def test_install_places_only_the_checked_binary_in_our_tools_folder(release):
    tool = tools.TOOLS["douyin-open-cli"]
    tools._install_douyin(tool)
    exe = tools.tool_dir("douyin-open-cli") / "bin" / "douyin-open-cli"
    assert exe.read_bytes().startswith(b"#!/bin/sh")
    assert os.name == "nt" or exe.stat().st_mode & 0o111  # Windows has no executable bit
    assert sorted(p.name for p in exe.parent.iterdir()) == ["douyin-open-cli"]  # no self-update receipt


def test_install_rejects_a_checksum_mismatch(release):
    release["douyin-open-cli-1.0.8-darwin-arm64.tar.gz"] = _release(b"tampered")
    with pytest.raises(ReachError) as err:
        tools._install_douyin(tools.TOOLS["douyin-open-cli"])
    assert "checksum" in err.value.message
    assert not (tools.tool_dir("douyin-open-cli") / "bin" / "douyin-open-cli").exists()
