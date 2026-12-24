# 维护

更新失败、浏览器起不来、渠道报错或用户要卸载时读这份。

- 更新：`agent-reach update` 升级 Agent Reach、已加渠道的工具和 skill；`agent-reach update --check` 只查有没有新版本。只在用户同意后执行。
- 状态：`agent-reach doctor --text` 读本地状态，不联网；`agent-reach check <渠道> --text` 联网实测一次（`--search` 只测搜索/职位）。安装成功不等于实测通过。
- 浏览器：`agent-reach browser status` 看状态，`browser setup` 准备内核和扩展，`browser stop` 关闭；CloakBrowser 下载失败后修好网络可 `browser setup --retry-cloak`。
- 分清失败环节：依赖下载、浏览器连接、登录、网页加载、平台限流各是各的；网络超时不要说成登录失效。
- 上游工具出错：记下错误和版本，用户同意后 `agent-reach update` 一次；不改上游工具的安装文件，不循环重试。
- `PLATFORM_BLOCKED`、`RATE_LIMITED`、`NEED_LOGIN`、`BUSY` 停止本次尝试，等用户处理后再继续，不反复开窗。
- 密钥和代理：`agent-reach configure groq-key | openai-key | openrouter-key | proxy | github-token`，值由用户本人在终端按提示输入（输入时不显示），或通过 `--stdin` 传入。不要把密钥写进命令参数或发到聊天里。
- YouTube 转录默认用 `auto`，有 Groq Key 就用 Groq，否则用 OpenAI。失败后不要自动换用其他服务商。只有用户明确选择 OpenRouter 时，才用 `agent-reach youtube transcribe <url> --provider openrouter`。
- 音频会离开本机。OpenRouter 从 DeepInfra、Together 和 Groq 中选一家处理音频，各家的日志、数据保留和训练政策不同。超过 10 分钟的音频会分段依次发送，每次请求都可能收费。
- 可重试的转录失败会让所选服务商短暂停用，即使失败发生在 YouTube 下载阶段。其他服务商和 YouTube 的其他操作不受影响。OpenRouter 429 时，按报错提示中的秒数等待，最长一小时；没有可用的等待时间时等一分钟。OpenRouter 的密钥或余额有问题时不会暂停，修复后可立即重试。超时或网络出错后，先检查网络和 OpenRouter 的请求记录。报错会提醒重试可能重复扣费，长音频会标明失败的分段。
- 端口冲突（`Port <n> belongs to an unmanaged browser`）：别的程序占了专用浏览器端口（默认 9222）。不要关掉用户的那个程序；用户同意后 `agent-reach configure browser-port <空闲端口>`。
- 卸载：先 `agent-reach uninstall --dry-run` 给用户看范围，确认后 `agent-reach uninstall`。只删 Reach 自己装的东西，用户的其他文件和浏览器保留。
