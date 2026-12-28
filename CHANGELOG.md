# Changelog / 更新日志

All notable changes to this project will be documented in this file.

本项目的所有重要变更都会记录在此文件中。

---

## Unreleased / 未发布

中文：

- YouTube 语音转文字现在可以手动选 OpenRouter。已配置 Groq 时用 Groq，否则用 OpenAI。
- 音频会离开本机。OpenRouter 从 DeepInfra、Together 和 Groq 中选一家处理音频。请先了解[数据如何处理](https://openrouter.ai/docs/guides/privacy/provider-logging)和[哪些服务商能收到音频](https://openrouter.ai/docs/guides/routing/provider-selection)。
- 超过 10 分钟的音频会分段发给 OpenRouter。每段都可能收费。

English:

- YouTube transcription can now use OpenRouter. It uses Groq when configured, otherwise OpenAI.
- Audio leaves your device. OpenRouter chooses DeepInfra, Together or Groq to process it. First check [how your data is handled](https://openrouter.ai/docs/guides/privacy/provider-logging) and [who can receive it](https://openrouter.ai/docs/guides/routing/provider-selection).
- Agent Reach sends audio longer than 10 minutes to OpenRouter in parts. You may be charged for each part.

中文（技术细节）：
- `auto` 有 Groq Key 时只用 Groq，没有 Groq Key 时只用 OpenAI。一次失败后不会自动换服务商。只有指定 `--provider openrouter` 才会用 OpenRouter。服务商无效或缺少密钥时，在下载音频前报错。
- 新增 `openrouter_api_key` 和 `OPENROUTER_API_KEY`。运行 `agent-reach configure openrouter-key` 时，按提示输入密钥（输入时不显示），或通过 `--stdin` 传入。不要把密钥写进命令参数或发到聊天里。
- OpenRouter 转录需要付费，默认使用 OpenAI 开源的 `openai/whisper-large-v3`。OpenAI 不在 OpenRouter 上托管这个模型。请求采用兼容 OpenAI 的 multipart 格式。OpenRouter 文档注明，上游处理每个请求的时限为 60 秒。因此，超过 10 分钟的音频会分段依次发送，每次请求都可能收费。每次上传最多 24,000,000 字节。总时长和分段数上限仍为 4 小时和 24 段。
- 可重试的转录失败会让所选服务商短暂停用，即使失败发生在 YouTube 下载阶段。其他服务商和 YouTube 的其他操作不受影响。OpenRouter 返回 429 时，按报错提示中的秒数等待，最长一小时；没有可用的等待时间时等一分钟。OpenRouter 的密钥或余额有问题时不会暂停，修复后可立即重试。
- `yt-dlp` 和 `ffmpeg` 的报错保留原文，密钥会被遮盖。OpenRouter 报错时绝不显示响应正文。Groq 和 OpenAI 的报错仍会显示一小段已隐去敏感信息的响应。
- 上传时使用私有临时目录，限制等待时间和响应读取量，禁止重定向。请求去向、日志记录、数据保留和训练政策取决于 OpenRouter 账号设置和实际处理音频的服务商。本次变更不承诺零数据保留。尚未连接 OpenRouter 实测。

English (technical):
- `auto` uses only Groq when its key is configured, or only OpenAI when no Groq key is configured. It never switches providers after a failure. OpenRouter requires `--provider openrouter`. Agent Reach rejects invalid providers and missing keys before downloading audio.
- Added `openrouter_api_key` and `OPENROUTER_API_KEY`. Use the hidden prompt in `agent-reach configure openrouter-key` or pass the key via `--stdin`. Never put a key in a command argument or chat.
- The paid OpenRouter option defaults to `openai/whisper-large-v3`, an open-source model from OpenAI. OpenAI does not host this model on OpenRouter. Requests use the OpenAI-compatible multipart format. OpenRouter documents a 60-second upstream processing limit per request. Agent Reach therefore splits audio longer than 10 minutes and sends the parts in order. Each request may incur a charge. Each upload is capped at 24,000,000 bytes. The existing limits of 4 hours and 24 chunks still apply.
- A retryable transcription failure briefly pauses the selected provider, even when the YouTube download failed. Other providers and other YouTube actions keep working. For an OpenRouter 429, wait the seconds shown in the error hint, up to one hour. If no usable wait is given, wait one minute. OpenRouter key or credit problems cause no pause. You can retry immediately after fixing them.
- `yt-dlp` and `ffmpeg` errors show the tools' own messages with keys redacted. OpenRouter errors never show the response body. Groq and OpenAI errors still include a short, redacted excerpt.
- Agent Reach uses private temporary directories for uploads. It limits wait times and response sizes and refuses redirects. OpenRouter account settings and the serving provider determine routing, logging, retention and training policies. This change does not claim zero data retention. This integration has not been tested against the live OpenRouter service.

## [1.6.3] - 2026-12-22

中文：

- YouTube 字幕不再默认先抢机器翻译，避免频繁触发限流；点开播放列表里的视频链接，也只读你给的那一条，避免为展开整个列表而超时或拿错字幕。
- 网页阅读器遇到限流时会自动改用备用通道，不影响全网搜索；目标网页返回 404 时不再当成成功内容返回。
- GitHub 的文件、目录和发布页链接可以直接用 `read` 读取；Reddit 被网络封锁时的提示页不再被当成帖子正文。
- 雪球现在可以正常查沪市 ETF（如 `510300`）和美股分类股、OTC 股票（如 `BRK.B`、`NSRGY`），生成的雪球链接也不再出错。
- 在禁止修改文件权限的沙箱里，只要目录本来就仅本人可读写，查询和保存配置都能正常完成；子命令加 `--help` 会直接给出用法；专用浏览器启动失败或更新清理后，报错更清楚、能自动修复。

English:

- YouTube subtitles now prefer human and spoken-language tracks instead of rushing to machine translations that quickly hit rate limits, and video links opened from a playlist now read only that video instead of timing out on the whole list.
- When Jina Reader hits its own rate limit, web reads now fall back to Exa without pausing web search; pages whose target HTTP 404/410 status is reported by Jina are now returned as not found instead of successful content.
- GitHub file, directory, and release links now fall through to the web reader instead of failing with a bad-input error, and Reddit network-security block pages are no longer returned as post content.
- Xueqiu quotes now route Shanghai ETFs (such as `510300`) correctly and preserve US share classes and OTC symbols (such as `BRK.B` and `NSRGY`) with valid Xueqiu links.
- Commands and config saves now work in sandboxes that refuse `chmod` when directory modes are already private; subcommands answer `--help` with usage; dedicated browser launch failures keep Chrome's real error and pruned CloakBrowser launchers reinstall automatically.

中文（技术细节）：
- YouTube：字幕改为先拉取元数据选出一条最佳轨道再下载，优先级为人工字幕 → 原声自动字幕 →（默认语言列表下）视频原声语言 → 机器翻译；保留 yt-dlp `--lang` 正则/排除语法并在联网前校验（无论视频有无字幕，非法表达式均报 `BAD_INPUT`），两次 `yt-dlp` 调用共享同一 30 秒默认超时预算（#958）；读取与字幕请求加入 `--no-playlist`，避免 `watch?v=...&list=...` 展开整个列表（#942）。
- 网页与 Reddit：Jina Reader 返回 HTTP 429 时仅暂缓 Jina 后端并回退 Exa，不再暂停 `web search`（#943）；识别 Jina 返回正文的页头警告中的目标站 404/410 状态并返回 `NOT_FOUND`，不误伤正文引用（#1026）；在共用网页读取路径（Jina 及 Exa 新旧两种返回格式）中识别新旧版 Reddit 网络封锁页并报 `PLATFORM_BLOCKED`，仅限定 `reddit.com`/`redd.it` 域名，提示语仅说明当前网络被拒（#965）。
- GitHub：不支持的 `github.com` 路径（文件、目录、Release、PR Files 等）在 `read` 分派时转交网页阅读（#935）；目标解析拒绝纯点号段（如 `../zen`），在发请求前返回 `BAD_INPUT`（#1059）。
- 雪球：裸 6 位代码以 `5` 开头（沪市基金/ETF）路由到 `sh`（#984）；腾讯美股回包仅剥离市场后缀 `.N`/`.OQ`/`.AM`/`.PS`，保留 `BRK.B` 等分类股后缀并修复 `NSRGY` 等 OTC 链接（#945）。
- 沙箱与命令行：目录或临时文件权限已是 `0700`/`0600` 时跳过多余 `fchmod`，配置写入同步处理，权限过宽或无法确认时仍拒绝写入（#884）；子命令及渠道支持 `-h`/`--help`，尊重 `--` 后的字面参数，并对未知命令、未知动作及 `channels` 未知渠道名保持 `BAD_INPUT`（#850）。
- 专用浏览器与 B 站：系统 Chrome 启动失败时保留 stderr 报错且空 `watcher.log` 不再抛 `IndexError`（#1015）；检测到旧状态指向已被 `update` 清理的 CloakBrowser 启动程序时触发重装或系统 Chrome 回退（#982）；B 站 `read` 体检样本替换为已在国内直连与海外出口验证通过的 `BV1xx411c7mD`，字幕体检旧样本未更换（#1052）。
- 本版发布前已真实测通 25/40 个动作；以下 15 项经维护者批准随本版豁免发布：X（4 项，测试机登录失效）、Instagram（3 项，测试机未登录）、小红书（3 项，测试机登录失效）、雪球社区热帖与热门股（2 项，无有效社区会话，行情与搜索已测通）、Reddit 搜索与版块（2 项，测试出口触发站内 JSON 403 网络安全拦截，帖子读取已测通）、Facebook 搜索（1 项，公开词实测上游无数据，主页读取已测通）。

English (technical):
- YouTube: `subtitle` now fetches metadata first and downloads a single chosen track in priority order—manual subtitles, spoken-language auto captions, the video's spoken language when using the default `--lang`, then machine translations—keeping yt-dlp `--lang` pattern/exclusion syntax, validating patterns before any network call (`BAD_INPUT` whether or not the video has subtitles), and sharing one default 30s timeout budget across both `yt-dlp` calls (#958); `read` and `subtitle` pass `--no-playlist` so `watch?v=...&list=...` links target only the linked video (#942).
- Web & Reddit: HTTP 429 from Jina Reader now pauses only the Jina backend and falls back to Exa without pausing `web search` (#943); target HTTP 404/410 warnings in the Jina response header block before `Markdown Content:` return `NOT_FOUND` without false-matching quoted text in the body (#1026); both new and old Reddit network-security block pages are rejected as `PLATFORM_BLOCKED` in the shared web readers (Jina and both old/new Exa formats) strictly for `reddit.com`/`redd.it` URLs, with the hint scoped to the refused network (#965).
- GitHub: unreadable `github.com` paths (blob, tree, releases, PR files) fall through to the web reader in `read` (#935); dot-only owner/repo segments (such as `../zen`) are rejected as `BAD_INPUT` before any request is sent (#1059).
- Xueqiu: bare 6-digit codes starting with `5` (Shanghai ETFs/funds) route to `sh` (#984); Tencent US symbols strip only venue suffixes (`.N`, `.OQ`, `.AM`, `.PS`), preserving share classes such as `BRK.B` and fixing OTC links such as `NSRGY` (#945).
- Sandbox & CLI: skip redundant `fchmod` when private directories (`0700`) or temp files (`0600`) already have the exact mode, including config saves, while still failing closed on overly open or unreadable directories (#884); subcommands and channels answer `-h`/`--help` while treating flags after `--` as literal arguments and keeping `BAD_INPUT` for unknown commands, actions, and `channels <unknown>` (#850).
- Browser & Bilibili: preserve Chrome's stderr on launch failures and avoid `IndexError` on empty `watcher.log` (#1015); trigger reinstall/fallback when saved browser state points at a CloakBrowser launcher pruned by `update` (#982); replace the Bilibili `read` live-test sample with `BV1xx411c7mD` (verified on tested domestic and overseas exits; `subtitle` fixture unchanged) (#1052).
- 25 of 40 actions passed real acceptance before release; 15 shipped with maintainer approval: X (4 actions, test login expired), Instagram (3 actions, no login), Xiaohongshu (3 actions, test login expired), Xueqiu community hot_posts/hot_stocks (2 actions, no community session; quote/search passed), Reddit search/subreddit (2 actions, site JSON HTTP 403 network-security block from test exit; read passed), Facebook search (1 action, upstream returned no data across tested public queries; profile passed).

---

## [1.6.2] - 2026-12-12

中文：

- 修好了几处安全问题：B站只打开真正的 B站短链接，不会再被借道去打开你电脑上的文件或内网地址；B站登录只用 Agent Reach 自己存的那一份，不会去读你自己浏览器里的登录。感谢一位私下报告问题的安全研究者。
- 11 月以来新装时专用浏览器装不上、只能退回用电脑上的 Chrome，这个问题修好了；之前没装上的，让 AI 重新装一次专用浏览器就行。
- B站扫码后其实没存下登录、领英中文页面查不到职位、雪球查不到北交所股票、YouTube 字幕内容缺失、V2EX 偶尔超时，这些都修好了。
- Windows 上不再弹出黑色窗口；中文 Windows 上输出不再乱码。

English:

- Several security issues are fixed: Bilibili opens only real Bilibili short links, so a crafted link can no longer make it open files on your computer or addresses on your local network; Bilibili login uses only Agent Reach's own saved login and never reads the logins in your own browser. Thanks to a security researcher who reported these privately.
- Since November, fresh installs of the dedicated browser failed and fell back to the Chrome on your computer. This is fixed; if yours didn't install, ask your AI to set up the dedicated browser again.
- Fixed: a Bilibili QR login that saved nothing, LinkedIn jobs on Chinese pages, Beijing exchange stocks on Xueqiu, missing YouTube subtitle text, and occasional V2EX timeouts.
- On Windows, no more black console windows popping up, and output no longer gets garbled on Chinese Windows.

中文（技术细节）：
- 安全（#1024）：B站 `b23.tv` 短链只解析 http(s) 且主机正好是 `b23.tv` 的链接，`file://`、本机和内网地址一律拒绝；bili-cli 运行时挡掉 browser-cookie3，只用 `~/.agent-reach/` 里存的登录（之前 Windows 上它能读到用户自己浏览器的 Cookie）；连接专用浏览器时只连我们自己的本机调试端口。
- 专用浏览器：CloakBrowser 安装时限定 `playwright<1.65`（cloakbrowser 0.6.3 用到的接口在 1.65 里删了）；已装坏的运行 `agent-reach browser setup --retry-cloak` 会自动修好（#1024）。安装超时时保留诊断信息（#899）。
- B站：扫码登录后上游存下的是空凭据时，从已连接的浏览器里复用 B站登录；复用不了时提示里点明上游问题 bili-cli#32（#914）。
- 领英、Instagram：测试并使用 OpenCLI 2.0.3，领英中文页面能查职位；Instagram 只在确实没登录时才要求登录（#934）。
- 雪球：920 开头的代码归到北交所（#924）；帖子先解码 HTML 实体再截断（#779）。
- YouTube：保留字幕原文、去掉字幕里的元数据（#864）；设置了 `SSL_CERT_FILE` 时 yt-dlp 也用它，公司代理后面能用（#849）。
- V2EX：urllib 超时后用系统 curl 重试一次（#902）。
- GitHub：仓库没有 README 时仍返回仓库信息（#908）。
- Windows：子进程窗口保持隐藏（#898）；输出编码不是 UTF-8 时 JSON 仍然正确（#911）；登录时的交互子进程强制 UTF-8（#925）。
- 说明书：会话里已经挂了 Agent Reach MCP 时直接用它（#1021）；新增 `agent-reach skill unlink`，之后安装和更新不再重新链接这个目录（#851）；Hermes 的说明书链接到它真正读取的位置（#878）。
- 其他：改了专用浏览器端口后马上能用，不用再等暂停结束（#918）；公开优先的请求不再重复发（#916）；更新时安装后的新版本设置失败会如实报告（#863）；状态台账损坏时能自动恢复（#905）；配置文件格式不对时拒绝保存（#745）；`--` 之后的 `-v` 等参数按原样传递（#840）。
- 本版发布前已真实测通 25/40 个动作；以下未在发布机上测通，经维护者批准随本版发布：X（测试账号登录失效）、小红书（登录失效）、YouTube 读视频、字幕和转文字（测试网络被 YouTube 拦截）、Reddit 看版块（上游返回网页而不是数据）、Instagram（未登录）、小宇宙转文字（未配 Key）。

English (technical):
- Security (#1024): Bilibili resolves `b23.tv` short links only when they are http(s) and the host is exactly `b23.tv`; `file://`, loopback and intranet targets are refused. bili-cli runs with browser-cookie3 blocked, so it uses only the login saved under `~/.agent-reach/` (on Windows it could previously read the user's own browser cookies). The dedicated browser connection follows only our own loopback debugging port.
- Dedicated browser: CloakBrowser installs with `playwright<1.65` (cloakbrowser 0.6.3 imports an API removed in 1.65); broken installs are repaired by `agent-reach browser setup --retry-cloak` (#1024). Install timeouts keep their diagnostics (#899).
- Bilibili: when the upstream QR login saves an empty credential, the Bilibili login is reused from a connected browser session; if that is not possible, the hint names upstream bili-cli#32 (#914).
- LinkedIn, Instagram: OpenCLI 2.0.3 is tested and used, so LinkedIn jobs work on Chinese pages; Instagram asks for a login only when it is missing (#934).
- Xueqiu: codes starting with 920 go to the Beijing exchange (#924); posts decode HTML entities before truncation (#779).
- YouTube: subtitle cue text is kept and metadata dropped (#864); yt-dlp honours `SSL_CERT_FILE`, so it works behind TLS proxies (#849).
- V2EX: a urllib timeout is retried once with the system curl (#902).
- GitHub: repository metadata is returned when the repo has no README (#908).
- Windows: child consoles stay hidden (#898); JSON output stays correct when stdout is not UTF-8 (#911); interactive login child processes use UTF-8 (#925).
- Skill: use the Agent Reach MCP directly when it is mounted in the session (#1021); new `agent-reach skill unlink` so setup and update stop re-linking a folder (#851); the Hermes skill is linked where Hermes reads it (#878).
- Other: after changing the browser port, browser channels work right away instead of staying paused (#918); public-first requests are not sent twice (#916); update reports a failed setup in the installed copy (#863); a non-object state ledger is recovered (#905); malformed YAML is rejected before saving config (#745); literal `-v` style flags after `--` are passed through (#840).
- 25 of 40 actions passed real acceptance before release; these shipped untested with maintainer approval: X (test login expired), Xiaohongshu (login expired), YouTube read, subtitles and transcribe (test network blocked by YouTube), Reddit subreddit (upstream returns HTML), Instagram (no login), Xiaoyuzhou transcribe (no key).



## [1.6.1] - 2026-11-01

中文：

- 全网搜索、Reddit、小红书、B站在 1.6.0 里会出现的几种"明明能查却报错"或"显示成功但内容是空的"，这版都修好了。
- 电脑上别的软件占用了浏览器端口时，可以换一个端口，不用关掉那个软件。
- 复制登录失败时会如实告诉你，不再假装成功。
- Windows 上小红书带特殊符号的链接能正常打开了。

English:

- Several 1.6.0 cases where web search, Reddit, Xiaohongshu or Bilibili failed although the content was reachable, or reported success with empty content, are fixed.
- When another program on your computer uses the browser port, Agent Reach can use a different one; you don't have to close that program.
- A login copy that fails now says so instead of reporting success.
- On Windows, Xiaohongshu links with special characters open correctly.

中文（技术细节）：
- 全网搜索：请求统一带上 `agent-reach/<版本号>` 标识，避免被 Exa 的防护拦截（#877）。
- Reddit：站内工具临时失败（比如返回网页而不是数据）时，自动改用公开网页搜索和阅读（#880）。
- 小红书：适配 OpenCLI 2.0 的返回格式，阅读不再"成功但内容全空"；搜索和评论没有结果时也不再返回一条空数据（#861、#895）。
- B站：扫码后如果没存下有效登录，不再显示登录成功；提示改为运行 `agent-reach login bilibili`（#866、#883）。
- 专用浏览器端口可以改：`agent-reach configure browser-port <端口>`，9222 被别的软件占用时用（#848）。
- 复制登录：浏览器后台程序没开时不再记一次"复制了 0 条"；手动 `login <渠道> --import-existing` 一条都没复制到时会明确报错（#879）。
- Windows：链接里带 `&` 的小红书笔记能正常阅读和查看评论（#860）。

English (technical):
- Web search: every request identifies itself as `agent-reach/<version>`, so Exa's Cloudflare front no longer blocks it (#877).
- Reddit: when the site tool fails transiently (for example it returns HTML instead of data), search and read fall back to the public web (#880).
- Xiaohongshu: OpenCLI 2.0 results are mapped, so read no longer succeeds with empty fields; search and comments no longer return one empty row when there are no results (#861, #895).
- Bilibili: a QR login that saved no usable credential is no longer reported as success, and the hint now says `agent-reach login bilibili` (#866, #883).
- The dedicated browser's port is configurable with `agent-reach configure browser-port <port>`, for when another tool holds 9222 (#848).
- Login reuse: no "copied 0 cookies" record when the browser bridge is down; an explicit `login <channel> --import-existing` that copies nothing now fails clearly (#879).
- Windows: Xiaohongshu note links containing `&` can be read and their comments loaded (#860).



## [1.6.0] - 2026-10-23

中文：

- 从旧版升级：把"帮我更新 Agent Reach"那句话发给你的 AI 就行。你的密钥和设置都保留，旧版程序会自动删掉。
- 加一个平台只要说一句，需要的软件都会自动装好，不需要管理员密码；你只需要登录或者填一个 Key。
- 小红书、推特这类要登录的平台，改用 Agent Reach 自己的专用浏览器，不弹窗、不占用你的浏览器；多个 AI 可以同时查。
- RSS 订阅和 Exa 全网搜索合并进了"网页"。以后有新版本，AI 会用大白话告诉你改了什么，你同意了才更新。

English:

- Upgrading from an older version: just send your AI the "update Agent Reach" sentence. Your keys and settings are kept, and the old program is removed for you.
- Adding a platform takes one sentence. Everything it needs is installed for you, with no admin password; you only log in or enter a key.
- Platforms that need a login, such as Xiaohongshu and X, now use Agent Reach's own browser in the background, never yours, and several AIs can search at once.
- RSS and Exa search are now part of "web". When a new version is out, your AI tells you in plain words what changed and updates only if you say yes.

1.6 is a rebuild. Agents call one command, `agent-reach`; everything Agent Reach installs or stores lives under `~/.agent-reach/`.
1.6 是重构版本：Agent 只调一个命令 `agent-reach`，Agent Reach 装的、存的东西全部在 `~/.agent-reach/` 下。

中文（技术细节）：
- 本版发布前已真实测通 28/40 个动作；以下未在发布机上测通，经维护者批准随本版发布：Reddit（测试网络被拦）、Instagram（限流）、B站字幕、LinkedIn、雪球热帖热股（未登录）、小宇宙（未配 Key）。
- 修复未登录 gh 阻断公开 API、公开行情触发浏览器、错误认证提示和未登记缓存清理；临时音频/字幕保存在 Reach 内。BOSS 站内搜索优先官方 OpenCLI，JD 上游适配故障单列；PR 与发版均检查真实验收和待验状态。
- CLI 对已声明的公开搜索/阅读先复用网页工具，成功后不准备浏览器；结果标注来源和内容范围，站内路径明确要求认证时才提示登录。可指定后端保留原有站内能力。
- 浏览器渠道共用一份登录，闲置十分钟自动关闭，下次使用自动打开。
- 添加渠道自动准备工具；删除时只清理该网站的登录。默认平台也能去掉，去掉后更新不会再加回来。
- 更新时，有已测版本的工具保持在已测版本，其他工具用兼容范围内的最新版。
- 公开内容继续先读，不强制登录；安装后用简短表格说明能查什么。
- 保留小宇宙转录；去掉额外模型配置和重复的网站抓取实现。
- Bridge 随专用浏览器管理；按真实页面操作计时、定期保存登录。清理失败保留渠道，卸载只删台账文件。发布前必须有渠道真实验收。
- 查询默认无头，优先只读复用本机已有的站点登录；显窗登录与无头查询共用配置。B站字幕、雪球社区自动同步登录，BOSS JD 使用上游浏览器接口。缺失接口和限流不再误报为需要重登。
- 专用浏览器按扩展保存在它自己配置里的编号识别，不会再把用户日常的 Chrome 认成专用浏览器；登录窗口开着时查询不再把它收掉。
- 浏览器渠道可以并行查询：同一平台最多 2 条、合计 4 条同时跑，多出来的排队而不是立刻报"正忙"；登录窗口、退出登录等操作等正在跑的查询结束再做。
- 没登录时报"需要登录"而不是"上游工具坏了"：雪球社区（错误码 400016）、B站字幕（没有 B站登录）、LinkedIn（专用浏览器里没有 LinkedIn 登录）。
- 从 1.5 升级更顺：安装和更新合成一份 install.md，先看版本再分流（旧版指向的 update.md 转到它）；`agent-reach update` 遇到 pip/pipx 装的旧版会自己换成 uv 安装；`setup` 删掉旧版 Agent Reach 程序（只删它自己，不动其他工具），安装汇报说明保留了什么、变了什么、以前用过哪些渠道可以加回来。安装地址改为始终指向最新正式版。
- 平台出错时，报错原话和自带的处理建议原样交给 AI，由 AI 用平台名告诉用户哪个平台暂时有问题；不再用 Reach 自己编的建议覆盖（"要登录"仍给 Reach 自己专用浏览器的登录步骤）。

English (technical):
- 28 of 40 actions passed real acceptance before release; these shipped untested with maintainer approval: Reddit (test network blocked), Instagram (rate limited), Bilibili subtitles, LinkedIn, Xueqiu hot posts/stocks (no login), Xiaoyuzhou (no key).
- Browser channels share one profile, close after ten idle minutes and reopen on demand.
- Adding a channel prepares its tools; removal clears only that site's login. Default platforms can be removed and updates won't add them back.
- Updating keeps tools that have a tested version at that version; other tools get the newest version inside their supported range.
- Public content remains public-first, with a compact capability receipt.
- Keep Xiaoyuzhou transcription; remove the extra planner and duplicate site extraction.
- Reuse existing local site sessions read-only; queries default to headless, with a visible window for human login.
- The dedicated browser is identified by the id its extension saves inside its own profile, so the user's own Chrome is never mistaken for it; a query no longer closes an open login window.
- Browser channels run queries in parallel: up to 2 per platform and 4 in total, with the rest queued instead of failing BUSY at once; login windows, logout and browser setup wait for running queries.
- Report NEED_LOGIN instead of UPSTREAM_BROKEN when not logged in: Xueqiu community (error 400016), Bilibili subtitles (no Bilibili login), LinkedIn (no LinkedIn login in the dedicated browser).
- Smoother upgrade from 1.5: install and update share one guide, install.md, which checks the version first (update.md, where 1.5 sends users, points to it); `agent-reach update` moves a pip/pipx install to uv by itself; `setup` removes the old Agent Reach program (only Agent Reach itself) and the install report explains what was kept, what changed and which old channels can be added back. Install URLs always point at the latest release.
- Upstream errors reach the agent unchanged (the original message and help); the agent tells the user which platform is temporarily unavailable, by platform name. Reach no longer replaces them with its own advice (NEED_LOGIN still gives Reach's dedicated-browser login steps).

### ✨ New / 新增

- **Unified entry / 统一入口**: `agent-reach <channel> <action>`, `agent-reach read <url>`, `agent-reach channels`. One JSON envelope per call, unified error codes with hints, per-call timeout, automatic fallback to the next backend.
- **Management / 管理命令**: `setup`, `add` / `remove <channel>`, `login` / `logout <channel>`, `doctor`, `check`, `skill`, `skill link <dir>`, `update`, `configure`, `uninstall`.
- **One-step setup / 一步装好**: `setup` adds every default channel through the same path as `add` (bili-cli goes into `~/.agent-reach/tools/`) and reports what works, which AIs can read the skill, optional channels and optional logins. / `setup` 用和 `add` 同一套逻辑开启全部默认渠道，并汇报哪些能用、哪些 AI 能读到 skill、可选渠道和可选登录。
- **Skill placement / skill 放置**: one real copy at `~/.agents/skills/agent-reach/SKILL.md` (read directly by Codex, OpenCode, Cline, Warp, Zed); a link to it in the skill folder of Claude Code, OpenClaw, Hermes, Cursor, Gemini CLI, GitHub Copilot and Windsurf when installed (a copy where links are not allowed, e.g. Windows). `agent-reach skill link <dir>` covers any other AI. / 只放一份真文件，其他 AI 的 skill 目录里放指向它的链接（链接：一个指向原文件的快捷方式）。
- **Private upstream installs, tested versions / 上游私有安装，用已测版本**: tools go into `~/.agent-reach/tools/`; the user's own copies are untouched. Tools with a declared tested version install at that version, and `update` keeps them there; other tools install the newest version inside `floor` and `exclude`, which also define acceptable existing tools. `state.json` records the version actually installed and `doctor` shows it. Single-instance tools (OpenCLI) reuse the user's copy; if it is outside the supported versions, it is upgraded only with `--allow-upgrade`. / 有已测版本的工具装已测版本，`update` 也保持不变；其他工具用兼容范围内的最新版；doctor 显示实际版本。
- **`add` gives a finished result / `add` 一步到位**: missing prerequisites are installed without an admin password: uv (official script), ffmpeg (`imageio-ffmpeg` in a private venv), Node.js (official release under `~/.agent-reach/tools/node/` when the system has none), CloakBrowser (falling back to installed Chrome on download failure). git is no longer needed (Boss installs from a GitHub archive). The user only logs in or enters a key. / 缺的依赖自动装好，用户只需登录或填 Key。
- **Login state under `~/.agent-reach/` / 登录状态统一管理**: CLI tool logins in `sessions/`, browser logins in a dedicated Agent Reach browser. The browser opens by itself when a channel needs it and closes after 10 minutes without use. The OpenCLI extension is loaded automatically on each CloakBrowser launch; Windows system-Chrome fallback may need one Web Store click. Only the requested site’s cookies are copied read-only from an existing connected local browser; the source remains unchanged. / 专用浏览器按需自动打开，10 分钟不用自动关闭；macOS/Linux 自动装好扩展。
- **remove cleans up / 去掉渠道会清理干净**: deletes the channel's private tools nobody else uses, its CLI session, its login keys and its site cookies in the Agent Reach browser. The shared browser profile is retained for explicit logout/reuse; unused private tools are pruned.
- **Removable default channels / 默认渠道可去掉**: `state.json` records `removed_defaults`; `setup` and `update` never add them back; `add` brings one back.
- **doctor states / 体检**: not_added, needs_setup, needs_login, unverified, ready, broken; plus `regressed` per channel (passed in the previous check, fails in the latest).
- **update** runs `uv tool install --force` on the latest release, reinstalls every added channel's tools at their declared versions (tested version when set, otherwise the newest version inside `floor`/`exclude`; also when Agent Reach itself has no new release), prunes tools no added channel uses, drops channels no longer in the registry, and refreshes the skill. `result.user_actions` lists in plain sentences what the user must do afterwards. Rollback: `uv tool install --force <previous release zip>`, then `agent-reach update --sync-only`. uv is the only supported installer. 1.5 and earlier installs are migrated on first `setup` / `update`; `config.yaml` keys are kept.
- **Update notice / 新版本提醒**: explicit `update --check` refreshes the release cache. Ordinary queries never start a background version check or update dependencies. Cached newer releases appear in `meta.update`; updating requires the user’s agreement. / 只在明确检查后提示新版本，用户同意才更新。
- **Release notes / 发布说明**: every CHANGELOG version section starts with a plain summary for users in Chinese and English; it becomes the GitHub release body the AI shows users.
- Xueqiu quotes and stock search via Tencent public quotes (no login); Xueqiu community data uses a session synced from the dedicated browser with `agent-reach login xueqiu --sync`.
- YouTube `transcribe`; LinkedIn reuses OpenCLI search and job-detail in the shared dedicated browser.

### 🔄 Changed / 变更

- Default channels: web (fallback only), YouTube, GitHub, V2EX, B站. Optional: 小红书, Reddit, LinkedIn, Boss直聘, 小宇宙, 雪球. Experimental: Twitter, Facebook, Instagram.
- The agent skill is generated from the channel list and replaced on every update.

### 🗑️ Removed / 移除

- RSS channel (agents read feeds themselves).
- xhs-cli, rdt-cli, twitter-cli backends: they read browser cookies by themselves.
- `configure --from-browser`, `twitter-cookies`, `xhs-cookies`, the old `install --channels`, the old `skill --install`, `format`, `check-update`, MCP server entry.
- `watch` (use `doctor`, which now reports `regressed`), `doctor --live` (use `check`), `browser start` (the browser opens by itself), pipx installs.

### 🐛 Bug Fixes / 修复

#### 🔐 Boss直聘 — 登录态误判（双凭据存储）

- **根因：** Boss 有两个互不代表的登录态存储——本地 `~/.boss-agent/auth/session.enc`
  和专用 Chrome profile 内的浏览器 cookie。`boss status` / `status --live` **只校验前者**
  （Bridge/httpx 时代的遗留凭据库），而 `existing-browser` 严格 CDP 模式下搜索走的是浏览器 cookie。
  「本地有旧凭据 + 浏览器未登录」时 `boss status` 会报 `logged_in: true`，误导 Agent
  跳过登录直接搜索，最终撞上 `AUTH_EXPIRED`；旧 runbook 又禁止把 `_security_check`
  当成未登录，两条规则叠加把 Agent 推向「反爬滑块」的错误分支。
- **修复：** `check()` 新增第 4 层只读探测 `_cdp_zhipin_login_cookie()`，用纯标准库
  实现的最小 WebSocket 客户端直接问 CDP 浏览器本体（`Storage.getCookies`）有无 zhipin
  的 `wt2` cookie，**以浏览器为准**，不引入新依赖、不拉起浏览器、不执行搜索。
  无 wt2 → 明确报「浏览器未登录，搜索会报 AUTH_EXPIRED」并指向「用户登录 +
  `login --cdp`」；探测失败 → 报「登录态未知」；安全校验页提示也附带浏览器 cookie 状态。
- **Runbook 修正：** 删除误导规则「判断登录态只信 `boss status`」，改为以 doctor 的
  浏览器 cookie 探测为准；拉起专用 Chrome 后**强制暂停让用户肉眼确认**登录状态；
  `AUTH_EXPIRED` 定为 ground truth（直接走登录流程，禁止往安全校验方向解释），
  `_security_check` 仅在无 `AUTH_EXPIRED` 时按滑块处理。

### ✨ Features / 新增

#### 🎯 Boss直聘 channel

- 新增 `boss` channel：经 boss-agent-cli + CDP 真 Chrome 搜岗位、取 JD 全文。
- `check()` 四层只读探测（boss-agent-cli 装没装 → 9222 端口通不通 → 有无 zhipin 页签
  → 浏览器内有无 `wt2` 登录 cookie）。
- 抓取走公开 API（`search_jobs` + `job_card_browser` + `browser_source="existing-browser"`）。
- `agent-reach install --system --channels=boss` 可安装锁定上游 boss-agent-cli
  （#403–#407 已合并入 master）固定提交的后端；上游发布正式版后切回版本约束。
- Skill 与安装指南支持“帮我配 Boss直聘”：Agent 启动仅监听回环地址的专用 Chrome，
  用户只负责手动登录，最后由 Agent 验证登录态与 CDP 链路。
- 固定依赖从 fork 快照 `8ff6bd3` 切换到上游 commit `4c991b7`（#403–#407 已合并入
  master）：已登录 CDP 会话可直接复用，搜索可通过 `--browser-source existing-browser`
  禁止 headless 降级。
- code 37 按原始文案分类：环境异常为 `ENVIRONMENT_RISK` 并立即停止；只有明确
  token/stoken 过期才允许一次刷新。专用 Chrome profile 应长期复用并降低频率。

## [1.3.1] - 2026-03-27

### 🐛 Bug Fixes / 修复

#### 📈 Xueqiu (雪球) — 全面修复

- **修复 400 错误根本原因：** `_ensure_cookies()` 仅访问首页只能获取 `acw_tc`（防 DDoS token），`xq_a_token` 由雪球前端 JS 动态生成，无法通过纯 HTTP 请求获取。新增三级 cookie 加载策略：① 读取 config 文件（`--from-browser` 保存的）→ ② 自动从本地 Chrome 浏览器提取（需安装 browser-cookie3）→ ③ homepage fallback
- **修复 User-Agent：** `"agent-reach/1.0"` 被雪球反爬系统识别拒绝，改为真实 Chrome UA
- **修复缺失 `Referer` 头：** 所有 API 请求加上 `Referer: https://xueqiu.com/`
- **修复 `get_hot_posts()` 端点：** 原端点 `/statuses/hot/listV3.json` 已废弃（返回空 body），改为 `/v4/statuses/public_timeline_by_category.json`，正确解析 `item.data` JSON 字符串获取 author/likes/text
- **修复 `urllib.request.quote` → `urllib.parse.quote`：** 明确使用正确模块
- **修复 `configure --from-browser` 不提取雪球 Cookie：** `PLATFORM_SPECS` 加入 Xueqiu，检测 `xq_a_token` 存在才保存
- **修正文档误导：** README/SKILL.md 中"无需配置"/"public API, no login required" → 准确描述需要 browser cookie
- **改善错误信息：** `check()` 失败时提示 `configure --from-browser chrome` 而非"可能需要代理"

---

## [1.3.0] - 2026-03-12

### 🆕 New Channels / 新增渠道

#### 💻 V2EX
- Hot topics, node topics, topic detail + replies, user profile via public JSON API
- Zero config — no auth, no proxy, no API key required
- `get_hot_topics(limit)`, `get_node_topics(node_name, limit)`, `get_topic(id)`, `get_user(username)`
- 通过公开 JSON API 获取热门帖子、节点帖子、帖子详情+回复、用户信息
- 零配置，无需认证、无需代理、无需 API Key

### 📈 Improvements / 改进

- Channel count: 14 → 15
- 渠道数量：14 → 15

---

## [1.1.0] - 2025-02-25

### 🆕 New Channels / 新增渠道

#### ~~📷 Instagram~~ (removed — upstream blocked)
- ~~Read public posts and profiles via [instaloader](https://github.com/instaloader/instaloader)~~
- **Removed:** Instagram's aggressive anti-scraping measures broke all available open-source tools (instaloader, etc.). See [instaloader#2585](https://github.com/instaloader/instaloader/issues/2585). Will re-add when upstream recovers.
- **已移除：** Instagram 反爬封杀导致所有开源工具（instaloader 等）失效。上游恢复后会重新加回。

#### 💼 LinkedIn
- Read person profiles, company pages, and job details via [linkedin-scraper-mcp](https://github.com/stickerdaniel/linkedin-mcp-server)
- Search people and jobs via MCP, with Exa fallback
- Fallback to Jina Reader when MCP is not configured
- 通过 linkedin-scraper-mcp 读取个人 Profile、公司页面、职位详情
- 通过 MCP 搜索人才和职位，Exa 兜底
- 未配置 MCP 时自动 fallback 到 Jina Reader

#### 🏢 Boss直聘
- QR code login via [mcp-bosszp](https://github.com/mucsbr/mcp-bosszp)
- Job search and recruiter greeting via MCP
- Fallback to Jina Reader for reading job pages
- 通过 mcp-bosszp 扫码登录
- MCP 搜索职位、向 HR 打招呼
- Jina Reader 兜底读取职位页面

### 📈 Improvements / 改进

- Channel count: 9 → 12
- `agent-reach doctor` now detects all 12 channels
- CLI: added `search-linkedin`, `search-bosszhipin` subcommands
- Updated install guide with setup instructions for new channels
- 渠道数量：9 → 11
- `agent-reach doctor` 现在检测全部 11 个渠道
- CLI：新增 `search-linkedin`、`search-bosszhipin` 子命令
- 安装指南新增渠道配置说明

---

## [1.0.0] - 2025-02-24

### 🎉 Initial Release / 首次发布

- 9 channels: Web, Twitter/X, YouTube, Bilibili, GitHub, Reddit, XiaoHongShu, RSS, Exa Search
- CLI with `read`, `search`, `doctor`, `install` commands
- Unified channel interface — each platform is a single pluggable Python file
- Auto-detection of local vs server environments
- Built-in diagnostics via `agent-reach doctor`
- Skill registration for Claude Code / OpenClaw / Cursor
- 9 个渠道：网页、Twitter/X、YouTube、B站、GitHub、Reddit、小红书、RSS、Exa 搜索
- CLI 支持 `read`、`search`、`doctor`、`install` 命令
- 统一渠道接口 — 每个平台一个独立可插拔的 Python 文件
- 自动检测本地/服务器环境
- 内置诊断 `agent-reach doctor`
- Skill 注册支持 Claude Code / OpenClaw / Cursor
