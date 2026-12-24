"""LinkedIn job actions (OpenCLI), profile posts (OpenCLI), and public post search (public web)."""
import re
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from urllib.parse import unquote, urlsplit

from agent_reach.runtime.result import BAD_INPUT, NOT_FOUND, UPSTREAM_BROKEN, ReachError
from agent_reach.utils.url import host_matches

from ._opencli_site import OpenCLISiteChannel
from .base import Action, Param

_POST_WEB_SCOPES = ("linkedin.com/posts/", "linkedin.com/feed/update/")
_ACTIVITY_ID_RE = re.compile(
    r"(?:(?:activity|share|ugcPost)-|urn:li:(?:activity|share|ugcPost):)([0-9]{18,20})\b"
)
_RELATIVE_TIME_RE = re.compile(r"^([1-9][0-9]*)([hd])$", re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MIN_SNOWFLAKE_MS = 1041379200000  # 2003-01-01T00:00:00Z
_MAX_SNOWFLAKE_MS = 4102444800000  # 2100-01-01T00:00:00Z


def _format_utc(dt: datetime) -> str:
    utc = dt.astimezone(timezone.utc)
    if utc.microsecond:
        return utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _activity_timestamp(url: str) -> Optional[datetime]:
    """Decode LinkedIn's 64-bit Snowflake activity ID (`id >> 22` ms) into UTC datetime."""
    if not url:
        return None
    try:
        path = unquote(urlsplit(str(url)).path)
    except ValueError:
        return None
    match = _ACTIVITY_ID_RE.search(path)
    if not match:
        return None
    ms = int(match.group(1)) >> 22
    if not (_MIN_SNOWFLAKE_MS <= ms <= _MAX_SNOWFLAKE_MS):
        return None
    return datetime.fromtimestamp(ms // 1000, tz=timezone.utc)


def _parse_iso_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    text = str(value).strip()
    if not text or text.upper() == "N/A":
        return None
    if _ISO_DATE_RE.fullmatch(text):
        try:
            d = date.fromisoformat(text)
            return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
        except ValueError:
            return None
    normalized = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_time_bound(raw: str, *, end_of_day: bool = False) -> datetime:
    text = str(raw).strip()
    rel = _RELATIVE_TIME_RE.fullmatch(text)
    if rel:
        amount = int(rel.group(1))
        unit = rel.group(2).lower()
        delta = timedelta(hours=amount) if unit == "h" else timedelta(days=amount)
        return datetime.now(timezone.utc) - delta
    if _ISO_DATE_RE.fullmatch(text):
        try:
            d = date.fromisoformat(text)
        except ValueError:
            raise ReachError(BAD_INPUT, f"Invalid date '{text}'; expected YYYY-MM-DD") from None
        if end_of_day:
            return datetime(d.year, d.month, d.day, 23, 59, 59, 999999, tzinfo=timezone.utc)
        return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    parsed = _parse_iso_datetime(text)
    if parsed is None:
        raise ReachError(
            BAD_INPUT,
            f"Invalid time value '{text}'; use YYYY-MM-DD, ISO-8601, or relative like 24h/7d/30d",
        )
    return parsed


def _fetch_limit(limit: int, since: Optional[str], until: Optional[str]) -> int:
    if not (since or until):
        return limit
    return max(limit, min(max(limit * 4, 15), 25))


def _upstream_published_at(item: dict) -> Optional[str]:
    if item.get("published_at"):
        return str(item["published_at"])
    raw = item.get("raw")
    if isinstance(raw, dict):
        if raw.get("posted_at"):
            return str(raw["posted_at"])
        source = raw.get("source")
        if isinstance(source, dict) and source.get("posted_at"):
            return str(source["posted_at"])
    return None


def _enrich_and_filter_posts(
    items: list,
    *,
    since: Optional[str],
    until: Optional[str],
    limit: int,
) -> tuple[list, dict]:
    since_dt = _parse_iso_datetime(since) if since else None
    until_dt = _parse_iso_datetime(until) if until else None
    filtering = since_dt is not None or until_dt is not None

    enriched = []
    dropped_out_of_range = 0
    dropped_undated = 0

    for item in items:
        row = dict(item)
        raw = dict(row["raw"]) if isinstance(row.get("raw"), dict) else (
            {"source": row["raw"]} if row.get("raw") is not None else {}
        )
        prev_published = _upstream_published_at(row)
        dt = _activity_timestamp(str(row.get("url") or ""))
        ts_source = "linkedin_snowflake" if dt is not None else None
        if dt is None and prev_published is not None:
            dt = _parse_iso_datetime(prev_published)
            if dt is not None:
                ts_source = "upstream"

        if dt is not None:
            if prev_published is not None and raw.get("source_published_at") is None:
                raw["source_published_at"] = prev_published
            raw["published_at_source"] = ts_source
            row["published_at"] = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        elif prev_published is not None:
            row["published_at"] = prev_published
        row["raw"] = raw if raw else row.get("raw")

        if filtering:
            if dt is None:
                dropped_undated += 1
                continue
            if (since_dt is not None and dt < since_dt) or (until_dt is not None and dt > until_dt):
                dropped_out_of_range += 1
                continue

        enriched.append((dt, row))

    enriched.sort(
        key=lambda pair: (pair[0] is not None, pair[0] or datetime.min.replace(tzinfo=timezone.utc)),
        reverse=True,
    )
    selected = [row for _, row in enriched[:limit]]
    stats = {
        "since": since,
        "until": until,
        "matched": len(enriched),
        "dropped_out_of_range": dropped_out_of_range,
        "dropped_undated": dropped_undated,
    }
    return selected, stats


class LinkedInChannel(OpenCLISiteChannel):
    name = site = "linkedin"
    description = "LinkedIn 公开帖子搜索、个人动态帖子、职位搜索与详情"
    domains = ("linkedin.com",)
    login_hint = "linkedin.com"
    login_url = "https://www.linkedin.com/login"
    login_cookie = "li_at"
    level = "optional"
    actions = (
        Action(
            "search",
            "Search public LinkedIn posts with timestamps and optional time range",
            (
                Param("query", "post keywords"),
                Param("limit", "max results", required=False, type=int, default=5),
                Param("since", "earliest post time (YYYY-MM-DD, ISO-8601, or 24h/7d/30d)", required=False),
                Param("until", "latest post time (YYYY-MM-DD, ISO-8601, or 24h/7d/30d)", required=False),
            ),
            (("public-web", "_search_posts"),),
            live_test={"query": "python", "limit": 2},
            public_web=_POST_WEB_SCOPES,
        ),
        Action(
            "posts",
            "List visible posts from a LinkedIn profile activity page with timestamps and optional time range",
            (
                Param("profile_url", "full LinkedIn /in/<handle> URL (defaults to your own profile)", required=False),
                Param("limit", "max posts", required=False, type=int, default=5),
                Param("since", "earliest post time (YYYY-MM-DD, ISO-8601, or 24h/7d/30d)", required=False),
                Param("until", "latest post time (YYYY-MM-DD, ISO-8601, or 24h/7d/30d)", required=False),
            ),
            (("opencli", "_posts"),),
            timeout=120,
        ),
        Action("jobs", "Search LinkedIn jobs", (
            Param("query", "job keywords"), Param("location", "city or country", required=False),
            Param("limit", "max results", required=False, type=int, default=5)),
            (("opencli", "_jobs"),), live_test={"query": "python", "limit": 2}, timeout=120,
            public_web=("linkedin.com/jobs/view/",)),
        Action("read", "Read a LinkedIn job description", (Param("target", "full job URL"),),
               (("opencli", "_read"),), timeout=90, public_web=("linkedin.com/jobs/view/",)),
    )

    def _search_posts(self, *, query, limit, since=None, until=None, timeout=30.0):
        # Normal CLI dispatch short-circuits public-web-only actions through public_web.attempt()
        # and transform_public_result(). Keep this direct shim for direct callers/contract checks.
        from agent_reach.runtime import public_web
        from agent_reach.runtime.dispatch import find_action

        clean = {"query": query, "limit": limit, "since": since, "until": until}
        fetch_params = {**clean, "limit": _fetch_limit(int(limit), since, until)}
        out = public_web.attempt(self, find_action(self, "search"), fetch_params, timeout=timeout)
        if out is None:
            raise ReachError(UPSTREAM_BROKEN, "Public web post search is unavailable")
        out = self.transform_public_result("search", clean, out)
        if out.get("ok"):
            return out["items"]
        err = out.get("error") or {}
        raise ReachError(err.get("code", UPSTREAM_BROKEN), err.get("message", "Public web post search failed"))

    def _posts(self, *, profile_url=None, limit=5, since=None, until=None, timeout=120.0):
        requested_limit = int(limit)
        args = ["posts", "--limit", str(_fetch_limit(requested_limit, since, until))]
        if profile_url:
            args += ["--profile-url", self._profile_url(str(profile_url))]
        raw_items = self._opencli(args, timeout)
        items, _stats = _enrich_and_filter_posts(
            raw_items,
            since=since,
            until=until,
            limit=requested_limit,
        )
        if not items and (since or until):
            raise ReachError(NOT_FOUND, "No LinkedIn posts matched the requested time range")
        return items

    def _jobs(self, *, query, location, limit, timeout):
        args = ["search", query, "--limit", str(limit)]
        if location:
            args += ["--location", location]
        return self._opencli(args, timeout)[:limit]

    def _read(self, *, target, timeout):
        if not host_matches(str(target), "linkedin.com"):
            raise ReachError(BAD_INPUT, "Expected a linkedin.com job URL")
        return self._opencli(["job-detail", self._job_url(str(target))], timeout)[:1]

    def transform_public_result(self, action, params, result):
        if action != "search" or not result.get("ok"):
            return result
        limit = int(params.get("limit") or 5)
        since = params.get("since")
        until = params.get("until")
        items, stats = _enrich_and_filter_posts(
            result.get("items") or [],
            since=since,
            until=until,
            limit=limit,
        )
        updated = {**result, "meta": {**result.get("meta", {}), "time_filter": stats}}
        if (since or until) and not items:
            updated.update(
                ok=False,
                backend=None,
                items=[],
                error={
                    "code": UPSTREAM_BROKEN,
                    "message": "No public LinkedIn posts matched the requested time range",
                    "hint": "Try a wider --since/--until window; public search only returns indexed posts.",
                },
            )
            return updated
        updated["items"] = items
        return updated

    @staticmethod
    def _job_url(target: str) -> str:
        if not host_matches(target, "linkedin.com"):
            raise ReachError(BAD_INPUT, "Expected a linkedin.com job URL")
        match = re.fullmatch(r"/jobs/view/(?:[^/]+-)?([0-9]+)/?", urlsplit(target).path)
        if not match:
            raise ReachError(BAD_INPUT, "Expected a LinkedIn /jobs/view/<job-id> URL")
        # Public indexes use regional hosts and title slugs; upstream accepts IDs.
        return "https://www.linkedin.com/jobs/view/" + match.group(1)

    @staticmethod
    def _profile_url(target: str) -> str:
        if not host_matches(target, "linkedin.com"):
            raise ReachError(BAD_INPUT, "Expected a linkedin.com profile URL")
        match = re.fullmatch(
            r"/in/([A-Za-z0-9._%\-]+)(?:/recent-activity(?:/[A-Za-z0-9\-_]+)?)?/?",
            urlsplit(target).path,
        )
        if not match:
            raise ReachError(BAD_INPUT, "Expected a LinkedIn /in/<handle> profile URL")
        handle = match.group(1)
        decoded = unquote(handle)
        if decoded in {".", ".."} or "/" in decoded or "\\" in decoded:
            raise ReachError(BAD_INPUT, "Expected a LinkedIn /in/<handle> profile URL")
        return f"https://www.linkedin.com/in/{handle}/"

    def validate_params(self, action, params):
        if action == "read":
            params["target"] = self._job_url(str(params["target"]))
        elif action == "posts" and params.get("profile_url"):
            params["profile_url"] = self._profile_url(str(params["profile_url"]))
        if action in {"search", "posts"}:
            since_dt = _parse_time_bound(params["since"], end_of_day=False) if params.get("since") else None
            until_dt = _parse_time_bound(params["until"], end_of_day=True) if params.get("until") else None
            if since_dt is not None and until_dt is not None and since_dt > until_dt:
                raise ReachError(BAD_INPUT, "since must not be later than until")
            if since_dt is not None:
                params["since"] = _format_utc(since_dt)
            if until_dt is not None:
                params["until"] = _format_utc(until_dt)
