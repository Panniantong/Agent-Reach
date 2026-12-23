# -*- coding: utf-8 -*-
"""Optional read receipts: opt-in JSONL with citation fields and no content/secrets."""

import json
import re

import pytest

from agent_reach.channels.base import Action, Channel, Param
from agent_reach.channels.linkedin import LinkedInChannel
from agent_reach.channels.web import WebChannel
from agent_reach.config import Config
from agent_reach.runtime import receipts, state
from agent_reach.runtime.dispatch import run_action
from agent_reach.runtime.result import ReachError, make_item

TEXT = "Design data pipelines with Python and SQL. " * 20
JOB_URL = "https://www.linkedin.com/jobs/view/data-engineer-123"
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
KEYS = {"url", "channel", "action", "fetched_at", "auth", "backend"}


class ReceiptChannel(Channel):
    name = "receipt-test"
    description = "receipt test"
    level = "default"
    actions = (
        Action("read", "read", (Param("target", "t"),), (("test", "_read"),)),
        Action(
            "search",
            "search",
            (Param("query", "q"),),
            (("test", "_search"),),
        ),
    )

    def __init__(self, *, items=None, login_url="", error=None):
        self.items = items if items is not None else [
            make_item(title="A page", url="https://example.test/post", text="BODY")
        ]
        self.login_url = login_url
        self.error = error

    def can_handle(self, url):
        return False

    def _read(self, **kwargs):
        if self.error:
            raise self.error
        return self.items

    def _search(self, **kwargs):
        return [make_item(title="Result", url="https://example.test/search")]


def _lines(path):
    assert path.is_file()
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]


@pytest.fixture
def receipt_log(tmp_path, monkeypatch):
    path = tmp_path / "receipts.jsonl"
    monkeypatch.setenv("AGENT_REACH_RECEIPT_LOG", str(path))
    return path


def test_disabled_by_default_writes_no_receipt(monkeypatch, tmp_path):
    monkeypatch.delenv("AGENT_REACH_RECEIPT_LOG", raising=False)
    out = run_action(ReceiptChannel(), "read", {"target": "https://example.test/post"})
    assert out["ok"]
    assert not (tmp_path / "home" / ".agent-reach" / "read-receipts.jsonl").exists()


def test_env_path_appends_one_receipt_per_item_with_only_citation_fields(receipt_log):
    channel = ReceiptChannel(items=[
        make_item(title="One", url="https://example.test/one", text="first body",
                  raw={"cookie": "session=secret-cookie"}),
        make_item(title="Two", url="https://example.test/two", text="second body"),
    ])
    out = run_action(channel, "read", {"target": "https://example.test/one"})
    assert out["ok"]
    rows = _lines(receipt_log)
    assert len(rows) == 2
    for row in rows:
        assert set(row) == KEYS
        assert row["channel"] == "receipt-test"
        assert row["action"] == "read"
        assert row["backend"] == "test"
        assert row["auth"] == "public"
        assert ISO_RE.match(row["fetched_at"])
    assert [row["url"] for row in rows] == ["https://example.test/one", "https://example.test/two"]
    raw_log = receipt_log.read_text("utf-8")
    assert "first body" not in raw_log and "secret-cookie" not in raw_log


def test_login_channel_marks_auth_login_and_scrubs_url_secrets(receipt_log):
    channel = ReceiptChannel(
        login_url="https://example.test/login",
        items=[make_item(
            title="Private",
            url="https://user:secretpass@example.test/post?token=supersecret&xsec_token=xs-secret&ok=1#part",
            text="PRIVATE BODY",
            raw={"cookie": "session=abc", "header": "Bearer topsecret"},
        )],
    )
    out = run_action(channel, "read", {"target": "https://example.test/post"})
    assert out["ok"]
    rows = _lines(receipt_log)
    assert len(rows) == 1
    assert rows[0]["auth"] == "login"
    raw_log = receipt_log.read_text("utf-8")
    for secret in ("secretpass", "supersecret", "xs-secret", "PRIVATE BODY", "session=abc", "topsecret"):
        assert secret not in raw_log
    assert rows[0]["url"].startswith("https://***@example.test/post?")


def test_public_web_read_records_once_for_destination_channel(receipt_log, monkeypatch):
    monkeypatch.setattr(
        WebChannel,
        "_jina_read",
        lambda self, **kwargs: [make_item(title="Data Engineer", url=JOB_URL, text=TEXT)],
    )
    out = run_action(LinkedInChannel(), "read", {"target": JOB_URL})
    assert out["ok"] and out["backend"] == "public-web"
    rows = _lines(receipt_log)
    assert len(rows) == 1
    assert rows[0] == {
        "url": JOB_URL,
        "channel": "linkedin",
        "action": "read",
        "fetched_at": rows[0]["fetched_at"],
        "auth": "public",
        "backend": "public-web",
    }


def test_search_and_failed_reads_are_not_logged(receipt_log):
    channel = ReceiptChannel()
    assert run_action(channel, "search", {"query": "x"})["ok"]
    assert not receipt_log.exists()
    failing = ReceiptChannel(error=ReachError("UPSTREAM_BROKEN", "site returned HTML"))
    out = run_action(failing, "read", {"target": "https://example.test/post"})
    assert not out["ok"]
    assert not receipt_log.exists()


def test_config_key_enables_log_and_env_false_overrides(tmp_path, monkeypatch):
    path = tmp_path / "configured.jsonl"
    monkeypatch.delenv("AGENT_REACH_RECEIPT_LOG", raising=False)
    Config().set("receipt_log", str(path))
    assert run_action(ReceiptChannel(), "read", {"target": "https://example.test/a"})["ok"]
    assert len(_lines(path)) == 1

    monkeypatch.setenv("AGENT_REACH_RECEIPT_LOG", "0")
    assert run_action(ReceiptChannel(), "read", {"target": "https://example.test/b"})["ok"]
    assert len(_lines(path)) == 1


def test_truthy_env_uses_private_default_log_and_ledger_owns_it(monkeypatch):
    monkeypatch.setenv("AGENT_REACH_RECEIPT_LOG", "true")
    assert run_action(ReceiptChannel(), "read", {"target": "https://example.test/a"})["ok"]
    path = state.root() / "read-receipts.jsonl"
    assert len(_lines(path)) == 1
    assert state.owned_path(path)
    assert state.load()["owned_paths"]["read-receipts.jsonl"] == "read receipts"


def test_receipt_write_failure_never_changes_action_result(tmp_path, monkeypatch):
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("occupied", "utf-8")
    monkeypatch.setenv("AGENT_REACH_RECEIPT_LOG", str(blocker / "receipts.jsonl"))
    out = run_action(ReceiptChannel(), "read", {"target": "https://example.test/post"})
    assert out["ok"] and out["items"][0]["title"] == "A page"


def test_internal_receipt_opt_out_writes_nothing(receipt_log):
    out = run_action(
        ReceiptChannel(), "read", {"target": "https://example.test/post"}, _record_receipt=False
    )
    assert out["ok"]
    assert not receipt_log.exists()


def test_subtitle_and_transcribe_actions_are_content_reads(receipt_log):
    channel = ReceiptChannel()
    item = [make_item(title="Episode", url="https://example.test/episode", text="words")]
    receipts.record_result(channel, "subtitle", "test", item)
    receipts.record_result(channel, "transcribe", "test", item)
    rows = _lines(receipt_log)
    assert [row["action"] for row in rows] == ["subtitle", "transcribe"]
