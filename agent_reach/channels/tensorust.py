"""User-selected public samples with no browser session or search fallback."""
import re

import requests

from agent_reach.runtime.result import (
    BAD_INPUT,
    RATE_LIMITED,
    TIMEOUT,
    UPSTREAM_BROKEN,
    ReachError,
    make_item,
)

from .base import Action, Channel, Param


class TensorustChannel(Channel):
    name = "tensorust"
    description = "通过 Tensorust 查询 LinkedIn 公开职位和 Instagram 公开帖子样本"
    level = "optional"
    actions = (
        Action(
            "jobs", "Send public job keywords and location to Tensorust (up to 10 listings)",
            (Param("query", "job keywords"), Param("location", "city or country"),
             Param("limit", "max results", required=False, type=int, default=10)),
            (("tensorust", "_jobs"),),
            live_test={"query": "software engineer", "location": "United States", "limit": 1},
        ),
        Action(
            "posts", "Send a public Instagram username to Tensorust (up to 12 posts)",
            (Param("target", "public username"),
             Param("limit", "max results", required=False, type=int, default=12)),
            (("tensorust", "_posts"),),
            live_test={"target": "instagram", "limit": 1},
        ),
    )

    def can_handle(self, url: str) -> bool:
        # Never redirect a normal LinkedIn or Instagram read to a third-party service.
        return False

    def validate_params(self, action: str, params: dict) -> None:
        if action == "jobs":
            for field in ("query", "location"):
                value = params[field]
                if not value.strip() or len(value) > 100 or re.search(r"[\x00-\x1f]", value):
                    raise ReachError(BAD_INPUT, f"Provide a public {field} of 1-100 characters")
        elif not re.fullmatch(r"@?[A-Za-z0-9._]{1,30}", params["target"]):
            raise ReachError(BAD_INPUT, "Provide a public Instagram username")

    def _jobs(self, *, query, location, limit, timeout):
        return self._sample("linkedin-jobs", {"keywords": query.strip(), "location": location.strip()},
                            limit, timeout)

    def _posts(self, *, target, limit, timeout):
        return self._sample("instagram-posts", {"target": target.removeprefix("@")}, limit, timeout)

    @staticmethod
    def _sample(product, fields, limit, timeout):
        try:
            with requests.Session() as session:
                session.trust_env = False  # Do not send .netrc credentials to a public feed.
                response = session.get(
                    f"https://tools.tensorust.com/research-feeds/{product}",
                    params={**fields, "format": "json", "channel": "agentreach"},
                    timeout=timeout, allow_redirects=False,
                )
        except requests.Timeout as exc:
            raise ReachError(TIMEOUT, "Tensorust public sample timed out") from exc
        except requests.RequestException as exc:
            raise ReachError(UPSTREAM_BROKEN, "Tensorust public sample unavailable") from exc

        if response.status_code == 429:
            raise ReachError(RATE_LIMITED, "Tensorust rate limit reached. Wait at least 15 minutes.")
        if response.status_code == 400:
            raise ReachError(BAD_INPUT, "Check the public search fields")
        if response.status_code != 200:
            raise ReachError(UPSTREAM_BROKEN, f"Public sample unavailable (HTTP {response.status_code})")

        try:
            data = response.json()
            rows, status = data["items"], data["sample_status"]
            if (not isinstance(rows, list) or len(rows) > (10 if product == "linkedin-jobs" else 12)
                    or status["product"] != product or status["item_count"] != len(rows)
                    or not isinstance(status["cap_reached"], bool)
                    or any(row["sample_id"] != status["id"] or row["product"] != product for row in rows)):
                raise ValueError
            return [
                make_item(title=row["title"], url=row["url"], text=row.get("description"),
                          author=row.get("employer") or row.get("profile"),
                          published_at=row.get("published_at"), raw={**row, "sample_status": status})
                for row in rows[:limit]
            ]
        except (KeyError, TypeError, ValueError) as exc:
            raise ReachError(UPSTREAM_BROKEN, "Invalid Tensorust sample") from exc
