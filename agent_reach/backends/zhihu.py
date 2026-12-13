"""Read rendered Zhihu pages in a short-lived tab of the Reach-owned browser."""

import json
import time

from agent_reach.runtime import cdp, session_reuse
from agent_reach.runtime.clock import off_the_clock
from agent_reach.runtime.result import (
    NEED_LOGIN,
    NOT_FOUND,
    PLATFORM_BLOCKED,
    RATE_LIMITED,
    TIMEOUT,
    UPSTREAM_BROKEN,
    ReachError,
    make_item,
)

_ERRORS = {
    "login": (NEED_LOGIN, "Zhihu requires a signed-in session"),
    "blocked": (PLATFORM_BLOCKED, "Zhihu restricted access or requires verification"),
    "limited": (RATE_LIMITED, "Zhihu rate limit reached"),
    "missing": (NOT_FOUND, "Zhihu content not found"),
    "unexpected": (UPSTREAM_BROKEN, "Zhihu did not return the requested content"),
}


def read_page(url: str, kind: str, *, timeout: float, limit: int = 1) -> list:
    with off_the_clock():
        session_reuse.prepare("zhihu")
    deadline = time.monotonic() + timeout
    tab = cdp.call("Target.createTarget", {"url": url, "background": True}) or {}
    tab_id = tab.get("targetId")
    if not tab_id:
        raise ReachError(UPSTREAM_BROKEN, "Could not open a Zhihu tab")
    try:
        return _collect(tab_id, url, kind, limit, deadline)
    finally:
        cdp.call("Target.closeTarget", {"targetId": tab_id})


def _collect(tab_id: str, url: str, kind: str, limit: int, deadline: float) -> list:
    items: list[dict] = []
    seen: set[str] = set()
    visited: set[str] = set()
    cursor = None
    while time.monotonic() < deadline:
        args = json.dumps([url, kind, cursor])
        result = cdp.call("Runtime.evaluate", {
            "expression": f"({_EXTRACT})(...{args})", "returnByValue": True, "awaitPromise": True,
        }, target_id=tab_id) or {}
        if result.get("exceptionDetails"):
            raise ReachError(UPSTREAM_BROKEN, "Could not parse the Zhihu page")
        page = result.get("result", {}).get("value")
        if not page:
            if cursor:
                raise ReachError(UPSTREAM_BROKEN, "Could not load the next Zhihu page")
            time.sleep(0.3)
            continue
        if page.get("error"):
            code, message = _ERRORS[page["error"]]
            hint = "Run agent-reach login zhihu and let the user sign in." if code == NEED_LOGIN else None
            raise ReachError(code, message, hint=hint)
        for row in page["rows"]:
            if row["url"] in seen:
                continue
            seen.add(row["url"])
            raw = {"id": row["id"], "type": row["type"]}
            if kind == "answers":
                raw.update(rank=len(items) + 1, preview=True)
            items.append(make_item(
                title=row.get("title"), author=row.get("author"), published_at=row.get("published"),
                text=row.get("text"), url=row["url"], raw=raw,
            ))
            if len(items) == limit:
                return items
        cursor = page.get("next")
        if not cursor or cursor in visited or len(visited) >= limit:
            if not items:
                raise ReachError(NOT_FOUND, "No visible answers found")
            return items
        visited.add(cursor)
    raise ReachError(TIMEOUT, "Timed out waiting for Zhihu content")


# Only project the requested fields. In particular, never return the full page,
# serialized application state, the viewer's profile or the login redirect URL.
_EXTRACT = r"""
async (url, kind, cursor) => {
    if (!document.body || document.readyState === 'loading' || location.href === 'about:blank') return {};
    const expected = new URL(url);
    const path = location.pathname.replace(/\/$/, '');
    const status = performance.getEntriesByType('navigation')[0]?.responseStatus;
    if (status === 429) return {error:'limited'};
    if (status === 404 || status === 410) return {error:'missing'};
    if (status === 401 || path === '/signin') return {error:'login'};
    if (status === 403 || path.startsWith('/account/unhuman') || /安全验证|访问受限/.test(document.title))
        return {error:'blocked'};
    if (location.origin !== expected.origin ||
        (path !== expected.pathname && !(expected.pathname.startsWith('/answer/') &&
          /^\/question\/\d+\/answer\/\d+$/.test(path) && path.endsWith(expected.pathname))))
        return {error:'unexpected'};

    const text = (node, selector) => node.querySelector(selector)?.innerText?.trim();
    const meta = (node, key) => node.querySelector('meta[itemprop="'+key+'"]')?.content;
    const title = text(document, 'h1');
    const qid = path.split('/')[2];
    if (cursor) {
        // Follow the same feed as the rendered question. The separate answers
        // endpoint can return a different order, even for the same account.
        const next = new URL(cursor, location.origin);
        if (next.origin !== location.origin || next.pathname !== '/api/v4/questions/'+qid+'/feeds')
            return {error:'unexpected'};
        const response = await fetch(next, {mode:'same-origin', redirect:'error', signal:AbortSignal.timeout(4000)});
        if (response.status === 429) return {error:'limited'};
        if (response.status === 401) return {error:'login'};
        if (response.status === 403) return {error:'blocked'};
        if (!response.ok) return {error:'unexpected'};
        const feed = await response.json();
        const rows = [];
        for (const {target: answer} of feed.data) {
            if (answer?.type !== 'answer') continue;
            const id = answer.url?.match(/\/answers\/(\d+)$/)?.[1];
            if (!id || String(answer.question?.id) !== qid) continue;
            rows.push({
                type:'answer', id, title, author:answer.author?.name, text:answer.excerpt,
                url:'https://www.zhihu.com/question/'+qid+'/answer/'+id,
                published:answer.created_time && new Date(answer.created_time*1000).toISOString()
            });
        }
        return {rows, next:feed.paging?.is_end ? null : feed.paging?.next};
    }
    if (kind === 'article') {
        const body = text(document, '.Post-RichText, .Post-RichTextContainer .RichText');
        if (body) return {rows:[{
            type:'article', id:path.split('/').pop(), url, title, text:body,
            author:meta(document, 'name') || text(document, '.Post-Author .AuthorInfo-name'),
            published:meta(document, 'datePublished')
        }]};
    } else {
        const rows = [];
        const selector = kind === 'answers' ? '.QuestionAnswers-answers .AnswerItem' : '.AnswerItem';
        for (const card of document.querySelectorAll(selector)) {
            const link = card.querySelector('meta[itemprop="url"][content*="/answer/"]')?.content || card.querySelector('.ContentItem-time a')?.href || '';
            const match = link.match(/\/question\/(\d+)\/answer\/(\d+)(?:[/?#]|$)/);
            if (!match || match[1] !== qid) continue;
            const canonical = 'https://www.zhihu.com/question/'+qid+'/answer/'+match[2];
            if (kind === 'answer' && canonical !== location.origin+path) continue;
            const body = text(card, '.RichContent-inner');
            if (kind === 'answer' && !body) continue;
            rows.push({
                type:'answer', id:match[2], url:canonical, title,
                author:text(card, '.AuthorInfo-name'), published:meta(card, 'dateCreated'),
                text:kind === 'answers' ? body?.slice(0, 300) : body
            });
        }
        if (kind === 'answer' && rows.length) return {rows};
        if (kind === 'answers') {
            const data = document.getElementById('js-initialData')?.textContent;
            const question = data && JSON.parse(data).initialState?.question;
            const feed = (path.endsWith('/updated') ? question?.updatedAnswers : question?.answers)?.[qid];
            if (rows.length || feed?.isDrained) return {rows, next:feed?.isDrained ? null : feed?.next};
        }
    }
    if (document.querySelector('.SignFlow')) return {error:'login'};
    if (document.querySelector('.ErrorPage') || /^404/.test(document.title)) return {error:'missing'};
    return document.readyState === 'complete' ? {error:'unexpected'} : {};
}
"""
