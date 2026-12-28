"""Regression tests for CDP WebSocket frame reassembly."""

from __future__ import annotations

import base64
import hashlib
import socket
import struct
import threading

from agent_reach.runtime import cdp


def _ws_frame(payload: bytes, *, fin: bool = True, opcode: int = 0x1) -> bytes:
    """Build an unmasked RFC 6455 server-to-client WebSocket frame."""
    first = (0x80 if fin else 0x00) | (opcode & 0x0F)
    n = len(payload)
    if n < 126:
        header = bytes([first, n])
    elif n < 65536:
        header = bytes([first, 126]) + struct.pack(">H", n)
    else:
        header = bytes([first, 127]) + struct.pack(">Q", n)
    return header + payload


def _start_ws_server(frames: list[bytes]) -> tuple[int, threading.Thread]:
    """Serve one RFC 6455 handshake on 127.0.0.1 and reply with *frames*."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def _serve() -> None:
        try:
            srv.settimeout(5)
            conn, _ = srv.accept()
            with conn:
                conn.settimeout(5)
                req = b""
                while b"\r\n\r\n" not in req:
                    chunk = conn.recv(4096)
                    if not chunk:
                        return
                    req += chunk
                ws_key = ""
                for line in req.decode("latin-1").split("\r\n"):
                    if line.lower().startswith("sec-websocket-key:"):
                        ws_key = line.split(":", 1)[1].strip()
                        break
                accept = base64.b64encode(
                    hashlib.sha1((ws_key + cdp._GUID).encode()).digest()
                ).decode()
                conn.sendall(
                    (
                        "HTTP/1.1 101 Switching Protocols\r\n"
                        "Upgrade: websocket\r\n"
                        "Connection: Upgrade\r\n"
                        f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
                    ).encode()
                )
                # Drain the client's CDP request frame before sending the reply.
                conn.recv(4096)
                for frame in frames:
                    try:
                        conn.sendall(frame)
                    except OSError:
                        return
        finally:
            srv.close()

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    return port, thread


def test_cdp_call_reassembles_fragmented_frames_and_interleaved_ping(monkeypatch):
    # Split a multi-byte UTF-8 sequence ("café" = b"caf\xc3\xa9") across continuation frames
    # with an interleaved RFC 6455 Ping control frame (opcode 0x9).
    frames = [
        _ws_frame(b'{"id": 1, "result": {"title": "caf\xc3', fin=False, opcode=0x1),
        _ws_frame(b"keepalive", fin=True, opcode=0x9),
        _ws_frame(b'\xa9", "product": ', fin=False, opcode=0x0),
        _ws_frame(b'"Chrome"}}', fin=True, opcode=0x0),
    ]
    port, thread = _start_ws_server(frames)
    monkeypatch.setattr(cdp, "CDP_URL", f"http://127.0.0.1:{port}")
    monkeypatch.setattr(
        cdp,
        "_json",
        lambda path: {"webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/browser/test"},
    )

    result = cdp.call("Browser.getVersion")
    thread.join(timeout=5)

    assert result == {"title": "café", "product": "Chrome"}


def test_cdp_call_handles_unfragmented_frame(monkeypatch):
    frames = [_ws_frame(b'{"id": 1, "result": {"product": "Chrome"}}', fin=True, opcode=0x1)]
    port, thread = _start_ws_server(frames)
    monkeypatch.setattr(cdp, "CDP_URL", f"http://127.0.0.1:{port}")
    monkeypatch.setattr(
        cdp,
        "_json",
        lambda path: {"webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/browser/test"},
    )

    result = cdp.call("Browser.getVersion")
    thread.join(timeout=5)

    assert result == {"product": "Chrome"}


def test_cdp_call_returns_none_on_stray_continuation_frame(monkeypatch):
    frames = [_ws_frame(b'{"id": 1, "result": {}}', fin=True, opcode=0x0)]
    port, thread = _start_ws_server(frames)
    monkeypatch.setattr(cdp, "CDP_URL", f"http://127.0.0.1:{port}")
    monkeypatch.setattr(
        cdp,
        "_json",
        lambda path: {"webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/browser/test"},
    )

    result = cdp.call("Browser.getVersion")
    thread.join(timeout=5)

    assert result is None
