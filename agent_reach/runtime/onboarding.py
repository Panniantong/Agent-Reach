"""Read-only session discovery and explicit connection choices. Never logs a user in."""
import json
import urllib.request
from datetime import datetime
from urllib.parse import urlsplit

from agent_reach.utils.url import host_matches

from .result import BAD_INPUT, ReachError

# These describe public routes an agent can try, not authenticated Reach readiness.
# A successful sample depends on the tool, network exit, content and platform response.
_PUBLIC_ACCESS = {
    'web': '先用 Agent 已有网页搜索和读取；只为剩余缺口调用 Reach。',
    'github': '公开仓库、README、Issue/PR 及公开评论可先用网页或公开接口。',
    'youtube': '公开搜索、简介可先读；原生工具的部分样本可取评论、字幕和时间戳。',
    'bilibili': '公开搜索、简介、统计可先读；部分公开接口可取评论及回复关系。',
    'xiaoyuzhou': '播客转录需要 Groq Key；安装不要求登录。',
    'v2ex': '公开主题正文和部分回复可先读；完整性、分页需要单独核对。',
    'reddit': '公开搜索、正文和部分评论可先读；部分公开 JSON 样本可含评论及 parent_id。',
    'twitter': '公开搜索摘要、部分单帖全文可先尝试；公开嵌入不提供评论流。',
    'xiaohongshu': '公开发现页可能提供笔记 ID 和作者；不据此认定正文、评论可读。',
    'instagram': '公开搜索或主页信息可先尝试；HTML 可能只有应用外壳，Caption 和评论未获统一验证。',
    'facebook': '公开搜索摘要可先尝试；帖子正文和评论取决于页面与访问路径。',
    'linkedin': '公开职位可先搜索、读详情；2026-10-21 已取得免登录职位样本，不保证所有职位可读。',
    'boss': '公开职位索引和页面可先尝试；本轮未做匿名粒度验收。',
    'xueqiu': '公开股票行情和名称搜索可先尝试；社区内容另按所选路径判断。',
}

_CAPABILITY_LIMITS = {
    'youtube': ['read 返回元信息和简介；没有独立 comments 动作。',
                '字幕依赖可用轨道；转录还需配置服务及额度，登录不保证有字幕。'],
    'bilibili': ['read 返回元信息和简介；没有独立 comments 动作。',
                 'subtitle 当前读取首P已有字幕；可能要求登录，不代表整套多P视频。'],
    'reddit': ['read 仅承诺其返回的帖子和评论；不保证完整评论树，不提供发评论动作。'],
    'twitter': ['thread 仅覆盖实际返回的回复；不保证完整评论流，不提供发帖动作。'],
    'xiaohongshu': ['只报告实际读取的正文、已加载评论和回复，不承诺完整导出。'],
    'instagram': ['search 搜索用户；没有任意帖子 read 或独立 comments 动作。'],
    'facebook': ['当前仅声明 search/profile，不承诺独立帖文读取或评论导出。'],
    'linkedin': ['当前仅声明职位搜索和 JD 读取，不承诺联系人或动态抓取。'],
    'boss': ['当前仅声明职位搜索和 JD 读取；登录不保证平台始终允许访问。'],
    'v2ex': ['回复是否完整须核对分页与实际返回数量。'],
}


# Public web options and authenticated Reach actions; detailed limits stay in capability_summary.
_QUICK_ACCESS = {
    'xiaoyuzhou': ('🔑 转录需 Key', '—'),
    'github': ('✅ 找项目、读文档、看讨论、看评论', '—'),
    'youtube': ('✅ 找视频、读简介、读字幕', '—'),
    'bilibili': ('✅ 找视频、读简介', '❌ 读字幕'),
    'v2ex': ('✅ 读帖子、看回复', '—'),
    'web': ('✅ 搜资料、读网页', '—'),
    'reddit': ('✅ 搜帖子、读正文、看评论', '—'),
    'twitter': ('✅ 搜摘要、试读原文', '❌ 搜推文、看动态、看回复'),
    'xiaohongshu': ('✅ 搜摘要、找链接', '❌ 站内搜、读正文、看评论'),
    'instagram': ('✅ 搜简介', '❌ 找用户、看主页、看帖子'),
    'facebook': ('✅ 搜摘要', '❌ 站内搜、看主页'),
    'linkedin': ('✅ 找职位、读公开详情', '❌ 站内搜'),
    'boss': ('✅ 搜标题、找链接', '❌ 站内搜、读详情'),
    'xueqiu': ('✅ 找股票、查行情', '❌ 看热帖、看热股'),
}

_DISPLAY_NAMES = {
    'xiaoyuzhou': '小宇宙',
    'github': 'GitHub', 'youtube': 'YouTube', 'bilibili': 'B站', 'v2ex': 'V2EX',
    'web': '网页', 'reddit': 'Reddit', 'twitter': 'X / Twitter', 'facebook': 'Facebook',
    'instagram': 'Instagram', 'xiaohongshu': '小红书', 'linkedin': 'LinkedIn',
    'boss': 'BOSS直聘', 'xueqiu': '雪球',
}

_STATUS_LABELS = {
    'not_added': '未接入，可按需添加', 'needs_setup': '待配置', 'unverified': '已接入，待实测',
    'ready': '已有有效验收', 'search_ready': '仅搜索已有验收',
    'needs_login': '所测动作要求登录', 'cooldown': '暂缓访问',
    'needs_user_action': '等待人工验证', 'broken': '当前路径故障',
}

# Indonesian (id) variants of the tables above. The report and the
# capability summary are shown to the user as-is, so they follow the same
# language selection as the skill (manage._skill_lang); every other
# language keeps the original Chinese text until it is translated.
_PUBLIC_ACCESS_ID = {
    'web': 'Pakai pencarian dan pembacaan web yang sudah dimiliki agen dulu; panggil Reach hanya untuk celah sisanya.',
    'github': 'Repositori publik, README, Issue/PR, dan komentar publik bisa dibaca dulu lewat web atau antarmuka publik.',
    'youtube': 'Pencarian publik dan deskripsi bisa dibaca dulu; sebagian sampel alat asli bisa mengambil komentar, subtitle, dan cap waktu.',
    'bilibili': 'Pencarian publik, deskripsi, dan statistik bisa dibaca dulu; sebagian antarmuka publik bisa mengambil komentar dan hubungan balasannya.',
    'xiaoyuzhou': 'Transkrip podcast perlu Groq Key; pemasangan tidak mewajibkan masuk.',
    'v2ex': 'Isi utama topik publik dan sebagian balasan bisa dibaca dulu; kelengkapan dan halaman perlu diperiksa terpisah.',
    'reddit': 'Pencarian publik, isi utama, dan sebagian komentar bisa dibaca dulu; sebagian sampel JSON publik bisa memuat komentar dan parent_id.',
    'twitter': 'Cuplikan pencarian publik dan sebagian unggahan tunggal penuh bisa dicoba dulu; embed publik tidak menyediakan aliran komentar.',
    'xiaohongshu': 'Halaman penemuan publik mungkin menyediakan ID catatan dan penulis; dari situ jangan simpulkan isi utama atau komentar bisa dibaca.',
    'instagram': 'Pencarian publik atau info profil bisa dicoba dulu; HTML mungkin hanya kerangka aplikasi, caption dan komentar belum terverifikasi seragam.',
    'facebook': 'Cuplikan pencarian publik bisa dicoba dulu; isi unggahan dan komentar bergantung pada halaman dan jalur akses.',
    'linkedin': 'Lowongan publik bisa dicari dan detailnya dibaca dulu; sampel lowongan tanpa masuk sudah didapat pada 2026-10-21, tidak menjamin semua lowongan terbaca.',
    'boss': 'Indeks lowongan publik dan halamannya bisa dicoba dulu; putaran ini belum ada penerimaan anonim per tingkat.',
    'xueqiu': 'Kutipan saham publik dan pencarian nama bisa dicoba dulu; konten komunitas dinilai menurut jalur yang dipilih.',
}

_CAPABILITY_LIMITS_ID = {
    'youtube': ['read mengembalikan meta info dan deskripsi; tidak ada aksi comments terpisah.',
                'Subtitle bergantung pada trek yang tersedia; transkrip juga perlu layanan dan kuota yang dikonfigurasi, masuk tidak menjamin ada subtitle.'],
    'bilibili': ['read mengembalikan meta info dan deskripsi; tidak ada aksi comments terpisah.',
                 'subtitle saat ini membaca subtitle yang sudah ada di bagian pertama; mungkin mewajibkan masuk, tidak mewakili seluruh video multi-bagian.'],
    'reddit': ['read hanya menjanjikan unggahan dan komentar yang dikembalikannya; pohon komentar lengkap tidak dijamin, tidak menyediakan aksi kirim komentar.'],
    'twitter': ['thread hanya mencakup balasan yang benar-benar dikembalikan; aliran komentar lengkap tidak dijamin, tidak menyediakan aksi mengunggah.'],
    'xiaohongshu': ['Hanya melaporkan isi utama, komentar yang termuat, dan balasan yang benar-benar dibaca; ekspor lengkap tidak dijanjikan.'],
    'instagram': ['search mencari pengguna; tidak ada read unggahan sembarang atau aksi comments terpisah.'],
    'facebook': ['Saat ini hanya menyatakan search/profile, tidak menjanjikan baca unggahan terpisah atau ekspor komentar.'],
    'linkedin': ['Saat ini hanya menyatakan pencarian lowongan dan baca JD, tidak menjanjikan kontak atau pengambilan linimasa.'],
    'boss': ['Saat ini hanya menyatakan pencarian lowongan dan baca JD; masuk tidak menjamin platform selalu mengizinkan akses.'],
    'v2ex': ['Kelengkapan balasan harus diperiksa dari halaman dan jumlah yang benar-benar dikembalikan.'],
}

_QUICK_ACCESS_ID = {
    'xiaoyuzhou': ('🔑 Transkrip perlu Key', '—'),
    'github': ('✅ Cari proyek, baca dokumen, lihat diskusi, lihat komentar', '—'),
    'youtube': ('✅ Cari video, baca deskripsi, baca subtitle', '—'),
    'bilibili': ('✅ Cari video, baca deskripsi', '❌ Baca subtitle'),
    'v2ex': ('✅ Baca unggahan, lihat balasan', '—'),
    'web': ('✅ Cari bahan, baca halaman web', '—'),
    'reddit': ('✅ Cari unggahan, baca isi utama, lihat komentar', '—'),
    'twitter': ('✅ Cari cuplikan, coba baca teks asli', '❌ Cari cuitan, lihat linimasa, lihat balasan'),
    'xiaohongshu': ('✅ Cari cuplikan, cari tautan', '❌ Cari di dalam situs, baca isi utama, lihat komentar'),
    'instagram': ('✅ Cari deskripsi singkat', '❌ Cari pengguna, lihat profil, lihat unggahan'),
    'facebook': ('✅ Cari cuplikan', '❌ Cari di dalam situs, lihat profil'),
    'linkedin': ('✅ Cari lowongan, baca detail publik', '❌ Cari di dalam situs'),
    'boss': ('✅ Cari judul, cari tautan', '❌ Cari di dalam situs, baca detail'),
    'xueqiu': ('✅ Cari saham, lihat kutipan', '❌ Lihat unggahan panas, lihat saham panas'),
}

_DISPLAY_NAMES_ID = {
    'xiaoyuzhou': 'Xiaoyuzhou',
    'github': 'GitHub', 'youtube': 'YouTube', 'bilibili': 'Bilibili', 'v2ex': 'V2EX',
    'web': 'Web', 'reddit': 'Reddit', 'twitter': 'X / Twitter', 'facebook': 'Facebook',
    'instagram': 'Instagram', 'xiaohongshu': 'Xiaohongshu', 'linkedin': 'LinkedIn',
    'boss': 'BOSS Zhipin', 'xueqiu': 'Xueqiu',
}

_STATUS_LABELS_ID = {
    'not_added': 'belum terhubung, bisa ditambah bila perlu', 'needs_setup': 'menunggu konfigurasi',
    'unverified': 'terhubung, menunggu uji nyata', 'ready': 'sudah ada penerimaan yang berlaku',
    'search_ready': 'hanya pencarian yang sudah diterima', 'needs_login': 'aksi yang diuji mewajibkan masuk',
    'cooldown': 'akses dijeda', 'needs_user_action': 'menunggu verifikasi manual',
    'broken': 'jalur saat ini bermasalah',
}


def _local_greeting(lang=None):
    """Use the installing computer's clock and timezone, without a network lookup."""
    hour = datetime.now().hour
    if lang == 'id':
        if 5 <= hour < 11:
            return 'Selamat pagi, mau cari apa? ☀️'
        if 11 <= hour < 14:
            return 'Selamat siang, mau cari apa?'
        if 14 <= hour < 18:
            return 'Selamat sore, mau cari apa?'
        if 18 <= hour < 22:
            return 'Selamat malam, mau cari apa?'
        return 'Sudah larut, mau cari apa? 🌙'
    if 5 <= hour < 11:
        return '早上好呀，想搜点什么？☀️'
    if 11 <= hour < 14:
        return '中午好，想搜点什么？'
    if 14 <= hour < 18:
        return '下午好，想搜点什么？'
    if 18 <= hour < 22:
        return '晚上好，想搜点什么？'
    return '夜深了，想搜点什么？🌙'

def _upgrade_lines(result, lang=None):
    """Only for users coming from 1.5: what was kept, what changed, what is left to do."""
    migration = result.get('migration')
    if not migration:
        return []
    if lang == 'id':
        lines = ['**Ini peningkatan dari versi lama (1.5):**', '',
                 '- Key dan pengaturan Anda tetap tersimpan.',
                 '- Langganan RSS dan pencarian seluruh web Exa tidak lagi disediakan terpisah; cari bahan dan baca halaman web sekarang lewat "Web".',
                 '- Platform yang perlu masuk seperti Twitter dan Xiaohongshu sekarang memakai browser khusus Agent Reach sendiri; pertama kali dipakai, login di Chrome Anda dicoba dipakai ulang dulu.',
                 '- Alat baris perintah lain yang dulu Anda pasang (misalnya twitter-cli, bili) tetap apa adanya, tidak dihapus.']
        suggested = [_DISPLAY_NAMES_ID.get(n, n) for n in migration.get('suggested_channels') or []]
        if suggested:
            lines.append('- Anda dulu memakai ' + ', '.join(suggested) + '; kalau mau lanjut, bilang saja "tambah XX".')
        old = result.get('old_copies') or {}
        if old.get('removed'):
            lines.append('- Program versi lama sudah dihapus, tidak akan bentrok dengan versi baru.')
        for item in old.get('failed') or []:
            from .legacy import manual_command
            lines.append(f"- Program versi lama gagal dihapus, jalankan: `{manual_command(item)}`")
        return lines + ['']
    lines = ['**这次是从旧版本（1.5）升级上来的：**', '',
             '- 你的密钥和设置都保留了。',
             '- RSS 订阅和 Exa 全网搜索不再单独提供，搜资料、读网页统一用"网页"。',
             '- 推特、小红书这类要登录的平台，现在用 Agent Reach 自己的专用浏览器；第一次用时会先尝试复用你 Chrome 里的登录。',
             '- 你以前另外装的命令行工具（比如 twitter-cli、bili）原样保留，没有删。']
    suggested = [_DISPLAY_NAMES.get(n, n) for n in migration.get('suggested_channels') or []]
    if suggested:
        lines.append('- 你以前用过' + '、'.join(suggested) + '，想继续用直接跟我说"加上 XX"。')
    old = result.get('old_copies') or {}
    if old.get('removed'):
        lines.append('- 旧版程序已经删掉，以后不会和新版冲突。')
    for item in old.get('failed') or []:
        from .legacy import manual_command
        lines.append(f"- 旧版程序没删成，请运行：`{manual_command(item)}`")
    return lines + ['']



def installation_report(result, lang=None):
    """Render one short receipt; keep detailed evidence in the structured summary."""
    def cell(value):
        return str(value).replace('|', r'\|').replace('\n', ' ')

    entries = result['capability_summary']['channels']
    installs = {row['channel']: row for row in result['default_channels']}
    installed = sum(bool(row['ok']) for row in installs.values())
    completed = all(row['ok'] for row in installs.values())
    idn = lang == 'id'
    display = _DISPLAY_NAMES_ID if idn else _DISPLAY_NAMES
    status_labels = _STATUS_LABELS_ID if idn else _STATUS_LABELS
    quick = _QUICK_ACCESS_ID if idn else _QUICK_ACCESS
    if idn:
        headline = (f"**Agent Reach {result['version']} "
                    f"{'selesai dipasang' if completed else 'pemasangannya kurang satu langkah'}.** "
                    f'Fitur bawaan: {installed}/{len(installs)} berhasil disiapkan.')
        legend = '✅ Tanpa masuk; ❌ coba lagi setelah masuk; 🔑 perlu Key; — tanpa masuk tambahan.'
        table_header = '| Platform | Bisa dicari tanpa masuk | Coba lagi setelah masuk |'
    else:
        headline = (f"**Agent Reach {result['version']} {'安装完成' if completed else '安装还差一步'}。** "
                    f'默认功能：{installed}/{len(installs)} 项准备成功。')
        legend = '✅ 不用登录；❌ 登录后再试；🔑 需 Key；— 不用额外登录。'
        table_header = '| 平台 | 不登录可以查什么 | 需要登录后再试 |'
    lines = [
        _local_greeting(lang), '', headline, '',
        *_upgrade_lines(result, lang),
        legend, '', table_header, '|---|---|---|',
    ]
    for entry in sorted(entries, key=lambda item: item['level'] != 'default'):
        name = entry['channel']
        label = display.get(name, name)
        item = installs.get(name)
        if entry['level'] == 'default':
            if item and not item['ok']:
                code = item.get('error', {}).get('code', 'UNKNOWN')
                label += f' (gagal dipasang: {code})' if idn else '（安装失败：' + code + '）'
            elif not item:
                label += ' (penghapusan oleh pengguna dipertahankan)' if idn else '（保留用户移除）'
        elif entry['reach_status'] in {'needs_setup', 'needs_login', 'cooldown', 'needs_user_action', 'broken'}:
            label += (' (' + status_labels[entry['reach_status']] + ')') if idn else \
                ('（' + status_labels[entry['reach_status']] + '）')
        public, login = quick.get(name, (entry['public_access'], '—'))
        lines.append('| ' + ' | '.join(cell(value) for value in (label, public, login)) + ' |')
    verified = [entry for entry in entries if entry['verified_actions']]
    if verified:
        joiner = '; ' if idn else '；'
        colon = ': ' if idn else '：'
        names = joiner.join(display.get(entry['channel'], entry['channel']) + colon +
                            '/'.join(entry['verified_actions']) for entry in verified)
        lines += ['', ('Sudah lulus uji: ' + names + '. Sisanya belum diuji satu per satu lewat jaringan.')
                  if idn else ('已测通过：' + names + '。其余还没逐项联网测试。')]
    else:
        lines += ['', 'Belum diuji satu per satu lewat jaringan.' if idn else '还没逐项联网测试。']
    if idn:
        lines += ['Cuplikan, judul, dan tautan dicari dari mesin pencari dulu; komentar mengikuti isi yang sudah dibaca, subtitle harus bawaan videonya.', '',
                  '**Mau cari apa, langsung bilang saja.** Login yang ada dicoba dipakai ulang dulu; jendela hanya dibuka bila Anda memang harus masuk.']
    else:
        lines += ['摘要、标题和链接先从搜索引擎找；评论以已读内容为准，字幕需视频自带。', '',
                  '**想查什么，直接说。** 会先尝试复用已有登录；确实需要你登录时，再打开窗口。']
    return '\n'.join(lines) + '\n'



def capability_summary(channels, statuses, lang=None):
    """Describe public options, declared actions and local evidence without any I/O.

    Management supplies status records so this summary cannot initiate discovery,
    installation, login or a live request. Actions always come from the registry.
    """
    by_name = {entry['channel']: entry for entry in statuses}
    entries = []
    for ch in channels:
        current = by_name.get(ch.name, {})
        names = [action.name for action in ch.actions]
        can_login = bool(ch.login_url or ch.login_argv)
        auth_actions = {'bilibili': ['subtitle'], 'xueqiu': ['hot_posts', 'hot_stocks']}.get(
            ch.name, names if can_login else [])
        entries.append({
            'channel': ch.name,
            'level': ch.level,
            'reach_status': current.get('status', 'unverified'),
            'verified_actions': current.get('verified_actions', []),
            'actions': [{'action': action.name, 'detail': action.help} for action in ch.actions],
            'public_access': (_PUBLIC_ACCESS_ID if lang == 'id' else _PUBLIC_ACCESS).get(
                ch.name,
                'Coba pencarian dan pembacaan publik yang sudah dimiliki agen dulu.'
                if lang == 'id' else '先尝试 Agent 已有公开搜索和读取。'),
            'authentication': {
                'when': 'only_if_required',
                'may_enable_actions': [name for name in auth_actions if name in names],
                'note': ('Bila jalur terpilih untuk sisa tugas benar-benar mewajibkan autentikasi, pakai ulang sesi yang sudah diizinkan dulu, baru minta pengguna masuk; setelah masuk, aksinya tetap perlu diverifikasi.'
                         if lang == 'id' else
                         '剩余任务的选定路径实际要求认证时，先复用已授权会话，再请用户登录；登录后仍需验证动作。'),
            },
            'limits': (_CAPABILITY_LIMITS_ID if lang == 'id' else _CAPABILITY_LIMITS).get(ch.name, []),
        })
    if lang == 'id':
        message = ['Pakai pencarian dan pembacaan publik yang sudah dimiliki agen dulu; Reach melengkapi kemampuan bila perlu, pemasangan tidak mewajibkan masuk ke tiap platform.']
    else:
        message = ['先使用 Agent 已有公开搜索和读取；Reach 按需补充能力，安装不要求逐个平台登录。']
    for entry in entries:
        actions = '/'.join(action['action'] for action in entry['actions'])
        labels = _STATUS_LABELS_ID if lang == 'id' else _STATUS_LABELS
        status_label = labels.get(entry['reach_status'], entry['reach_status'])
        limits = ' '.join(entry['limits'])
        if lang == 'id':
            message.append(f"{entry['channel']}: {entry['public_access']} Reach {actions} ({status_label}). {limits}")
        else:
            message.append(f"{entry['channel']}：{entry['public_access']} Reach {actions}（{status_label}）。{limits}")
    return {
        'policy': 'public_first; login_only_for_remaining_task_when_required',
        'evidence_note': ('Penjelasan jalur publik berasal dari sampel dan kondisi akses, tidak bisa menggantikan penerimaan Reach di mesin ini; jaringan, 403, habis waktu, atau captcha sendiri tidak membuktikan masuk diperlukan.'
                          if lang == 'id' else
                          '公开路径说明来自样本与访问条件，不能代替本机 Reach 验收；网络、403、超时或验证码均不能单独证明需要登录。'),
        'channels': entries,
        'message': '\n'.join(message),
    }


def cdp_url():
    from .browser import CDP_URL
    return validate_cdp(CDP_URL)


def validate_cdp(value):
    try:
        u = urlsplit(value)
        valid = (u.scheme == 'http' and u.hostname in {'localhost', '127.0.0.1', '::1'}
                 and u.port and not u.username and not u.password and not u.query
                 and not u.fragment and u.path in ('', '/'))
    except (TypeError, ValueError):
        valid = False
    if not valid:
        raise ReachError(BAD_INPUT, 'CDP must be a loopback HTTP address with an explicit port')
    return value.rstrip('/')


def cdp_status():
    url = cdp_url()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url + '/json/list', timeout=2) as resp:
            tabs = json.loads(resp.read(1024 * 1024))
        found = isinstance(tabs, list) and any(
            isinstance(t, dict) and t.get('type') == 'page'
            and host_matches(t.get('url', ''), 'zhipin.com') for t in tabs)
        return {'endpoint': url, 'connected': isinstance(tabs, list), 'boss_tab_present': bool(found)}
    except (OSError, ValueError):
        return {'endpoint': url, 'connected': False, 'boss_tab_present': False}


def require_boss_cdp():
    from . import browser, session_reuse
    session_reuse.prepare("boss")
    if not cdp_status()['boss_tab_present']:
        browser.open_url('https://www.zhipin.com/web/geek/jobs')
    browser.touch()
    return browser.CDP_URL
