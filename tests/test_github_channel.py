import json

import pytest

from agent_reach.channels.github import GitHubChannel, _repo_item
from agent_reach.runtime.result import BAD_INPUT, NOT_FOUND, ReachError


class RecordingGet:
    def __init__(self, payload):
        self.payload = payload
        self.paths = []

    def __call__(self, path, timeout, *args):
        self.paths.append(path)
        return json.dumps(self.payload).encode("utf-8")


def test_search_default_path_unchanged():
    get = RecordingGet({"items": []})
    GitHubChannel._search(get, "yt-dlp", 10, 5)
    assert get.paths == ["/search/repositories?q=yt-dlp&per_page=10"]


def test_search_forwards_sort_and_order():
    get = RecordingGet({"items": []})
    GitHubChannel._search(get, "yt-dlp", 10, 5, sort="stars", order="desc")
    assert "sort=stars" in get.paths[0]
    assert "order=desc" in get.paths[0]


def test_search_best_match_omits_sort_parameter():
    get = RecordingGet({"items": []})
    GitHubChannel._search(get, "yt-dlp", 10, 5, sort="best-match")
    assert "sort=" not in get.paths[0]
    assert "order=" not in get.paths[0]


def test_search_order_is_ignored_without_sort():
    get = RecordingGet({"items": []})
    GitHubChannel._search(get, "yt-dlp", 10, 5, order="asc")
    assert "order=" not in get.paths[0]


@pytest.mark.parametrize("sort", ["relevance", "", "STARS"])
def test_search_rejects_invalid_sort(sort):
    with pytest.raises(ReachError) as exc:
        GitHubChannel._search(RecordingGet({"items": []}), "q", 10, 5, sort=sort)
    assert exc.value.code == BAD_INPUT


def test_search_rejects_invalid_order():
    with pytest.raises(ReachError) as exc:
        GitHubChannel._search(RecordingGet({"items": []}), "q", 10, 5, sort="stars", order="up")
    assert exc.value.code == BAD_INPUT


@pytest.mark.parametrize("limit", [0, -1, 101])
def test_search_rejects_invalid_limit(limit):
    with pytest.raises(ReachError) as exc:
        GitHubChannel._search(RecordingGet({"items": []}), "q", limit, 5)
    assert exc.value.code == BAD_INPUT


def test_search_does_not_paginate():
    get = RecordingGet({"items": []})
    GitHubChannel._search(get, "yt-dlp", 10, 5, sort="stars")
    assert len(get.paths) == 1
    assert "page=" not in get.paths[0].replace("per_page=", "")


def test_repo_item_exposes_fork_and_parent():
    item = _repo_item({
        "full_name": "fork/child",
        "fork": True,
        "parent": {
            "full_name": "up/stream",
            "stargazers_count": 123,
            "html_url": "https://github.com/up/stream",
        },
    })
    assert item["raw"]["fork"] is True
    assert item["raw"]["parent"]["full_name"] == "up/stream"
    assert item["raw"]["parent"]["stargazers_count"] == 123


def test_repo_item_defaults_parent_to_null():
    item = _repo_item({"full_name": "plain/repo"})
    assert item["raw"]["fork"] is False
    assert item["raw"]["parent"] is None


def test_read_repo_populates_parent():
    def get(path, timeout, *args):
        if path == "/repos/fork/child":
            return json.dumps({
                "full_name": "fork/child",
                "fork": True,
                "parent": {
                    "full_name": "up/stream",
                    "stargazers_count": 9,
                    "html_url": "https://github.com/up/stream",
                },
            }).encode("utf-8")
        raise ReachError(NOT_FOUND, "missing")

    items = GitHubChannel._read(get, "fork/child", 5)
    assert items[0]["raw"]["fork"] is True
    assert items[0]["raw"]["parent"]["full_name"] == "up/stream"
