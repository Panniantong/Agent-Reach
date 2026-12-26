"""Tests for OpenCLI result unwrapping in ``agent_reach.backends.opencli``."""

import pytest

from agent_reach.backends.opencli import opencli_items


def test_opencli_items_unwraps_single_object_envelope():
    payload = {
        "ok": True,
        "data": {
            "title": "Senior Engineer",
            "url": "https://example.test/job/1",
            "author": "Acme",
            "description": "Build systems",
        },
    }
    items = opencli_items(payload)
    assert len(items) == 1
    assert items[0]["title"] == "Senior Engineer"
    assert items[0]["url"] == "https://example.test/job/1"
    assert items[0]["author"] == "Acme"
    assert items[0]["text"] == "Build systems"
    assert items[0]["raw"] == payload["data"]


@pytest.mark.parametrize(
    "payload",
    [
        {"ok": True, "data": None},
        {"ok": True, "data": {}},
        {"ok": True, "data": []},
        {"ok": True, "items": None},
        {"ok": True, "items": {}},
        {"ok": True, "items": []},
        {},
    ],
)
def test_opencli_items_returns_empty_for_empty_or_null_envelopes(payload):
    assert opencli_items(payload) == []


def test_opencli_items_preserves_plain_single_row_dict():
    row = {"title": "Direct row", "url": "https://example.test/1"}
    items = opencli_items(row)
    assert len(items) == 1
    assert items[0]["title"] == "Direct row"
    assert items[0]["raw"] == row
