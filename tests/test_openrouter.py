"""Offline YouTube transcription through the real CLI, multipart encoder and HTTP client."""

import getpass
import gzip
import http.client
import io
import json
import os
import select
import socket
import sys
import time
import traceback
import tracemalloc
import warnings
from concurrent.futures import ThreadPoolExecutor
from email.parser import BytesParser
from pathlib import Path
from threading import Event

import pytest
import urllib3.connection

from agent_reach import transcribe as tr
from agent_reach.config import Config
from agent_reach.runtime import cli, dispatch, state

KEY = "sk-or-v1-" + "0123456789abcdef" * 4
COMMAND = ["youtube", "transcribe", "jNQXAC9IVRw", "--provider", "openrouter"]
CONFIGURE = ["configure", "openrouter-key"]


@pytest.fixture
def wire(monkeypatch):
    """Replace only the socket, including for unexpected redirects. Never contact a proxy."""
    class Socket:
        status = 200
        replies = [b'{"text":"hello","usage":{"seconds":1}}']
        content_length = None
        response_headers = {}
        fail_after = None
        client = None
        requests = []
        responses = []
        largest_write = total = 0

        def connect(self, conn):
            assert not self.requests or self.replies, "unexpected retry or redirect"
            self.requests.append((conn.host, conn.timeout, bytearray()))
            conn.sock = self.client or self
            conn.sock.settimeout(conn.timeout)
            conn.is_verified = True

        def sendall(self, block):
            self.largest_write = max(self.largest_write, len(block))
            self.total += len(block)
            if self.total < 4096:
                self.requests[-1][2].extend(block)
            if self.fail_after is not None and self.total >= self.fail_after:
                raise BrokenPipeError()

        def makefile(self, mode):
            body = self.replies.pop(0)
            status = self.statuses.pop(0) if getattr(self, "statuses", None) else self.status
            length = len(body) if self.content_length is None else self.content_length
            raw = io.BytesIO((
                f"HTTP/1.1 {status} {KEY}\r\nLocation: https://example.org/{KEY}\r\n"
                + "".join(f"{name}: {value}\r\n" for name, value in self.response_headers.items())
                + f"Content-Length: {length}\r\n\r\n"
            ).encode() + body)
            self.responses.append(raw)
            return raw

        def close(self):
            pass

        def settimeout(self, timeout):
            self.timeout = timeout

    sock = Socket()
    monkeypatch.setattr(http.client.HTTPSConnection, "connect", lambda conn: sock.connect(conn))
    monkeypatch.setattr(urllib3.connection.HTTPSConnection, "connect", lambda conn: sock.connect(conn))
    monkeypatch.setattr(http.client.HTTPConnection, "connect", lambda _: pytest.fail("plaintext HTTP"))
    monkeypatch.setattr(tr.requests, "post", lambda *a, **k: pytest.fail("unexpected provider"))
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    return sock


@pytest.fixture
def media(monkeypatch):
    work = []

    def download(url, folder):
        assert url == "https://www.youtube.com/watch?v=jNQXAC9IVRw"
        assert folder.parent == state.root() and state.owned_path(folder)
        work.append(folder)
        path = folder / "source.m4a"
        path.write_bytes(b"audio")
        return path

    monkeypatch.setattr(tr, "download_audio", download)
    monkeypatch.setattr(tr, "_probe_audio_duration", lambda _: 10)
    monkeypatch.setattr(tr, "compress_audio", lambda src, folder: src)
    return work


def run_cli(capsys, argv=COMMAND):
    status = cli.main(argv)
    captured = capsys.readouterr()
    assert KEY not in captured.out + captured.err + json.dumps(state.load())
    payload = json.loads(captured.out)
    assert status == (0 if payload["ok"] else 1)
    return payload


def test_openrouter_request_and_response(wire, media, capsys):
    result = run_cli(capsys)
    assert result["ok"] and result["items"][0]["text"] == "hello"
    assert result["backend"] == "whisper"
    (host, timeout, request), = wire.requests
    assert host == "openrouter.ai" and 0 < timeout <= 120
    line, message = bytes(request).split(b"\r\n", 1)
    body = message.split(b"\r\n\r\n", 1)[1]
    assert line == b"POST /api/v1/audio/transcriptions HTTP/1.1"
    form = BytesParser().parsebytes(message)
    assert form["Authorization"] == f"Bearer {KEY}"
    assert form.get_content_type() == "multipart/form-data"
    assert form["Content-Length"] == str(len(body))
    assert "Transfer-Encoding" not in form and KEY.encode() not in body
    fields = {p.get_param("name", header="content-disposition"): p for p in form.get_payload()}
    assert set(fields) == {"model", "file", "response_format"}
    assert fields["model"].get_payload() == "openai/whisper-large-v3"
    assert fields["response_format"].get_payload() == "json"
    assert fields["file"].get_filename() == "audio.m4a"
    assert fields["file"].get_content_type() == "audio/mp4"
    assert fields["file"].get_payload(decode=True) == b"audio"
    assert wire.responses[0].closed and not media[0].exists()


@pytest.mark.parametrize("interactive, args", [(True, []), (True, ["--stdin"]), (False, ["--stdin"])])
def test_configure_private_key(monkeypatch, capsys, interactive, args):
    stdin = io.StringIO("" if interactive else KEY + "\r\n")
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(stdin, "isatty", lambda: interactive)
    prompts = []
    monkeypatch.setattr(getpass, "getpass", lambda prompt: prompts.append(prompt) or KEY)
    assert run_cli(capsys, CONFIGURE + args)["result"] == {"key": "openrouter-key", "saved": True}
    assert prompts == (["openrouter-key: "] if interactive else [])
    assert Config(read_only=True).get("openrouter_api_key") == KEY
    assert state.owned_path(Config.CONFIG_FILE)
    if os.name != "nt":
        assert Config.CONFIG_FILE.stat().st_mode & 0o777 == 0o600
        assert Config.CONFIG_DIR.stat().st_mode & 0o777 == 0o700


@pytest.mark.parametrize("args, value", [
    ([], KEY), ([KEY], ""), ([KEY, "--stdin"], KEY), ([KEY, "extra"], ""),
    (["--stdin=" + KEY], ""), (["--stdin"], ""), (["--stdin"], "   "),
    (["--stdin"], KEY + "\nsecond"), (["--stdin"], KEY + "x" * 500),
    (["--stdin"], "wrong-key"), (["--stdin"], KEY + "\x00"),
], ids=["implicit", "argv", "both", "extra", "flag", "empty", "spaces", "two", "long", "bad", "nul"])
def test_invalid_input_never_prompts_echoes_or_writes(monkeypatch, capsys, args, value):
    monkeypatch.setattr(sys, "stdin", io.StringIO(value))
    monkeypatch.setattr(getpass, "getpass", lambda _: pytest.fail("unexpected prompt"))
    assert run_cli(capsys, CONFIGURE + args)["error"]["code"] == "BAD_INPUT"
    assert not Config.CONFIG_FILE.exists()


def test_no_echo_fallback(monkeypatch, capsys):
    def fallback(prompt):
        warnings.warn("cannot hide input", getpass.GetPassWarning)
        pytest.fail("must stop before echoed input")

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(getpass, "getpass", fallback)
    assert run_cli(capsys, CONFIGURE)["error"]["code"] == "BAD_INPUT"
    assert not Config.CONFIG_FILE.exists()


@pytest.mark.parametrize("symlink", [True, False])
def test_unsafe_config_is_preserved_and_private(monkeypatch, capsys, tmp_path, symlink):
    Config.CONFIG_DIR.mkdir(exist_ok=True)
    target = tmp_path / "victim" if symlink else Config.CONFIG_FILE
    content = f"openrouter_api_key: [{KEY}"
    target.write_text(content, encoding="utf-8")
    if symlink:
        try:
            Config.CONFIG_FILE.symlink_to(target)
        except OSError:
            pytest.skip("symlinks unavailable")
    monkeypatch.setattr(sys, "stdin", io.StringIO(KEY))
    assert run_cli(capsys, [*CONFIGURE, "--stdin"])["error"]["code"] == "NEED_SETUP"
    assert run_cli(capsys)["error"]["code"] == "NEED_SETUP"
    assert target.read_text(encoding="utf-8") == content
    assert Config.CONFIG_FILE.is_symlink() == symlink


@pytest.mark.parametrize("provider", ["auto", "groq", "openai", "openrouter", "bad", " "])
def test_selection_fails_before_download(provider, monkeypatch, wire, media, capsys):
    if provider == "openrouter":
        monkeypatch.delenv("OPENROUTER_API_KEY")
        monkeypatch.setenv("GROQ_API_KEY", "gsk_other")
    result = run_cli(capsys, [*COMMAND[:-1], provider])
    assert result["error"]["code"] == ("BAD_INPUT" if provider in ("bad", " ") else "NEED_SETUP")
    assert not media and not wire.requests
    if provider == "openrouter":
        assert "configure openrouter-key" in result["error"]["hint"]
        Config().set("openrouter_api_key", KEY)
        assert run_cli(capsys)["ok"]  # no backend pause after missing credentials


def test_malformed_openrouter_key_is_not_reported_as_missing(monkeypatch, wire, media, capsys):
    monkeypatch.setenv("OPENROUTER_API_KEY", "Bearer sk-or-v1-bad")
    result = run_cli(capsys)
    assert result["error"]["code"] == "NEED_SETUP"
    assert "malformed" in result["error"]["message"]
    assert "missing" not in result["error"]["message"]


@pytest.mark.parametrize("provider", [None, "auto", "groq", "openai"])
def test_openrouter_never_enters_legacy_routes(monkeypatch, provider, wire, media, capsys):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_other")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-other")
    calls = []

    def post(url, **kwargs):
        calls.append(url)
        assert kwargs["data"]["response_format"] == "text"
        return type("Response", (), {"ok": False, "status_code": 500, "text": ""})()

    monkeypatch.setattr(tr.requests, "post", post)
    args = COMMAND[:3] if provider is None else [*COMMAND[:-1], provider]
    assert not run_cli(capsys, args)["ok"]
    expected = "openai" if provider == "openai" else "groq"
    assert calls == [tr.PROVIDERS[expected]["endpoint"]] and not wire.requests


def test_streamed_exact_budget_and_overflow(tmp_path, wire):
    path = tmp_path / "large.m4a"
    assert tr.SIZE_LIMIT_BYTES == 24 * 1024 * 1024
    with path.open("wb") as f:
        f.truncate(tr.OPENROUTER_AUDIO_BYTES)
    owned_tracer = not tracemalloc.is_tracing()
    if owned_tracer:
        tracemalloc.start()
    baseline = tracemalloc.get_traced_memory()[0]
    tracemalloc.reset_peak()
    try:
        assert tr.transcribe_chunk(path, "openrouter") == "hello"
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        if owned_tracer:
            tracemalloc.stop()
    assert peak - baseline < 4 * 1024 * 1024
    assert wire.largest_write <= 64 * 1024
    assert tr.OPENROUTER_AUDIO_BYTES < wire.total < 25_000_000
    with path.open("ab") as f:
        f.write(b"x")
    with pytest.raises(tr.TranscribeError, match="limit"):
        tr.transcribe_chunk(path, "openrouter")
    assert len(wire.requests) == 1


@pytest.mark.parametrize("bad_last", [False, True])
def test_check_all_chunks_before_upload_and_join_in_order(monkeypatch, wire, media, capsys, bad_last):
    monkeypatch.setattr(tr, "OPENROUTER_AUDIO_BYTES", 4)

    def split(src, folder):
        chunks = [folder / f"chunk_{i:03}.m4a" for i in range(2)]
        chunks[0].write_bytes(b"head")
        chunks[1].write_bytes(b"large" if bad_last else b"tail")
        return chunks

    monkeypatch.setattr(tr, "chunk_audio", split)
    wire.replies = [b'{"text":" first "}', b'{"text":"second " }']
    result = run_cli(capsys)
    if bad_last:
        assert not wire.requests and result["error"]["code"] == "BAD_INPUT"
    else:
        assert result["items"][0]["text"] == "first\nsecond"
        assert b"head" in wire.requests[0][2] and b"tail" in wire.requests[1][2]
    assert not media[0].exists()


@pytest.mark.parametrize(("status", "code"), [
    (400, "BAD_INPUT"), (401, "NEED_SETUP"), (402, "NEED_SETUP"), (403, "NEED_SETUP"),
    (408, "TIMEOUT"), (413, "BAD_INPUT"), (415, "BAD_INPUT"), (429, "RATE_LIMITED"),
    (500, "UPSTREAM_BROKEN"), (503, "UPSTREAM_BROKEN"), (504, "TIMEOUT"),
    (302, "UPSTREAM_BROKEN"), (307, "UPSTREAM_BROKEN"), (308, "UPSTREAM_BROKEN"),
])
def test_http_errors_do_not_leak_redirect_retry_or_fall_back(status, code, monkeypatch, wire, media, capsys):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_other")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-other")
    wire.status, wire.replies = status, [KEY.encode()]
    result = run_cli(capsys)
    assert result["error"]["code"] == code and result["error"]["hint"]
    assert str(status) in result["error"]["message"]
    if status == 413:
        assert "24,000,000 bytes / 24 MB" in result["error"]["hint"]
    assert len(wire.requests) == 1 and wire.responses[0].closed
    assert not media[0].exists()


@pytest.mark.parametrize("body", [
    b"invalid " + KEY.encode(), b'{}', b'[]', b'{"text":null}', b'{"text":42}',
    b'{"text":[]}', b'{"text":" "}', json.dumps({"text": KEY}).encode(),
    b'{"text":"ok"}' + b" " * tr._MAX_RESPONSE_BYTES,
], ids=["json", "missing", "array", "null", "number", "list", "blank", "echo", "oversize"])
def test_malformed_responses(body, wire, media, capsys):
    wire.replies = [body]
    result = run_cli(capsys)
    assert result["error"]["code"] == "UPSTREAM_BROKEN" and not result["items"]
    assert "duplicate charges" in result["error"]["hint"]
    assert wire.responses[0].closed and not media[0].exists()


@pytest.mark.parametrize("declared", [0, tr._MAX_RESPONSE_BYTES + 1, 999, "bad"])
def test_invalid_content_length_is_rejected(declared, wire, media, capsys):
    wire.content_length = declared
    result = run_cli(capsys)
    assert result["error"]["code"] == "UPSTREAM_BROKEN"
    assert not media[0].exists()


@pytest.mark.parametrize("extra", [0, 1])
def test_gzip_response_limit_applies_after_decoding(extra, wire, media, capsys):
    wire.response_headers = {"Content-Encoding": "gzip"}
    wire.replies = [gzip.compress(b'{"text":"ok"}'.ljust(tr._MAX_RESPONSE_BYTES + extra))]
    result = run_cli(capsys)
    if extra:
        assert result["error"]["code"] == "UPSTREAM_BROKEN"
    else:
        assert result["items"][0]["text"] == "ok"
    assert wire.responses[0].closed


def test_media_children_do_not_receive_provider_credentials(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    monkeypatch.setenv("openrouter_api_key", KEY)
    observed = {}

    def fake_run(cmd, **kwargs):
        observed["env"] = kwargs["env"]
        return type("Process", (), {"returncode": 1, "stderr": KEY, "stdout": ""})()

    monkeypatch.setattr(tr.subprocess, "run", fake_run)
    with pytest.raises(tr.TranscribeError) as caught:
        tr._run(["ffmpeg", "input"], timeout=1)
    assert KEY not in str(caught.value)
    assert all(name not in {key.upper() for key in observed["env"]} for name in (
        "GROQ_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY"))


def test_openrouter_rate_limit_does_not_pause_other_youtube_actions(monkeypatch, wire, media, capsys):
    wire.status, wire.replies = 429, [b"rate limited"]
    result = run_cli(capsys)
    assert result["error"]["code"] == "RATE_LIMITED"
    from agent_reach.channels.youtube import YouTubeChannel
    monkeypatch.setattr(YouTubeChannel, "_ytdlp_read",
                        lambda self, **kwargs: [{"title": "local"}])
    assert run_cli(capsys, ["youtube", "read", "jNQXAC9IVRw"])["ok"]
    assert not state.load().get("cooldowns")


@pytest.mark.parametrize("retry_after, expected", [
    ("123", 123), ("86400", dispatch.RATE_LIMIT_SECONDS),
    ("nonsense", dispatch.PROVIDER_RATE_LIMIT_SECONDS), (None, dispatch.PROVIDER_RATE_LIMIT_SECONDS),
    ("0", dispatch.PROVIDER_RATE_LIMIT_SECONDS), ("1_2", dispatch.PROVIDER_RATE_LIMIT_SECONDS),
])
def test_openrouter_rate_limit_is_provider_scoped(wire, media, capsys, retry_after, expected):
    wire.status = 429
    wire.response_headers = {} if retry_after is None else {"Retry-After": retry_after}
    result = run_cli(capsys)
    assert result["error"]["code"] == "RATE_LIMITED"
    assert f"{expected} seconds" in result["error"]["hint"]
    saved = state.load()["backend_health"]["youtube"]["transcribe"]["whisper:openrouter"]
    assert saved["pause_seconds"] == expected
    assert not state.load().get("cooldowns")
    paused = run_cli(capsys)
    assert paused["meta"]["attempts"][0]["skipped"] and len(wire.requests) == 1
    assert "openrouter" in paused["error"]["message"] and "channel" not in paused["error"]["hint"]


def test_openrouter_need_setup_does_not_pause(monkeypatch, wire, media, capsys):
    wire.status = 401
    assert run_cli(capsys)["error"]["code"] == "NEED_SETUP"
    assert not state.load().get("backend_health", {}).get("youtube", {}).get("transcribe", {})


@pytest.mark.parametrize("error, code", [(TimeoutError, "TIMEOUT"), (OSError, "UPSTREAM_BROKEN")])
def test_network_exceptions_are_private(error, code, monkeypatch, wire, media, capsys):
    def fail(_):
        raise error(KEY)

    monkeypatch.setattr(wire, "sendall", fail)
    result = run_cli(capsys)
    assert result["error"]["code"] == code and len(wire.requests) == 1
    assert not media[0].exists()
    with pytest.raises(tr.TranscribeError) as caught:
        tr.transcribe(__file__, provider="openrouter")
    assert KEY not in "".join(traceback.format_exception(caught.value))


def test_blank_chunk_between_good_chunks_is_joined(wire, media, capsys, monkeypatch):
    monkeypatch.setattr(tr, "OPENROUTER_AUDIO_BYTES", 4)

    def split(src, folder):
        chunks = [folder / f"chunk_{i:03}.m4a" for i in range(3)]
        for chunk in chunks:
            chunk.write_bytes(b"aa")
        return chunks

    monkeypatch.setattr(tr, "chunk_audio", split)
    wire.replies = [b'{"text":"first"}', b'{"text":"  "}', b'{"text":"third"}']
    result = run_cli(capsys)
    assert result["ok"] and result["items"][0]["text"] == "first\nthird"
    assert len(wire.requests) == 3


def test_all_blank_openrouter_chunks_fail_after_uploading_all(wire, media, capsys, monkeypatch):
    monkeypatch.setattr(tr, "OPENROUTER_AUDIO_BYTES", 4)

    def split(src, folder):
        chunks = [folder / f"chunk_{i:03}.m4a" for i in range(2)]
        for chunk in chunks:
            chunk.write_bytes(b"aa")
        return chunks

    monkeypatch.setattr(tr, "chunk_audio", split)
    wire.replies = [b'{"text":""}', b'{"text":" \t"}']
    result = run_cli(capsys)
    assert result["error"]["code"] == "UPSTREAM_BROKEN"
    assert "charged" in result["error"]["hint"]
    assert not result["items"]
    assert len(wire.requests) == 2


def test_late_openrouter_rate_limit_warns_about_earlier_parts(wire, media, capsys, monkeypatch):
    monkeypatch.setattr(tr, "OPENROUTER_AUDIO_BYTES", 4)

    def split(src, folder):
        chunks = [folder / "chunk_000.m4a", folder / "chunk_001.m4a"]
        for chunk in chunks:
            chunk.write_bytes(b"aa")
        return chunks

    monkeypatch.setattr(tr, "chunk_audio", split)
    wire.statuses = [200, 429]
    wire.response_headers = {"Retry-After": "120"}
    wire.replies = [b'{"text":"first"}', b"rate limited"]
    result = run_cli(capsys)
    assert result["error"]["code"] == "RATE_LIMITED"
    assert not result["items"]
    assert "part 2 of 2" in result["error"]["hint"]
    assert "earlier parts may have been charged" in result["error"]["hint"].lower()
    assert "120 seconds" in result["error"]["hint"]


def test_error_null_is_a_success(wire, media, capsys):
    wire.replies = [b'{"text":"hello", "error":null}']
    assert run_cli(capsys)["items"][0]["text"] == "hello"


@pytest.mark.parametrize("status", [301, 303, 422])
def test_redirect_and_unprocessable_statuses_are_reported(status, wire, media, capsys):
    wire.status = status
    result = run_cli(capsys)
    assert str(status) in result["error"]["message"]
    assert result["error"]["code"] == ("BAD_INPUT" if status == 422 else "UPSTREAM_BROKEN")
    assert len(wire.requests) == 1


@pytest.mark.parametrize("status", [401, 402, 413])
def test_early_http_response_survives_broken_upload(status, wire, media, capsys):
    wire.status = status
    wire.fail_after = 1
    result = run_cli(capsys)
    expected = "BAD_INPUT" if status == 413 else "NEED_SETUP"
    assert result["error"]["code"] == expected
    assert str(status) in result["error"]["message"]


def test_openrouter_user_agent_and_netrc_cannot_replace_key(monkeypatch, wire, media, capsys):
    from agent_reach.runtime.run import _USER_AGENT

    (Path.home() / ".netrc").write_text("machine openrouter.ai login hostile password wrong\n")
    result = run_cli(capsys)
    assert result["ok"]
    request = bytes(wire.requests[0][2])
    assert f"User-Agent: {_USER_AGENT}".encode() in request
    assert f"Authorization: Bearer {KEY}".encode() in request
    assert b"hostile" not in request and b"wrong" not in request


@pytest.fixture
def peer(monkeypatch, wire):
    client, server = socket.socketpair()
    with client, server:
        try:
            client.sendall(b"")
        except PermissionError:
            # Some offline sandboxes disable sendto even on a local socket pair.
            def write_pair(sock, data):
                assert sock in (client, server)
                while data:
                    if not select.select([], [sock], [], sock.gettimeout())[1]:
                        raise TimeoutError
                    data = data[os.write(sock.fileno(), data):]

            monkeypatch.setattr(socket.socket, "sendall", write_pair)
        wire.client = client
        server.settimeout(1)
        yield server


def test_dripped_reply_is_bounded_by_timeout(peer, media, capsys):
    returned = Event()

    def drip():
        with peer.makefile("rb") as request:
            request.readline()
            headers = http.client.parse_headers(request)
            length = int(headers["Content-Length"])
            assert len(request.read(length)) == length
        peer.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 60\r\n\r\n")
        for count, byte in enumerate(b'{"text":"hello"}'.ljust(60), 1):
            peer.sendall(bytes([byte]))
            if returned.wait(0.015):
                break
        return count

    with ThreadPoolExecutor(1) as pool:
        sent = pool.submit(drip)
        started = time.monotonic()
        result = run_cli(capsys, [*COMMAND, "--timeout", "0.4"])
        elapsed = time.monotonic() - started
        returned.set()
        assert 1 < sent.result() < 60
    assert result["error"]["code"] == "TIMEOUT"
    assert elapsed < 2
    assert not media[0].exists()


def test_slow_upload_stops_after_timeout(peer, media, capsys, monkeypatch):
    size = 4 * 1024 * 1024

    def large_audio(src, folder):
        os.truncate(src, size)
        return src

    def drain():
        received = 0
        while received < size and (block := peer.recv(32 * 1024)):
            received += len(block)
            time.sleep(0.005)
        return received

    monkeypatch.setattr(tr, "compress_audio", large_audio)
    with ThreadPoolExecutor(1) as pool:
        received = pool.submit(drain)
        result = run_cli(capsys, [*COMMAND, "--timeout", "0.4"])
        assert result["error"]["code"] == "TIMEOUT"
        assert not media[0].exists()
        assert 32 * 1024 < received.result(timeout=0.5) < size
