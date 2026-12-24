# LinkedIn Post Search & Profile Posts

This document summarizes the LinkedIn post search and profile posts changes added to Agent Reach.

## Overview

`LinkedInChannel` (`agent_reach/channels/linkedin.py`) now supports **two** post actions in addition to `jobs` and `read`:

| Action | Command | Purpose | Backend | Login Required |
|---|---|---|---|---|
| `search` | `agent-reach linkedin search <query> [--limit LIMIT] [--since SINCE] [--until UNTIL]` | Keyword search across publicly indexed LinkedIn posts | `public-web` (Exa scoped to `linkedin.com/posts/` and `linkedin.com/feed/update/`) | No |
| `posts` | `agent-reach linkedin posts [--profile_url PROFILE_URL] [--limit LIMIT] [--since SINCE] [--until UNTIL]` | List visible posts (with engagement metrics) from a specific LinkedIn profile activity page or your own profile | `opencli` (`opencli linkedin posts`) | Yes |

> **Important:** Use **`search`** for keyword queries (`"hiring role"`). **`posts`** does not accept a keyword query — it only reads a profile's activity page (defaulting to `/in/me/`).

## Usage Examples

### Search posts by keyword (`search`)

```bash
# Latest publicly indexed posts for a keyword
agent-reach linkedin search "ai agents" --limit 5

# Relative time window (hours or days: 24h, 7d, 30d, ...)
agent-reach linkedin search "ai agents" --limit 5 --since 30d

# Exact date range (YYYY-MM-DD or ISO-8601)
agent-reach linkedin search "python" --limit 5 --since 2026-12-01 --until 2026-12-24
```

### List posts from a profile (`posts`)

```bash
# Ensure LinkedIn is added and logged in in the shared Reach browser
agent-reach add linkedin
agent-reach login linkedin

# Your own profile's recent posts
agent-reach linkedin posts --limit 5

# Another profile's recent posts filtered by time (note underscore: --profile_url)
agent-reach linkedin posts --profile_url https://www.linkedin.com/in/<handle>/ --limit 5 --since 7d
```

## Post Timestamps & Time Filtering

### Exact UTC timestamp extraction

`_activity_timestamp(url)` decodes LinkedIn's 64-bit Snowflake ID from post URLs (including percent-encoded URNs):

- `activity-<id>` / `urn:li:activity:<id>`
- `share-<id>` / `urn:li:share:<id>`
- `ugcPost-<id>` / `urn:li:ugcPost:<id>`

Shifting right by 22 bits (`id >> 22`) yields the UTC creation timestamp in milliseconds, validated against `2003-01-01`–`2100-01-01` and formatted as ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ`).

When a URL does not contain a Snowflake ID, Agent Reach falls back to a parseable ISO-8601 upstream `published_at` value, or preserves OpenCLI's `raw["posted_at"]` text (e.g. `"4mo"`). Previous values are preserved in `raw["source_published_at"]`, and the source is recorded in `raw["published_at_source"]` (`"linkedin_snowflake"` or `"upstream"`).

### `--since` and `--until` behavior

Accepted formats:

- Relative offsets: `24h`, `7d`, `30d` (positive integers with `h` or `d`)
- Calendar dates: `YYYY-MM-DD` (`--since` starts at `00:00:00Z`; `--until` ends at `23:59:59.999999Z`)
- Full ISO-8601 timestamps (with `Z` or UTC offset; naive assumed UTC)

Validation and filtering:

- Invalid values, `0h`/`0d`, or `since > until` fail immediately with `BAD_INPUT` before any network or browser call.
- When `--since` or `--until` is set, the query over-fetches candidates (`max(limit, min(max(limit * 4, 15), 25))`) before filtering locally.
- Posts without a parseable exact timestamp are dropped while a time filter is active.
- Matching posts are sorted newest-first and truncated to `--limit`.
- `linkedin search` records match/drop counts in `meta.time_filter`:
  `{since, until, matched, dropped_out_of_range, dropped_undated}`.
- If a time filter matches zero posts, `search` returns `UPSTREAM_BROKEN` (preserving `meta.time_filter`, without creating a LinkedIn cooldown) and `posts` returns `NOT_FOUND`.

## Profile URL Validation

`LinkedInChannel._profile_url()` normalizes accepted `/in/<handle>` URLs (including `/recent-activity/...` paths and regional hosts like `uk.linkedin.com`) to `https://www.linkedin.com/in/<handle>/`, matching upstream OpenCLI's `posts` command contract. Lookalike hosts, userinfo URLs, non-`/in/` paths, and `.` / `..` / `%2e%2e` traversal segments are rejected with `BAD_INPUT`.

## What Changed

| File | Change |
|---|---|
| `agent_reach/channels/base.py` | Added optional no-op `Channel.transform_public_result(action, params, result)` hook so site-specific logic stays out of `public_web.py`. |
| `agent_reach/runtime/dispatch.py` | Short-circuited `public-web`-only actions through `public_web.attempt()` once with the full timeout budget (whether or not the channel is added), over-fetched `search` when `since`/`until` is set, and applied `transform_public_result()`. |
| `agent_reach/runtime/cli.py` | Deduplicated `--backend` argparse choices via `dict.fromkeys(...)` so `public-web` is not listed twice for `linkedin search`. |
| `agent_reach/channels/linkedin.py` | Added `search` and `posts` actions, Snowflake timestamp decoding (`activity`, `share`, `ugcPost`), `--since`/`--until` parsing and filtering, `_profile_url()` validation, `transform_public_result()`, and `_search_posts()` direct-call shim. |
| `agent_reach/runtime/onboarding.py` | Updated LinkedIn capability descriptions and set `auth_actions["linkedin"]` to `["posts", "jobs", "read"]` (excluding public-only `search`). |
| `agent_reach/skill/references/capabilities.md` | Documented `search` and `posts` capabilities and limits. |
| `README.md`, `docs/README_en.md` | Updated the LinkedIn row in the supported platforms tables. |
| `tests/test_public_first.py` | Added unit tests for Snowflake decoding (`activity`, percent-encoded URN, `share`, `ugcPost`), `search` single-call routing (unadded and added), over-fetch and time filtering, invalid time bounds, relative `24h` filter, `only_backend="opencli"` rejection, `capability_summary` auth exclusion, and `posts` profile URL validation / `posted_at` handling / empty time-window `NOT_FOUND`. |
| `docs/linkedin-posts.md` | Added this change summary and usage guide. |

## Limitations

- `linkedin search` relies on `public-web` (Exa hosted `web_search_exa`) because upstream `@jackwener/opencli` does not expose a keyword post-search subcommand and Agent Reach does not maintain custom DOM/API scrapers (`docs/cloakbrowser.md`). It returns publicly indexed posts only and filters timestamps after fetching, so narrow windows (like `24h`) may return fewer than `--limit` results.
- `linkedin posts` depends on the logged-in LinkedIn session in the shared Reach browser and the visible posts loaded by upstream OpenCLI (`--profile-url`, `--limit`).
- Release tagging still requires real CLI acceptance (or a waiver) recorded via `python3 scripts/record_release_acceptance.py --only linkedin` and checked by `scripts/check_release_acceptance.py`.

## Verification

- `agent-reach linkedin search "ai agents" --limit 5` — `ok: true`, `backend: "public-web"`, 5 posts with exact Snowflake timestamps.
- `agent-reach linkedin search "ai agents" --limit 5 --since 30d` — `ok: true`, `backend: "public-web"`, over-fetched 20 posts (`matched: 8`, `dropped_out_of_range: 12`, `dropped_undated: 0`), sorted newest-first.
- `agent-reach linkedin posts --limit 3` — `ok: true`, `backend: "opencli"`, 3 live posts with engagement metrics (this live test also surfaced `urn:li:share:<id>`, which was added to `_ACTIVITY_ID_RE`).
- `./test.sh` — `channels OK: 14`, `doctor OK`, `762 passed in 22.31s`.
- Direct check confirming `urn:li:share:`, `urn:li:ugcPost:`, and `-ugcPost-` URLs decode to the exact UTC timestamp (`2026-03-08T09:45:12Z` for `7436346274829783040`).
