"""Exercise Bilibili pagination through the CLI without contacting the site."""

import json
from unittest.mock import Mock

import pytest

from agent_reach.channels import bilibili
from agent_reach.runtime import cli


@pytest.mark.parametrize("options, limit, page_args", [
    ([], 5, []),
    (["--limit", "2"], 2, []),
    (["--page", "1"], 5, []),
    (["--page", "2"], 5, ["--page", "2"]),
    (["--page", "3", "--limit", "2"], 2, ["--page", "3"]),
])
def test_search_passes_page_and_limit_to_bili_cli(monkeypatch, capsys, options, limit, page_args):
    # Return an extra result to check that the limit still applies within the page.
    videos = [{"title": str(i)} for i in range(limit + 1)]
    command = Mock(return_value=json.dumps({"ok": True, "data": videos}))
    monkeypatch.setattr(bilibili, "run_cmd", command)

    assert cli.main(["bilibili", "search", "AI video", *options]) == 0
    items = json.loads(capsys.readouterr().out)["items"]
    assert [item["title"] for item in items] == [str(i) for i in range(limit)]
    command.assert_called_once()
    assert command.call_args.args[0] == [
        "bili", "search", "AI video", "--type", "video", "-n", str(limit), *page_args, "--json",
    ]


def test_search_empty_page_does_not_retry_first_page(monkeypatch, capsys):
    command = Mock(return_value='{"ok": true, "data": []}')
    monkeypatch.setattr(bilibili, "run_cmd", command)

    assert cli.main(["bilibili", "search", "AI video", "--page", "99"]) == 0
    assert json.loads(capsys.readouterr().out)["items"] == []
    command.assert_called_once()


@pytest.mark.parametrize("page", ["0", "-1", "1.5", "abc"])
def test_search_rejects_invalid_page_before_calling_backend(monkeypatch, capsys, page):
    command = Mock()
    monkeypatch.setattr(bilibili, "run_cmd", command)

    assert cli.main(["bilibili", "search", "AI video", "--page", page]) == 1
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["code"] == "BAD_INPUT"
    assert error["message"].startswith("page must be")
    command.assert_not_called()
