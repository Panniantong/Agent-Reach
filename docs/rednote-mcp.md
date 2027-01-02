# Research RedNote buyer complaints in Claude and cross-check YouTube

[简体中文](rednote-mcp.zh.md) · [Compare Cloud and local setup](https://agent-reach.ai/compare/cloud-vs-local)

Claude can use **Agent Reach Cloud** as a hosted MCP server to search Xiaohongshu (RedNote) and YouTube without installing a local server. A single connection covers both platforms. The kinds of links you can read differ.

| What you want | Choose | What you manage |
| --- | --- | --- |
| Run the tools on your own machine | [The open-source toolkit](README_en.md) | Local installation and any platform sign-in a channel requires |
| Work in a Claude client that supports remote MCP | [Cloud MCP](https://agent-reach.ai/guide#web) | Add `https://agent-reach.ai/mcp/` as a connector and approve OAuth in your browser |
| Run the workflow inside your application | [Cloud HTTP API](https://agent-reach.ai/guide#http) | Store an API key in your application and use `POST /v1/search` and `POST /v1/read` as needed |

Cloud charges by usage. Keep API keys out of chat. Connector OAuth tokens work only with MCP.

## Check both platforms without running a paid search

Open the public catalogs for [RedNote](https://agent-reach.ai/v1/capabilities?platform=xiaohongshu&limit=3) and [YouTube](https://agent-reach.ai/v1/capabilities?platform=youtube&limit=3). No sign-in is required. Find `search` and `read` in `standard_tools` and inspect the `target_kinds` on the read entry. These links show a limited sample of native calls.

| Platform identifier | Search tool | Read targets |
| --- | --- | --- |
| `xiaohongshu` | `search` | A post (`post`), creator feed (`profile_feed`) or ranking (`ranking`) |
| `youtube` | `search` | A video (`video`) |

If Claude is already connected, try this prompt.

> Use only free Agent Reach Cloud account and capability checks. Look up xiaohongshu and youtube separately. Show the search option, supported read targets and any current prices you can verify for each platform. Mark missing prices as unknown. Stop there. Do not run a search, fetch content or start a task.

If an operation is missing, check the [platform guide](https://agent-reach.ai/guide/platforms) and your account access. A listing alone cannot guarantee that a particular URL will return content.

## Did the buyer actually receive a refund?

The author of [one RedNote post](https://www.xiaohongshu.com/explore/6afd6416000000002a00ddae) decided to return a floor washer because washing the tank took too much effort. A [case review on December 22, 2026](https://agent-reach.ai/platforms/xiaohongshu?utm_source=github&utm_medium=docs&utm_content=rednote_mcp#sample-evidence) covered 15 top-level comments on that post. The evidence supports an intent to return the machine. The refund is unconfirmed.

Both steps below can incur charges. Check your quote and agree on a budget first. Use one transport per operation to avoid submitting the same work twice.

1. **Skip search if you have the post URL.** Otherwise pass these arguments to Cloud’s `search` tool. The query asks about regretting a floor washer purchase. Choose a relevant result and save its original `url`.

```json
{"query":"洗地机 后悔","platforms":["xiaohongshu"],"max_charge_micro_usd":35000}
```

2. **Read the original post and visible comments.** Pass these arguments to Cloud’s `read` tool, replacing the example URL in `target` as needed. See the [request and billing details](https://agent-reach.ai/platforms/xiaohongshu#rednote-api).

```json
{"target":"https://www.xiaohongshu.com/explore/6afd6416000000002a00ddae","include_comments":true,"include_transcript":false}
```

The 35,000 micro-USD cap ($0.035) applies to that search alone. Reading a post with comments costs extra. If a request has an unknown outcome, check its status before retrying.

Keep the post URL, speaker’s role and review date. Cite an individual reply URL only if the source supplies one. Otherwise record the parent comment ID and the position of the reply. A row number cannot substitute for an ID. Mark missing replies as unknown. Check [parameters and prices](https://agent-reach.ai/platforms/xiaohongshu#rednote-fields) before requesting another page.

To cross-check YouTube, search for the same model separately and keep the video URL and publisher. Report the reviewer’s experience separately from a buyer’s follow-up. If you choose a cross-platform trend scan, [a charge can apply](https://agent-reach.ai/pricing) even when only some platforms return results.
