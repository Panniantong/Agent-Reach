"""百度公开搜索路由、筛选与拒绝降级。"""

import json
from unittest.mock import Mock

import pytest

from agent_reach.backends.opencli import _opencli_error
from agent_reach.channels import baidu
from agent_reach.channels.web import WebChannel
from agent_reach.runtime import cli, dispatch
from agent_reach.runtime.result import BAD_INPUT, NEED_SETUP, PLATFORM_BLOCKED, ReachError


@pytest.fixture
def adapter(monkeypatch):
    spec = {'site': 'baidu', 'name': 'search', 'domain': 'www.baidu.com', 'access': 'read', 'browser': True,
            'command_options': [{'name': p.name} for p in baidu.SEARCH_PARAMS]}
    monkeypatch.setattr(baidu, 'run_cmd', Mock(return_value=json.dumps(spec)))
    call = Mock(return_value={'ok': True, 'data': [{'title': '食养', 'url': 'https://www.gov.cn/a',
                                                    'snippet': '摘要', 'date': '昨日'}]})
    monkeypatch.setattr(baidu, 'opencli_call', call)
    monkeypatch.setattr(dispatch, '_pace_browser', Mock())
    monkeypatch.setattr(WebChannel, '_exa_search', lambda *a, **kw: pytest.fail('不能改走 Exa'))
    return call


def test_baidu_web_filters(adapter, capsys):
    assert cli.main(['web', 'search', '冬季食养', '--backend', 'baidu', '--site', 'gov.cn', '--filetype', 'pdf',
                     '--start-date', '2026-12-01', '--end-date', '2026-12-18', '--exact', '--limit', '3']) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out['channel'], out['backend']) == ('web', 'baidu')
    assert out['items'][0]['published_at'] is None
    assert out['items'][0]['text'] == '摘要'
    assert out['items'][0]['raw']['date'] == '昨日'
    assert adapter.call_args.kwargs['dedicated_only'] is True
    assert adapter.call_args.args == ('baidu', ['search', '冬季食养', '--limit', '3', '--start-date=2026-12-01',
                                               '--end-date=2026-12-18', '--site=gov.cn', '--filetype=pdf', '--exact=true'])
    assert dispatch._pace_browser.call_args.args[:2] == ('baidu', 'search')


def test_filter_selects_baidu(adapter):
    out = dispatch.run_action(WebChannel(), 'search', {'query': '食养', 'time': 'week'})
    assert out['backend'] == 'baidu'
    assert '--time=week' in adapter.call_args.args[1]


@pytest.mark.parametrize('opts', [
    {'time': 'bad'}, {'start-date': '2026-01-01'}, {'start-date': '2026-11-31', 'end-date': '2026-12-12'},
    {'time': 'day', 'start-date': '2026-01-01', 'end-date': '2026-01-02'},
    {'page': 0}, {'limit': 51}, {'site': 'example.com/path'}, {'filetype': 'exe'}, {'query': '--help'},
])
def test_bad_filters_never_launch_browser(adapter, opts):
    out = dispatch.run_action(WebChannel(), 'search', {'query': 'test', **opts}, only_backend='baidu')
    assert out['error']['code'] == BAD_INPUT
    adapter.assert_not_called()


def test_no_downgrade(adapter, monkeypatch):
    params = {'query': '食养', 'time': 'week'}
    assert dispatch.run_action(WebChannel(), 'search', params, only_backend='exa')['error']['code'] == BAD_INPUT
    adapter.side_effect = ReachError(PLATFORM_BLOCKED, '百度安全验证')
    assert dispatch.run_action(WebChannel(), 'search', params)['error']['code'] == PLATFORM_BLOCKED
    assert adapter.call_count == 1
    monkeypatch.setattr(baidu, 'run_cmd', Mock(return_value='{}'))
    assert dispatch.run_action(WebChannel(), 'search', params)['error']['code'] == NEED_SETUP
    assert adapter.call_count == 1


def test_unfiltered_exa_stays_browser_free(monkeypatch):
    monkeypatch.setattr(dispatch, 'query_slot', lambda *a: pytest.fail('Exa 不需要浏览器'))
    monkeypatch.setattr(WebChannel, '_exa_search', lambda self, query, limit, timeout: [{'title': query}])
    assert dispatch.run_action(WebChannel(), 'search', {'query': 'hello'})['backend'] == 'exa'
    assert _opencli_error('ok: false\nerror:\n  code: CAPTCHA_REQUIRED\n  message: 百度安全验证', '').code == PLATFORM_BLOCKED
