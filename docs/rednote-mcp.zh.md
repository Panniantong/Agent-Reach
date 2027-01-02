# 小红书 MCP 与 API 怎么选？用 Claude 核对买家反馈，再查 YouTube

[English](rednote-mcp.md) · [接入方式对照](https://agent-reach.ai/zh/compare/cloud-vs-local)

想让 Claude 查小红书买家的投诉，又不想在电脑上运行服务，可以把 **Agent Reach Cloud** 作为远程 MCP 连接器。它也支持 YouTube。两站可以共用连接，读取时要分别确认链接类型。

| 你的情况 | 适合的入口 | 开始前要准备什么 |
| --- | --- | --- |
| 希望自己管理运行环境与平台登录 | [本仓库的开源工具](../README.md) | 安装本地工具，按需配置对应渠道 |
| 在支持远程 MCP 的 Claude 客户端做调研 | [Cloud 托管 MCP](https://agent-reach.ai/zh/guide#web) | 添加 `https://agent-reach.ai/mcp/`，在浏览器完成 OAuth 授权 |
| 想把搜索和阅读接进自己的应用 | [Cloud HTTP API](https://agent-reach.ai/zh/guide#http) | 应用端保管 API 密钥，按需使用 `POST /v1/search` 与 `POST /v1/read` |

Cloud 按用量计费。不要把密钥贴到聊天里。连接器的 OAuth 令牌仅适用于 MCP。

## 不发起付费查询，先看两站能做什么

直接打开[小红书目录](https://agent-reach.ai/v1/capabilities?platform=xiaohongshu&limit=3)和 [YouTube 目录](https://agent-reach.ai/v1/capabilities?platform=youtube&limit=3)。无需登录。看 `standard_tools` 中有没有 `search`、`read`，再看 `read.target_kinds`。这两个链接限制了原生接口列表的长度。

| 平台标识 | 搜索入口 | 读取支持的目标 |
| --- | --- | --- |
| `xiaohongshu` | `search` | 笔记 `post`、主页作品 `profile_feed`、榜单 `ranking` |
| `youtube` | `search` | 视频 `video` |

也可以把这段话发给已连接的 Claude。

> 只使用 Agent Reach Cloud 的免费账号和能力查询。分别查 xiaohongshu 和 youtube，列出两站支持的搜索、可读取的目标类型和当前可见的报价。没有报价就写待确认。不要检索帖子、读取内容或创建任务。列完就停。

若目录中缺少某项，先核对[当前平台说明](https://agent-reach.ai/zh/guide/platforms)与账号权限。能查到入口并不保证每条链接都能读到内容。

## 怎样判断买家说的“想退货”后来有没有退款？

[一条洗地机笔记](https://www.xiaohongshu.com/explore/6afd6416000000002a00ddae)的作者觉得清洗水箱麻烦，决定退货。2026 年 12 月 22 日的[案例记录](https://agent-reach.ai/zh/platforms/xiaohongshu?utm_source=github&utm_medium=docs&utm_content=rednote_mcp#sample-evidence)检查了这篇笔记的 15 条一级评论。能确认的是退货意愿，退款是否到账仍未知。

以下两步都可能收费。先核对账户报价并确认预算。同一动作选择 MCP 或 HTTP 其中一种即可。

1. **已有链接就跳过搜索。** 从关键词找笔记时，把下面的参数交给 Cloud 的 `search`。在返回结果里挑一条可打开的原帖，保留 `url`。

```json
{"query":"洗地机 后悔","platforms":["xiaohongshu"],"max_charge_micro_usd":35000}
```

2. **用原帖链接读取。** 以下以案例中的笔记为例。在 Cloud 的 `read` 中按需替换 `target`。[查看请求参数与计费条件](https://agent-reach.ai/zh/platforms/xiaohongshu#rednote-api)。

```json
{"target":"https://www.xiaohongshu.com/explore/6afd6416000000002a00ddae","include_comments":true,"include_transcript":false}
```

搜索示例中的 35,000 微美元是这次搜索的上限，相当于 0.035 美元。读取正文及评论另行计费。若上一次请求状态不明，先查状态，暂停重试。

记录结论时，保留原帖链接、发言人身份和核对日期。只有来源给出独立回复网址时才附上该网址。否则记录父评论标识及回复位置。不要把楼层号当作评论 ID。看不到的回复标为未知。继续翻页之前先查[所需字段及费用](https://agent-reach.ai/zh/platforms/xiaohongshu#rednote-fields)。

如果还要核对 YouTube，单独搜同一型号，保留视频网址和发布者。把视频评测和买家的后续留言分开列。若改用跨平台趋势扫描，即使只有部分平台返回结果也可能收费，详见[计费说明](https://agent-reach.ai/zh/pricing)。
