"""公开百度网页检索：显式选择后端，筛选不降级，使用专用浏览器。"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import NoReturn

from agent_reach.backends.opencli import opencli_call, opencli_items
from agent_reach.runtime.result import BAD_INPUT, NEED_SETUP, NOT_FOUND, ReachError
from agent_reach.runtime.run import CommandFailed, run_cmd

from .base import Action, Channel, Param

FILTERS = (
    Param('time', 'all、day、week、month、year', required=False),
    Param('start-date', '起始日 YYYY-MM-DD（北京时间）', required=False),
    Param('end-date', '截止日 YYYY-MM-DD（含当天）', required=False),
    Param('site', '限定域名，例如 gov.cn', required=False),
    Param('filetype', 'all、pdf、doc、xls、ppt、rtf、txt', required=False),
    Param('exact', '精确匹配', required=False),
    Param('intitle', '标题包含', required=False),
    Param('inurl', '网址包含', required=False),
    Param('exclude', '排除的关键词或短语', required=False),
    Param('page', '起始页（1–100）', required=False, type=int),
)
SEARCH_PARAMS = (Param('query', '关键词'), Param('limit', '最多返回条数', required=False, type=int, default=5), *FILTERS)


def validate_search(params: dict) -> None:
    def reject(message: str) -> NoReturn:
        raise ReachError(BAD_INPUT, message)

    if params['limit'] > 50 or (params.get('page') or 1) > 100:
        reject('百度每次最多 50 条，起始页为 1–100')
    if params.get('time') not in (None, 'all', 'day', 'week', 'month', 'year'):
        reject('不支持的时间范围')
    if params.get('filetype') not in (None, 'all', 'pdf', 'doc', 'xls', 'ppt', 'rtf', 'txt'):
        reject('不支持的文件类型')
    if params.get('exact') not in (None, 'true', 'false'):
        reject('--exact 仅接受 true 或 false')
    site = params.get('site')
    if site and not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}', site.lower()):
        reject('--site 仅接受域名，不含协议或路径')
    start, end = params.get('start-date'), params.get('end-date')
    if start or end:
        if not start or not end or params.get('time') not in (None, 'all'):
            reject('请同时指定起止日期，不要与相对时间混用')
        try:
            if any(date.fromisoformat(d).isoformat() != d for d in (start, end)) or start > end:
                raise ValueError
        except ValueError:
            reject('日期格式为 YYYY-MM-DD，开始日期不得晚于结束日期')
    if params['query'].startswith('-') or (params.get('exact') == 'true' and '"' in params['query']):
        reject('关键词不能以连字符开始，精确匹配时不能包含双引号')
    if any('"' in (params.get(key) or '') for key in ('intitle', 'inurl', 'exclude')):
        reject('筛选词不能包含双引号')


class BaiduChannel(Channel):
    name = 'baidu'
    description = '百度公开网页搜索（需要 OpenCLI 的 baidu search 适配器）'
    level = 'optional'
    tools = ('opencli',)
    prereqs = ('node', 'chrome')
    actions = (Action('search', '百度网页搜索', SEARCH_PARAMS, (('opencli', '_baidu_search'),),
                      live_test={'query': '天气', 'limit': 2}),)

    def can_handle(self, url: str) -> bool:
        return False

    def validate_params(self, action: str, params: dict) -> None:
        validate_search(params)

    def _baidu_search(self, *, query: str, limit: int, timeout: float, **options) -> list:
        # 新适配器独立发布，先核实本机版本和只读声明，再启动浏览器。
        try:
            spec = json.loads(run_cmd(['opencli', 'baidu', 'search', '--help', '-f', 'json'], timeout=min(timeout, 5)))
        except (ValueError, CommandFailed):
            spec = {}
        if (not isinstance(spec, dict) or spec.get('site') != 'baidu' or spec.get('name') != 'search'
                or spec.get('domain') != 'www.baidu.com' or spec.get('access') != 'read' or spec.get('browser') is not True):
            raise ReachError(NEED_SETUP, '请先安装支持 baidu search 的 OpenCLI 只读网页搜索适配器')
        supported = {opt.get('name') for opt in spec.get('command_options', []) if isinstance(opt, dict)}
        if not {'limit', *(k for k, v in options.items() if v is not None)} <= supported:
            raise ReachError(NEED_SETUP, '当前百度适配器不支持指定筛选条件')
        args = ['search', query, '--limit', str(limit)]
        args.extend(f'--{key}={val}' for key, val in options.items() if val is not None)
        rows = opencli_call('baidu', args, timeout=timeout, dedicated_only=True)
        items = opencli_items(rows)[:limit]
        if not items:
            raise ReachError(NOT_FOUND, '没有可核实的百度搜索结果')
        for item in items:
            item['text'] = item['raw'].get('snippet') or None
            # 搜索页日期不一定是原文发布时间，保留在 raw.date 中。
            item['published_at'] = None
            item['raw']['requested_filters'] = {k: v for k, v in options.items() if v is not None}
        return items
