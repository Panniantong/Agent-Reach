# -*- coding: utf-8 -*-
"""Tests for Content-Length validation in runtime.run.http_request."""

from __future__ import annotations

import http.client
from unittest.mock import MagicMock, patch

import pytest

from agent_reach.runtime.run import http_request


def _mock_response(body: bytes, content_length: str) -> MagicMock:
    resp = MagicMock()
    resp.__enter__.return_value = resp
    resp.read.return_value = body
    resp.headers = {"Content-Length": content_length}
    return resp


@pytest.mark.parametrize("header_value", ["\u00b2", "\u00b3", "\u00b9", "\u0669"])
def test_http_request_ignores_non_ascii_content_length(header_value: str):
    resp = _mock_response(b"hello", header_value)
    with patch("agent_reach.runtime.run.urllib.request.urlopen", return_value=resp):
        assert http_request("https://example.test/", timeout=5) == b"hello"


def test_http_request_still_rejects_short_ascii_content_length():
    resp = _mock_response(b"hello", "10")
    with patch("agent_reach.runtime.run.urllib.request.urlopen", return_value=resp):
        with pytest.raises(http.client.IncompleteRead):
            http_request("https://example.test/", timeout=5)


def test_http_request_returns_body_for_matching_ascii_content_length():
    resp = _mock_response(b"hello", "5")
    with patch("agent_reach.runtime.run.urllib.request.urlopen", return_value=resp):
        assert http_request("https://example.test/", timeout=5) == b"hello"
