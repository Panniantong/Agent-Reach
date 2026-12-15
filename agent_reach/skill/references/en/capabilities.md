# Capability scope

Read this when the user asks what can be fetched or how complete a result is, or when you need to judge completeness. The table lists declared capabilities; it does not mean every network, account and piece of content has been tested.

## Three levels

- **Public, worth trying**: the agent's own web tools, native tools or public APIs may already be enough for the task, with no browser install or login. Answer from the evidence actually obtained.
- **Added by Reach**: the actions the current release declares; see `agent-reach channels`. When setup is needed, first reuse the session saved in the dedicated browser; the user logs in themselves only when the chosen path actually requires it.
- **Verified on this machine**: only the specific actions that recently passed acceptance on this machine; installing, saving a session and reaching the network are not business acceptance.

## Channels in this release

| Channel | Public path worth trying | What Reach adds, and its limits |
|---|---|---|
| GitHub | Public repos, README, issues/PRs | Repo search, reading repos/issues/PRs and the comments returned; private access is judged separately |
| YouTube | Search, titles, descriptions; native tools may get some comments and subtitle text | search/read/subtitle/transcribe; no unified comments action yet; a track list is not subtitle text, and without subtitles transcription depends on the matching tool |
| Bilibili | Search, descriptions; some public APIs return comments with parent and child IDs | search/read/hot/subtitle; no unified comments action yet; subtitles vary by video and access path |
| Reddit | Search, post text, some comments; some public JSON includes parent and child IDs | Browser search/read/subreddit; login depends on the chosen path; no complete comment tree or all replies guaranteed; no posting comments |
| X/Twitter | Public single posts found by search; some official public embeds return the full text | search/profile/tweets/thread; a readable single post does not mean the reply stream is readable; no complete comment tree guaranteed |
| Xiaohongshu | Public lists or indexes may have note ID, author and title; do not guess empty fields | search/read/comments; text descriptions, top-level comments and replies already loaded; not all comments guaranteed; no claims of understanding images or video |
| Instagram | Some indexes and shallow profile information; an HTML app shell is not a post | search finds users, profile for a profile page, posts for a given user's post descriptions; no unified comments action; no claims of understanding images or video |
| Facebook | Some index or HTML summaries; summaries may be truncated | search/profile; no unified detail or comments action; do not treat a search summary as the full text |
| LinkedIn | Search public jobs, read public job descriptions | jobs/read try the public web first; only an explicit opencli choice goes through the site directly; not every job is guaranteed readable |
| BOSS | Search indexes may have job summaries | search/read job lists and descriptions; do not guess numbers from encoded salaries; detail fallbacks follow the channel's declaration |
| V2EX | Topics, post text and public replies | hot/node/read/user; the scope is what this response returns; hidden or missing replies are not guaranteed |
| Xueqiu | Some public quotes and index information | quote/search/hot_posts/hot_stocks; quote and community paths are accepted separately |
| Web | The agent's own search/read | Reach web search/read is an anonymous fallback; summaries, page shells and verification pages are not complete text |
| Xiaoyuzhou | Episode page title and description | transcribe turns a whole episode into text; needs a Groq key from the user (`agent-reach configure groq-key`) |

After login, describe capabilities as "can enable/try the browser actions above", not "supports all comments after login". When the user skips login, deliver the public evidence you have.
