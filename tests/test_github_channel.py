import json

from agent_reach.channels.github import GitHubChannel


def _comment(number: int) -> dict:
    return {
        "user": {"login": f"user-{number}"},
        "author_association": "CONTRIBUTOR",
        "created_at": f"2026-12-{number % 28 + 1:02d}T00:00:00Z",
        "body": f"comment {number}",
    }


def test_read_paginates_comments_and_reports_merged_pull_request():
    issue = {
        "title": "Example pull request",
        "html_url": "https://github.com/owner/repo/pull/1",
        "user": {"login": "author"},
        "created_at": "2026-12-01T00:00:00Z",
        "body": "Pull request body",
        "state": "closed",
        "state_reason": "completed",
        "closed_at": "2026-12-03T00:00:00Z",
        "comments": 101,
        "pull_request": {"merged_at": "2026-12-03T00:00:00Z"},
        "labels": [],
    }
    pages = {1: [_comment(n) for n in range(101, 1, -1)], 2: [_comment(1)]}
    requested = []

    def get(path: str, timeout: float) -> bytes:
        requested.append(path)
        if path == "/repos/owner/repo/issues/1":
            return json.dumps(issue).encode()
        page = int(path.rsplit("page=", 1)[1].split("&", 1)[0])
        return json.dumps(pages[page]).encode()

    item = GitHubChannel._read(get, "owner/repo/pull/1", 10)[0]

    assert requested == [
        "/repos/owner/repo/issues/1",
        "/repos/owner/repo/issues/1/comments?per_page=100&page=1&sort=created&direction=desc",
        "/repos/owner/repo/issues/1/comments?per_page=100&page=2&sort=created&direction=desc",
    ]
    assert "@user-101 (CONTRIBUTOR, 2026-12-18T00:00:00Z): comment 101" in item["text"]
    first_comment = "@user-1 (CONTRIBUTOR"
    last_comment = "@user-101 (CONTRIBUTOR"
    assert item["text"].index(first_comment) < item["text"].index(last_comment)
    assert item["raw"] == {
        "state": "merged",
        "labels": [],
        "comments": 101,
        "comments_returned": 101,
        "comments_truncated": False,
        "is_pull_request": True,
        "merged": True,
        "merged_at": "2026-12-03T00:00:00Z",
        "state_reason": "completed",
        "closed_at": "2026-12-03T00:00:00Z",
    }


def test_read_marks_comments_truncated_at_page_limit():
    issue = {
        "title": "Issue with many comments",
        "html_url": "https://github.com/owner/repo/issues/2",
        "user": {"login": "author"},
        "created_at": "2026-12-01T00:00:00Z",
        "body": "Issue body",
        "state": "open",
        "comments": 1001,
        "labels": [],
    }
    pages = {
        page_number: [
            _comment(number)
            for number in range(1001 - (page_number - 1) * 100, 901 - (page_number - 1) * 100, -1)
        ]
        for page_number in range(1, 11)
    }
    requested = []

    def get(path: str, timeout: float) -> bytes:
        requested.append(path)
        if path == "/repos/owner/repo/issues/2":
            return json.dumps(issue).encode()
        page_number = int(path.rsplit("page=", 1)[1].split("&", 1)[0])
        return json.dumps(pages[page_number]).encode()

    item = GitHubChannel._read(get, "owner/repo/issues/2", 10)[0]

    assert len(requested) == 1 + 10
    assert "page=10&sort=created&direction=desc" in requested[-1]
    assert item["raw"]["comments_returned"] == 1000
    assert item["raw"]["comments_truncated"] is True
    assert "Comments truncated: showing 1000 of 1001 comments." in item["text"]
    assert "@user-1001 (CONTRIBUTOR," in item["text"]
    assert "@user-1 (CONTRIBUTOR," not in item["text"]
