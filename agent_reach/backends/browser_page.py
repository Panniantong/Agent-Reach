"""Read a page in a temporary tab of the Reach-owned browser."""

import json
import time
from urllib.parse import urlsplit

from agent_reach.runtime import browser, cdp
from agent_reach.runtime.result import TIMEOUT, UPSTREAM_BROKEN, ReachError


def evaluate_page(url: str, expression: str, *, timeout: float, verification_urls: tuple[str, ...] = ()) -> dict:
    """Evaluate a fixed reader on the requested HTTPS origin and close its tab."""
    browser._require_owned()
    browser.touch()
    origin = f"https://{urlsplit(url).netloc}"
    target = cdp.call("Target.createTarget", {"url": url, "background": True}) or {}
    target_id = target.get("targetId")
    if not target_id:
        raise ReachError(UPSTREAM_BROKEN, "Could not open a tab in the dedicated browser")
    guarded = f"location.origin === {json.dumps(origin)} ? ({expression}) : null"
    if verification_urls:
        guarded = (f"{json.dumps(verification_urls)}.includes(location.origin + location.pathname) "
                   f"? {{verification: true}} : ({guarded})")
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            result = cdp.call("Runtime.evaluate", {
                "expression": guarded, "returnByValue": True, "awaitPromise": True,
            }, target_id=target_id) or {}
            if result.get("exceptionDetails"):
                raise ReachError(UPSTREAM_BROKEN, "Could not read the official page")
            value = (result.get("result") or {}).get("value")
            if isinstance(value, dict):
                return value
            time.sleep(min(0.25, max(0, deadline - time.monotonic())))
        raise ReachError(TIMEOUT, "The official page did not return results in time")
    finally:
        cdp.call("Target.closeTarget", {"targetId": target_id})
