"""Public access precedes installation/auth, and keeps its evidence scope."""

import json
from unittest.mock import Mock

import pytest

from agent_reach.channels.linkedin import LinkedInChannel
from agent_reach.channels.reddit import RedditChannel
from agent_reach.channels.web import WebChannel
from agent_reach.runtime import cli, manage, state, tools
from agent_reach.runtime.dispatch import run_action
from agent_reach.runtime.result import ReachError, make_item

URL = "https://www.linkedin.com/jobs/view/data-engineer-123"
TEXT = "Design data pipelines with Python and SQL. " * 20


@pytest.fixture
def public_search(monkeypatch):
    search = Mock(return_value=[make_item(title="Data Engineer", url=URL, text="Search excerpt")])
    monkeypatch.setattr(WebChannel, "_exa_search", search)
    return search


def test_public_success_never_installs_binds_or_opens_a_browser(monkeypatch, public_search):
    from agent_reach.runtime import browser, dispatch
    for module, name in ((manage, "add"), (tools, "ensure"), (browser, "ensure_running"), (dispatch, "query_slot")):
        monkeypatch.setattr(module, name, Mock(side_effect=AssertionError("public query touched browser setup")))
    monkeypatch.setattr(LinkedInChannel, "_jobs", Mock(side_effect=AssertionError("used site tool")))
    out = run_action(LinkedInChannel(), "jobs", {"query": "Data Engineer", "location": "深圳", "limit": 2})
    assert out["ok"] and out["backend"] == "public-web"
    query = public_search.call_args.kwargs["query"]
    assert "site:linkedin.com/jobs/view/" in query and "深圳" in query
    assert out["meta"]["access"]["scope"] == "search_results"
    assert out["meta"]["access"]["completeness_verified"] is False
    assert out["items"][0]["raw"]["content_scope"] == "search_results"


def test_explicit_site_backend_bypasses_web_search(monkeypatch, public_search):
    site = Mock(return_value=[make_item(title="Site result", url=URL)])
    monkeypatch.setattr(LinkedInChannel, "_jobs", site)
    out = run_action(LinkedInChannel(), "jobs", {"query": "Data"}, only_backend="opencli")
    assert out["backend"] == "opencli" and site.call_count == 1
    public_search.assert_not_called()


def test_added_channel_goes_straight_to_its_site_tool(monkeypatch, public_search):
    data = state.load()
    data["channels"]["linkedin"] = {"added_at": state.now()}
    state.save(data)
    site = Mock(return_value=[make_item(title="Site result", url=URL)])
    monkeypatch.setattr(LinkedInChannel, "_jobs", site)
    out = run_action(LinkedInChannel(), "jobs", {"query": "Data"})
    assert out["ok"] and out["backend"] != "public-web" and site.call_count == 1
    public_search.assert_not_called()


@pytest.mark.parametrize("code", ["UPSTREAM_BROKEN", "TIMEOUT", "RATE_LIMITED"])
def test_web_provider_failure_does_not_become_platform_login_or_cooldown(monkeypatch, code):
    def fail(self, **kwargs):
        raise ReachError(code, "Web provider failure")
    monkeypatch.setattr(WebChannel, "_exa_search", fail)
    monkeypatch.setattr(LinkedInChannel, "_jobs", lambda *a, **k: [make_item(title="Site result", url=URL)])
    out = run_action(LinkedInChannel(), "jobs", {"query": "Data"})
    assert out["ok"] and out["backend"] == "opencli"
    assert not state.load().get("cooldowns", {}).get("linkedin")


@pytest.mark.parametrize("rows", [[], [make_item(url="https://linkedin.com.evil.test/jobs/view/1")],
                                 [make_item(url="https://www.linkedin.com/in/person")],
                                 [make_item(url="https://x.com@evil.test/status/1")]])
def test_no_hits_or_wrong_scope_only_trigger_site_attempt_not_login(monkeypatch, public_search, rows):
    public_search.return_value = rows
    monkeypatch.setattr(LinkedInChannel, "_jobs", Mock(side_effect=ReachError("TIMEOUT", "Site timed out")))
    out = run_action(LinkedInChannel(), "jobs", {"query": "Data"})
    assert out["error"]["code"] == "TIMEOUT"
    public_search.assert_called_once()


def test_actual_site_login_wall_is_reported_only_after_public_attempt(monkeypatch, public_search):
    public_search.return_value = []
    def site(*args, **kwargs):
        assert public_search.call_count == 1
        raise ReachError("NEED_LOGIN", "Site requires login")
    monkeypatch.setattr(LinkedInChannel, "_jobs", site)
    out = run_action(LinkedInChannel(), "jobs", {"query": "Data"})
    assert out["error"]["code"] == "NEED_LOGIN"
    assert [a["backend"] for a in out["meta"]["attempts"]][-1] == "opencli"


def test_public_read_accepts_full_text_beside_a_login_link(monkeypatch):
    monkeypatch.setattr(WebChannel, "_jina_read", lambda self, **k: [make_item(title="Data Engineer", url=URL,
        text="Sign in to apply\n" + TEXT)])
    monkeypatch.setattr(LinkedInChannel, "_read", Mock(side_effect=AssertionError("unnecessary browser read")))
    out = run_action(LinkedInChannel(), "read", {"target": URL})
    assert out["ok"] and TEXT in out["items"][0]["text"]
    assert out["meta"]["access"]["scope"] == "page_text"


def test_short_public_post_beside_login_link_is_still_usable(monkeypatch):
    text = "Build SQL pipelines. Python required.\n[Sign in to apply](https://www.linkedin.com/login)"
    monkeypatch.setattr(WebChannel, "_jina_read", lambda self, **k: [make_item(title="Data Engineer", url=URL, text=text)])
    monkeypatch.setattr(LinkedInChannel, "_read", Mock(side_effect=AssertionError("unnecessary login path")))
    out = run_action(LinkedInChannel(), "read", {"target": URL})
    assert out["ok"] and out["backend"] == "public-web"


@pytest.mark.parametrize("title,text", [("LinkedIn", ""), ("Sign in | LinkedIn", TEXT),
                                        ("LinkedIn", "Please sign in to continue. " * 8),
                                        ("Just a moment", TEXT)])
def test_shells_and_login_pages_are_not_successful_read_results(monkeypatch, title, text):
    monkeypatch.setattr(WebChannel, "_jina_read", lambda self, **k: [make_item(title=title, url=URL, text=text)])
    monkeypatch.setattr(LinkedInChannel, "_read", Mock(side_effect=ReachError("NEED_LOGIN", "Site login required")))
    out = run_action(LinkedInChannel(), "read", {"target": URL})
    assert not out["ok"] and out["error"]["code"] == "NEED_LOGIN"
    assert any(a["result"] == "INSUFFICIENT_CONTENT" for a in out["meta"]["attempts"])


REDDIT_URL = "https://www.reddit.com/r/Python/comments/abc123/example/"
REDDIT_BLOCK_TEXT = (
    "You've been blocked by network security.\n\n"
    "To continue, log in to your Reddit account or use your developer token.\n\n"
    "If you think you've been blocked by mistake, file a ticket below."
)
OLD_REDDIT_BLOCK_TEXT = (
    "## whoa there, pardner!\n\nYour request has been blocked due to a network policy.\n\n"
    "Try logging in or creating an account here to get back to browsing."
)


@pytest.fixture
def jina_page(monkeypatch):
    """Serve one page through the real Jina reader code; only the network is replaced."""
    def serve(title, url, text):
        body = f"Title: {title}\n\nURL Source: {url}\n\nMarkdown Content:\n{text}".encode()
        response = Mock(read=lambda _limit: body)
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: response)
    return serve


@pytest.mark.parametrize("url,title,text", [
    pytest.param(REDDIT_URL, "", REDDIT_BLOCK_TEXT, id="plain-heading"),
    pytest.param(REDDIT_URL, "Reddit", "# " + REDDIT_BLOCK_TEXT.replace("'", "’"), id="markdown-heading"),
    pytest.param(REDDIT_URL.replace("www", "old"), "Blocked", OLD_REDDIT_BLOCK_TEXT, id="old-reddit"),
])
@pytest.mark.parametrize("added,args,code,site_calls", [
    (False, ["reddit", "read"], "UPSTREAM_BROKEN", 1),
    (True, ["reddit", "read"], "UPSTREAM_BROKEN", 1),
    (False, ["reddit", "read", "--backend", "public-web"], "PLATFORM_BLOCKED", 0),
    (False, ["read", "--backend", "jina"], "PLATFORM_BLOCKED", 0),
    (False, ["web", "read"], "PLATFORM_BLOCKED", 0),
])
def test_reddit_block_page_is_never_a_successful_read(
    monkeypatch, capsys, jina_page, url, title, text, added, args, code, site_calls
):
    jina_page(title, url, text)
    site = Mock(side_effect=ReachError("UPSTREAM_BROKEN", "Reddit JSON returned HTTP 403"))
    monkeypatch.setattr(RedditChannel, "_opencli_read", site)
    if added:
        data = state.load()
        data["channels"]["reddit"] = {"added_at": state.now()}
        state.save(data)
    assert cli.main([*args, url]) == 1
    out = json.loads(capsys.readouterr().out)
    assert not out["ok"] and out["items"] == []
    assert out["error"]["code"] == code
    assert site.call_count == site_calls
    assert any(a["backend"].endswith("jina") and a["result"] == "PLATFORM_BLOCKED" for a in out["meta"]["attempts"])
    saved = state.load()
    assert not saved.get("cooldowns")
    assert "jina" not in saved.get("backend_health", {}).get("web", {}).get("read", {})


@pytest.mark.parametrize("text", [
    "I get 'You've been blocked by network security.' How can I read this post?",
    "You've been blocked by network security.\n\nThis is the error I am asking about, not the post content.",
    "Reddit showed this message:\n" + REDDIT_BLOCK_TEXT,
    "## whoa there, pardner!\nMy Python thread is blocked on a queue. How do I debug it?",
])
def test_reddit_posts_discussing_blocks_are_still_readable(jina_page, text):
    jina_page("Blocked", REDDIT_URL, text)
    out = run_action(RedditChannel(), "read", {"target": REDDIT_URL}, only_backend="public-web")
    assert out["ok"] and out["items"][0]["text"] == text


def test_reddit_block_wording_on_another_site_is_content(jina_page):
    jina_page("A page about Reddit", "https://example.com/post", REDDIT_BLOCK_TEXT)
    out = run_action(WebChannel(), "read", {"target": "https://example.com/post"}, only_backend="jina")
    assert out["ok"] and out["items"][0]["text"] == REDDIT_BLOCK_TEXT


@pytest.mark.parametrize("url,payload", [
    pytest.param(REDDIT_URL, f"Title: Reddit\nURL: {REDDIT_URL}\n\n{REDDIT_BLOCK_TEXT}", id="exa-title-format"),
    pytest.param(REDDIT_URL, f"# Reddit\nURL: {REDDIT_URL}\n\n{REDDIT_BLOCK_TEXT}", id="exa-markdown-heading"),
    pytest.param(
        REDDIT_URL.replace("www", "old"),
        f"# Blocked\nURL: {REDDIT_URL.replace('www', 'old')}\n\n{OLD_REDDIT_BLOCK_TEXT}",
        id="exa-markdown-old-reddit",
    ),
])
def test_reddit_block_page_is_also_rejected_on_exa_backend(monkeypatch, capsys, url, payload):
    monkeypatch.setattr("agent_reach.channels.web._exa_call", lambda *a, **k: payload)
    assert cli.main(["read", "--backend", "exa", url]) == 1
    out = json.loads(capsys.readouterr().out)
    assert not out["ok"] and out["error"]["code"] == "PLATFORM_BLOCKED"
    assert "without a login" not in (out["error"].get("hint") or "").lower()


def test_reddit_block_wording_on_another_site_in_exa_markdown_format_is_content(monkeypatch, capsys):
    other_url = "https://example.com/post"
    payload = f"# A page about Reddit\nURL: {other_url}\n\n{REDDIT_BLOCK_TEXT}"
    monkeypatch.setattr("agent_reach.channels.web._exa_call", lambda *a, **k: payload)
    assert cli.main(["read", "--backend", "exa", other_url]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] and REDDIT_BLOCK_TEXT in out["items"][0]["text"]


def test_confirmed_destination_cooldown_blocks_every_path(public_search):
    state.mutate(lambda saved: saved.setdefault("cooldowns", {}).__setitem__("linkedin", {
        "code": "RATE_LIMITED", "at": state.now()}))
    out = run_action(LinkedInChannel(), "jobs", {"query": "Data"})
    assert out["error"]["code"] == "RATE_LIMITED"
    public_search.assert_not_called()


def test_public_only_cli_does_not_fall_back_to_browser(monkeypatch, public_search, capsys):
    public_search.return_value = []
    monkeypatch.setattr(LinkedInChannel, "_jobs", Mock(side_effect=AssertionError("public-only fell back")))
    assert cli.main(["linkedin", "jobs", "Data", "--backend", "public-web"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["error"]["code"] == "UPSTREAM_BROKEN" and out["backend"] is None


def test_read_url_uses_the_same_public_first_route(monkeypatch, capsys):
    monkeypatch.setattr(WebChannel, "_jina_read", lambda self, **k: [make_item(title="Data Engineer", url=URL, text=TEXT)])
    assert cli.main(["read", URL]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["channel"] == "linkedin" and out["backend"] == "public-web"


def test_new_policy_leaves_comments_subtitles_and_user_search_semantics_unchanged():
    from agent_reach.channels import get_all_channels
    for ch in get_all_channels():
        for action in ch.actions:
            if action.name not in {"search", "jobs", "read"} or ch.name == "instagram":
                assert not action.public_web, (ch.name, action.name)


def test_backend_option_can_request_public_only(monkeypatch, public_search, capsys):
    monkeypatch.setattr(manage, "add", Mock(side_effect=AssertionError("unexpected setup")))
    monkeypatch.setattr(LinkedInChannel, "_jobs", Mock(side_effect=AssertionError("public-only fell back")))
    assert cli.main(["linkedin", "jobs", "Data", "--backend", "public-web"]) == 0
    assert json.loads(capsys.readouterr().out)["backend"] == "public-web"


def test_invalid_backend_is_rejected_before_any_access(monkeypatch, public_search):
    monkeypatch.setattr(LinkedInChannel, "_jobs", Mock(side_effect=AssertionError("unexpected site access")))
    out = run_action(LinkedInChannel(), "jobs", {"query": "Data"}, only_backend="unknown")
    assert out["error"]["code"] == "BAD_INPUT"
    public_search.assert_not_called()


@pytest.mark.parametrize("target", ["https://cn.linkedin.com/jobs/view/data-engineer-4459518450",
                                    "https://www.linkedin.com/jobs/view/4459518450/",
                                    "https://linkedin.com/jobs/view/4459518450?tracking=public"])
def test_linkedin_public_urls_are_normalized_for_unmodified_upstream(target, monkeypatch):
    site = Mock(return_value=[make_item(title="JD", text=TEXT)])
    monkeypatch.setattr(LinkedInChannel, "_opencli", site)
    out = run_action(LinkedInChannel(), "read", {"target": target}, only_backend="opencli")
    assert out["ok"]
    assert site.call_args.args[0] == ["job-detail", "https://www.linkedin.com/jobs/view/4459518450"]


# LinkedIn redirected the job link to a search page and the reader returned its first card.
SEARCH_REDIRECT = [make_item(title="11,000+ jobs", url="https://www.linkedin.com/jobs/search/?currentJobId=4459518450",
                             raw={"company": "Another Co", "location": "Another posting's title", "description": ""})]


def test_linkedin_read_rejects_a_search_page_redirect(monkeypatch):
    monkeypatch.setattr(LinkedInChannel, "_opencli", Mock(return_value=SEARCH_REDIRECT))
    out = run_action(LinkedInChannel(), "read", {"target": "https://www.linkedin.com/jobs/view/4459518450"},
                     only_backend="opencli")
    assert not out["ok"] and out["error"]["code"] == "UPSTREAM_BROKEN"
    assert "different posting" in out["error"]["message"]


def test_linkedin_read_falls_back_to_the_public_page_after_a_redirect(monkeypatch):
    data = state.load()
    data["channels"]["linkedin"] = {"added_at": state.now()}
    state.save(data)
    job = "https://www.linkedin.com/jobs/view/4459518450"
    monkeypatch.setattr(LinkedInChannel, "_opencli", Mock(return_value=SEARCH_REDIRECT))
    monkeypatch.setattr(WebChannel, "_jina_read", lambda self, **k: [make_item(title="Data Engineer", url=job, text=TEXT)])
    out = run_action(LinkedInChannel(), "read", {"target": job})
    assert out["ok"] and out["backend"] == "public-web" and out["items"][0]["title"] == "Data Engineer"
    assert out["meta"]["attempts"][0] == {"backend": "opencli", "result": "UPSTREAM_BROKEN",
                                          "message": out["meta"]["attempts"][0]["message"]}


def test_linkedin_read_keeps_the_job_page_result(monkeypatch):
    job = "https://www.linkedin.com/jobs/view/4459518450"
    monkeypatch.setattr(LinkedInChannel, "_opencli", Mock(return_value=[make_item(title="JD", url=job + "/", text=TEXT)]))
    out = run_action(LinkedInChannel(), "read", {"target": job}, only_backend="opencli")
    assert out["ok"] and out["items"][0]["title"] == "JD"


@pytest.mark.parametrize("target", ["https://linkedin.com.evil.test/jobs/view/123",
                                    "https://user@linkedin.com/jobs/view/123",
                                    "https://www.linkedin.com/in/person"])
def test_invalid_job_links_fail_before_public_or_browser_access(target, monkeypatch):
    request = Mock(side_effect=AssertionError("invalid link triggered request"))
    monkeypatch.setattr(WebChannel, "_jina_read", request)
    monkeypatch.setattr(LinkedInChannel, "_opencli", request)
    out = run_action(LinkedInChannel(), "read", {"target": target})
    assert out["error"]["code"] == "BAD_INPUT"
    request.assert_not_called()
