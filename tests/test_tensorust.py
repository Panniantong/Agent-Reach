"""Offline checks of the public samples channel through the unified dispatcher."""

from unittest.mock import Mock, patch

import pytest

from agent_reach.channels import get_channel
from agent_reach.runtime.dispatch import run_action


def invoke(action, **kwargs):
    channel = get_channel("tensorust")
    assert channel is not None
    return run_action(channel, action, kwargs)


def feed(product, **fields):
    rows = [
        {
            "sample_id": "sample", "id": str(i), "title": "Example", "product": product,
            "url": "https://example.org/item", "published_at": None,
            "description": "Public sample", **fields,
        }
        for i in range(2)
    ]
    return {
        "items": rows,
        "sample_status": {"id": "sample", "product": product, "item_count": 2, "cap_reached": False},
    }


def test_public_jobs_respect_limit_and_keep_sample_count():
    response = Mock(status_code=200)
    response.json.return_value = feed("linkedin-jobs", employer="Example", salary=None)
    with patch("requests.Session.get", return_value=response) as get:
        result = invoke("jobs", query="C++ & data", location="Boston", limit=1)
    assert result["ok"] and result["backend"] == "tensorust"
    assert len(result["items"]) == 1
    row = result["items"][0]
    assert row["author"] == "Example" and row["raw"]["salary"] is None
    assert row["raw"]["sample_status"]["item_count"] == 2
    get.assert_called_once()
    assert get.call_args.args == ("https://tools.tensorust.com/research-feeds/linkedin-jobs",)
    assert get.call_args.kwargs["params"] == {
        "format": "json", "channel": "agentreach", "keywords": "C++ & data", "location": "Boston",
    }
    assert not get.call_args.kwargs["allow_redirects"]


def test_post_counts_and_handle():
    response = Mock(status_code=200)
    response.json.return_value = feed("instagram-posts", profile="example", likes=None, comments=0)
    with patch("requests.Session.get", return_value=response) as get:
        result = invoke("posts", target="@example")
    assert result["ok"]
    assert get.call_args.kwargs["params"]["target"] == "example"
    row = result["items"][0]
    assert row["author"] == "example"
    assert row["raw"]["likes"] is None and row["raw"]["comments"] == 0


@pytest.mark.parametrize("action,params", [
    ("posts", {"target": "https://example.org/"}),
    ("jobs", {"query": "x" * 101, "location": "Boston"}),
    ("jobs", {"query": "Data"}),
])
def test_invalid_inputs_never_fetch(action, params):
    with patch("requests.Session.get") as get:
        assert invoke(action, **params)["error"]["code"] == "BAD_INPUT"
        get.assert_not_called()


@pytest.mark.parametrize("status,expected", [(429, "RATE_LIMITED"), (503, "UPSTREAM_BROKEN"),
                                              (302, "UPSTREAM_BROKEN"), (400, "BAD_INPUT")])
def test_single_request_on_failure(status, expected):
    with patch("requests.Session.get", return_value=Mock(status_code=status)) as get:
        assert invoke("posts", target="example")["error"]["code"] == expected
        get.assert_called_once()


def test_unrelated_links_are_not_routed_to_tensorust():
    channel = get_channel("tensorust")
    assert channel is not None
    for url in ("https://www.linkedin.com/jobs/view/123", "https://instagram.com/example/"):
        assert not channel.can_handle(url)
