#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""档案档位 → 平台注册（自动添加档案的第 5 步）。

★ 为什么需要这个（2026-11-12 实测）：
   平台加一个新档要改 **7 处**源码，漏一处就有坑：
     ① src/lib/archive-store.js   KINDS           后端档位
     ② tools/build-archive-index.js KINDS         索引构建（CSV 路径/typeCol/idCol）
     ③ web/app.js PAGES                           前端页面入口
     ④ web/app.js ARCHIVE_COLS.<kind>             前端列结构
     ⑤ web/app.js MENU.items                     侧边栏挂载
     ⑥ src/lib/dashboard.js ARCHIVE_ORDER         大屏统计
     ⑦ src/lib/cockpit.js  ARCHIVE_ORDER         驾驶舱统计
   ★ 实测踩到：⑥⑦ 是**两份同样的 ARCHIVE_ORDER**（dashboard 与 cockpit 各一份，
     没抽公共模块）→ 只改一处 → 大屏与驾驶舱数字对不上。
   → 本脚本把「加档」从「手改 7 处」变成「加一份 kinds/<kind>.json + 跑一条命令」。

用法：
    # ① 校验：7 处是否都注册了（纯读，零风险）
    python register-archive-kind.py --project <admin-server 路径> --check

    # ② 写入：幂等插入缺失的注册（先备份，改完自动 --check）
    python register-archive-kind.py --project <admin-server 路径> --apply --kind gov

    # ③ 全部已注册 kind 一起校验
    python register-archive-kind.py --project <admin-server 路径> --check --all

★ 幂等：已存在的注册不重复插入；重复跑 --apply 结果一致。
★ 安全：--apply 前对每个要改的文件做 .bak-<时间戳> 备份；
  改完自动跑 --check，不通过会明确报出来（不掩盖）。
"""
import argparse
import io
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
KINDS_DIR = os.path.join(SKILL_DIR, 'kinds')


def load_kinds():
    out = {}
    if not os.path.isdir(KINDS_DIR):
        return out
    for fn in sorted(os.listdir(KINDS_DIR)):
        if not fn.endswith('.json'):
            continue
        with io.open(os.path.join(KINDS_DIR, fn), encoding='utf-8') as f:
            cfg = json.load(f)
        out[cfg.get('kind', fn[:-5])] = cfg
    return out


# ── 7 处注册点的检查器：(相对路径, 检查正则, 说明) ──
def checks_for(kind, cfg):
    k = re.escape(kind)
    return [
        ('src/lib/archive-store.js',
         r"^\s*%s:\s*\{\s*label:\s*'[^']+'" % k,
         '后端档位 KINDS'),
        ('tools/build-archive-index.js',
         r"^\s*%s:\s*\{\s*$" % k,
         '索引构建 KINDS'),
        ('web/app.js',
         r"^\s*%s:\s*\{\s*title:\s*'[^']+'" % k,
         '前端页面入口 PAGES'),
        ('web/app.js',
         r"ARCHIVE_COLS\.%s\s*=" % k,
         '前端列结构 ARCHIVE_COLS'),
        ('web/app.js',
         r"'%s'," % k,
         '侧边栏 MENU.items'),
        ('src/lib/dashboard.js',
         r"'%s'," % k,
         '大屏统计 ARCHIVE_ORDER'),
        ('src/lib/cockpit.js',
         r"'%s'," % k,
         '驾驶舱统计 ARCHIVE_ORDER'),
        ('src/routes-archive.js',
         r"^\s{2}%s:\s*\{" % k,
         '接口档位白名单 PROFILES'),
    ]


# ── 各处的档位集合（用于「集合一致性」校验）──
# ★ 为什么加这个：手写「7 处检查清单」只能覆盖**已知**的注册点。
#   2026-11-12 实测：漏了 routes-archive.js 的 PROFILES（接口白名单），
#   校验器说「7 处齐全」但线上接口返回「未知档案类型：gov」。
#   → 改为**穷举比对**：各处声明的档位集合必须**完全一致**，
#     少一个就报出来（以后平台再加第 9 个注册点也会被抓到）。
def strip_js_comments(src):
    """★ 剥掉 // 与 /* */ 注释，但保留字符串里的 //（如 https://）。

    为什么必须剥：老版本直接在原文上 findall，注释掉的档位
    `// gov: {...}` 也会被当成「已注册」→ 闸门假绿。
    """
    out = []
    i, n = 0, len(src)
    quote = None
    while i < n:
        c = src[i]
        if quote:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(src[i + 1]); i += 2; continue
            if c == quote:
                quote = None
            i += 1; continue
        if c in ("'", '"', "`"):
            quote = c; out.append(c); i += 1; continue
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            while i < n and src[i] != "\n":
                out.append(" "); i += 1
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "*":
            out.append("  "); i += 2
            while i + 1 < n and not (src[i] == "*" and src[i + 1] == "/"):
                out.append("\n" if src[i] == "\n" else " "); i += 1
            out.append("  "); i += 2; continue
        out.append(c); i += 1
    return "".join(out)


def _collect_kinds(project):
    """收集平台各处声明的档位集合 → {位置名: set(档位)}"""
    out = {}

    def obj_keys(rel, obj_name):
        p = os.path.join(project, rel.replace('/', os.sep))
        if not os.path.exists(p):
            return None
        with io.open(p, encoding='utf-8', newline='') as f:
            src = strip_js_comments(f.read())
        m = re.search(r'const\s+%s\s*=\s*\{([\s\S]*?)\n\};' % re.escape(obj_name), src)
        if not m:
            return None
        keys = set()
        for mm in re.finditer(r'^\s{2}([a-z0-9_]+):\s*\{', m.group(1), re.M):
            keys.add(mm.group(1))
        return keys

    def list_keys(rel, var):
        p = os.path.join(project, rel.replace('/', os.sep))
        if not os.path.exists(p):
            return None
        with io.open(p, encoding='utf-8', newline='') as f:
            src = strip_js_comments(f.read())
        m = re.search(r'const\s+%s\s*=\s*\[([\s\S]*?)\];' % re.escape(var), src)
        if not m:
            return None
        return set(re.findall(r"'([a-z0-9_]+)'", m.group(1)))

    def regex_keys(rel, pat):
        p = os.path.join(project, rel.replace('/', os.sep))
        if not os.path.exists(p):
            return None
        with io.open(p, encoding='utf-8', newline='') as f:
            src = strip_js_comments(f.read())
        return set(re.findall(pat, src, re.M))

    out['后端档位 KINDS'] = obj_keys('src/lib/archive-store.js', 'KINDS')
    out['接口白名单 PROFILES'] = obj_keys('src/routes-archive.js', 'PROFILES')
    out['索引构建 KINDS'] = obj_keys('tools/build-archive-index.js', 'KINDS')
    out['大屏 ARCHIVE_ORDER'] = list_keys('src/lib/dashboard.js', 'ARCHIVE_ORDER')
    out['驾驶舱 ARCHIVE_ORDER'] = list_keys('src/lib/cockpit.js', 'ARCHIVE_ORDER')
    out['前端 PAGES'] = regex_keys('web/app.js', r"^\s{4}([a-z0-9_]+):\s*\{\s*title:")
    # ★ ARCHIVE_COLS 有**两种写法**（2026-11-12 实测）：
    #   ① `var ARCHIVE_COLS = { school: {...}, hotel: {...} }`  ← 对象字面量
    #   ② `ARCHIVE_COLS.lottery = simpleArchiveCol(...)`        ← 单独赋值
    #   只匹配 ② 会把 ① 里的档全报成「缺失」（误报）
    cols = regex_keys('web/app.js', r"ARCHIVE_COLS\.([a-z0-9_]+)\s*=") or set()
    p_web = os.path.join(project, 'web', 'app.js')
    if os.path.exists(p_web):
        with io.open(p_web, encoding='utf-8', newline='') as f:
            src_web = strip_js_comments(f.read())
        m = re.search(r'var\s+ARCHIVE_COLS\s*=\s*\{([\s\S]*?)\n\s*\};', src_web)
        if m:
            for mm in re.finditer(r'^\s{4}([a-z0-9_]+):\s*\{', m.group(1), re.M):
                cols.add(mm.group(1))
    out['前端 ARCHIVE_COLS'] = cols

    # ★ 前端 PAGES 里**不只有档案页**（还有 dashboard/cockpit/screen 等 19 个业务页）
    #   → 判据只看「档案档位有没有漏」，不看「多出来的」（多 = 正常）
    pages = regex_keys('web/app.js', r"^\s{4}([a-z0-9_]+):\s*\{\s*title:")
    out['前端 PAGES'] = pages
    return {k: v for k, v in out.items() if v is not None}


def check_consistency(project):
    """各处档位集合是否一致。返回 (是否一致, 明细)"""
    sets = _collect_kinds(project)
    detail = []
    if len(sets) < 2:
        return True, detail
    # 以「后端档位 KINDS」为基准（它决定平台认哪些档）
    base_name = '后端档位 KINDS'
    base = sets.get(base_name) or set()
    ok_all = True
    for name, ks in sets.items():
        if name == base_name:
            continue
        # ★ 只判「漏」—— 少了 base 里的档才是缺陷。
        #   「多」是正常的（如前端 PAGES 里还有 dashboard/cockpit 等非档案页）
        missing = base - ks
        if missing:
            ok_all = False
            detail.append((name, missing, set()))
    return ok_all, detail


def check_kind(project, kind, cfg):
    """返回 (全部通过?, 明细列表)"""
    detail = []
    ok_all = True
    for rel, pat, desc in checks_for(kind, cfg):
        p = os.path.join(project, rel.replace('/', os.sep))
        if not os.path.exists(p):
            detail.append((desc, rel, False, '文件不存在'))
            ok_all = False
            continue
        with io.open(p, encoding='utf-8', newline='') as f:
            src = f.read()
        hit = re.search(pat, src, re.M) is not None
        detail.append((desc, rel, hit, '' if hit else '未找到注册'))
        if not hit:
            ok_all = False
    return ok_all, detail


def backup(path, stamp):
    bak = '%s.bak-%s' % (path, stamp)
    shutil.copy2(path, bak)
    return bak


def insert_into_kinds_block(project, rel, kind, block, obj_name='KINDS'):
    """在某个对象字面量里插入一个条目（幂等）。

    ★ obj_name 必须传对 —— 不同文件的档位表名字不一样：
      archive-store.js / build-archive-index.js → `const KINDS = {`
      routes-archive.js                     → `const PROFILES = {`
      写死 KINDS → PROFILES 那处插不进去（2026-11-12 实测踩到）。
    """
    p = os.path.join(project, rel.replace('/', os.sep))
    with io.open(p, encoding='utf-8', newline='') as f:
        src = f.read()
    if re.search(r"^\s*%s:\s*\{" % re.escape(kind), src, re.M):
        return False, '已存在'
    m = re.search(r'const\s+%s\s*=\s*\{' % re.escape(obj_name), src)
    if not m:
        return False, '找不到 const %s = {' % obj_name
    end = src.find('\n};', m.end())
    if end < 0:
        return False, '找不到 %s 结束标记' % obj_name
    # ★ 插入内容要跟目标文件的行尾一致（CRLF 文件插 LF 会混用）
    #   实测：routes-archive.js 是全 CRLF → 插入 10 行 LF → 混用
    # ★ 行尾必须跟目标文件一致（CRLF 文件插 LF → 混用 → git diff 全文变化）
    #   实测：routes-archive.js 全 CRLF → 插入 LF → 1056 行 diff（2026-11-12）
    eol = '\r\n' if '\r\n' in src else '\n'
    if eol == '\r\n':
        block = block.replace('\r\n', '\n').replace('\n', '\r\n')
    # ★★ 2026-11-12 修：拼接点会多出一个 CR（实测污染了 routes-archive.js）
    #   src 是用 newline='' 读的 → '\r\n' **原样保留**。
    #   而 end = src.find('\n};') 指向的是 **\n** 那个字节 →
    #   src[:end] 的末尾**已经含有一个 '\r'**（CRLF 的前半截）。
    #   再拼 `src[:end] + eol + block` → '\r' + '\r\n' = '\r\r\n'（多一个 CR）。
    #   → 后果：Node 侧 normalize 只做 '\r\n'→'\n'，残留的孤立 '\r' 让
    #     本地/服务器指纹永远不一致（漂移闸门假红），且文件实际被写坏。
    #   → 修法：切点挪到行首（把 '\r' 一起纳入 tail），拼接前统一去重。
    head = src[:end]
    tail = src[end:]
    if eol == '\r\n':
        # head 末尾若留着 CRLF 的 '\r'，先去掉（行尾由下面的 eol 统一提供）
        if head.endswith('\r'):
            head = head[:-1]
        # tail 若以 '\n' 开头（没有 '\r'），补成 CRLF
        if tail.startswith('\n'):
            tail = '\r' + tail
    new = head + eol + block + tail
    with io.open(p, 'w', encoding='utf-8', newline='') as f:
        f.write(new)
    return True, '已插入'


def insert_after_marker(project, rel, marker, text, pat_guard):
    """在某个标记后插入一行（幂等）。

    ★ text 为空会「假成功」—— 返回 True 但什么都没插，
      上层 if not did 就跳过了真正的插入（2026-11-12 实测踩到）→ 直接拒绝。
    """
    if not text:
        raise ValueError('insert_after_marker: text 不能为空（会假成功）')
    p = os.path.join(project, rel.replace('/', os.sep))
    with io.open(p, encoding='utf-8', newline='') as f:
        src = f.read()
    if re.search(pat_guard, src, re.M):
        return False, '已存在'
    idx = src.find(marker)
    if idx < 0:
        return False, '找不到锚点: %r' % marker[:40]
    ins = idx + len(marker)
    # ★ 行尾与目标文件一致（CRLF 文件插 LF 会混用）
    eol = '\r\n' if '\r\n' in src else '\n'
    if eol == '\r\n':
        text = text.replace('\r\n', '\n').replace('\n', '\r\n')
    new = src[:ins] + text + src[ins:]
    with io.open(p, 'w', encoding='utf-8', newline='') as f:
        f.write(new)
    return True, '已插入'


def _profiles_block(cfg):
    """⑧ routes-archive.js 的 PROFILES 条目（接口层档位白名单）。

    ★ 这处**最容易漏** —— 漏了接口直接返回「未知档案类型：xxx」，
      而前端/索引/菜单都正常（2026-11-12 实测踩到：gov 档注册了 7 处仍查不到）。
    """
    k = cfg['kind']
    return ("""  /* ★ 2026-11-12 由 register-archive-kind.py 自动注册（kinds/%s.json） */
  %s: {
    label: '%s',
    typeCol: '%s',
    typeLabel: '%s',
    rankCol: '%s',
    rankLabel: '%s',
    nameCol: '%s',
    subjectCol: '%s',
  },""" % (k, k, cfg.get('label', k), cfg.get('typeCol', ''),
             cfg.get('typeLabel', '业态'), cfg.get('rankCol', ''),
             cfg.get('rankLabel', ''), cfg.get('nameCol', 'name'),
             cfg.get('idCol', 'subject')))


def gen_blocks(cfg):
    """生成 4 段需要插入的代码。"""
    k = cfg['kind']
    label = cfg.get('label', k)
    icon = cfg.get('icon', 'merchant')
    desc = cfg.get('desc_short') or cfg.get('desc', '')
    typeCol = cfg.get('typeCol', '')
    idCol = cfg.get('idCol', '')
    csv_path = cfg.get('csv_path', '')
    dist_csv = cfg.get('dist_csv', 'national-schools/national-districts.csv')

    # ① archive-store.js KINDS
    b1 = ("  /* ★ 2026-11-12 由 register-archive-kind.py 自动注册（kinds/%s.json） */\n"
          "  %s: { label: '%s', icon: '%s' }," % (k, k, label, icon))

    # ② build-archive-index.js KINDS
    b2 = ("""  /* ★ 2026-11-12 由 register-archive-kind.py 自动注册（kinds/%s.json） */
  %s: {
    csv: path.join(DATA, '%s'),
    label: '%s',
    typeCol: '%s',
    idCol: '%s',
    distCsv: path.join(DATA, '%s'),
  },""" % (k, k, csv_path, label, typeCol, idCol, dist_csv))

    # ③ web/app.js PAGES
    b3 = ("    /* ★ 2026-11-12 由 register-archive-kind.py 自动注册（kinds/%s.json） */\n"
          "    %s: { title: '%s', desc: '%s', icon: '%s', perm: 'archive:view', "
          "render: function () { return BIZ_PAGES.renderArchive('%s'); } },"
          % (k, k, label, desc, icon, k))

    # ④ web/app.js ARCHIVE_COLS
    # ★ col_style=simple → 用平台内置工厂 simpleArchiveCol（标准 7 列，与既有档一致）
    #   col_style=custom → 按 columns 数组生成完整对象（多列/需特殊渲染时用）
    if cfg.get('col_style', 'simple') == 'simple':
        name_head = cfg.get('name_head', '名称')
        type_head = cfg.get('type_head', '业态')
        b4 = ("\n  /* ★ 2026-11-12 由 register-archive-kind.py 自动注册（kinds/%s.json） */\n"
              "  ARCHIVE_COLS.%s = simpleArchiveCol('%s', '%s', '%s', '%s');"
              % (k, k, label, typeCol, name_head, type_head))
        return b1, b2, b3, b4, _profiles_block(cfg)

    cols = cfg.get('columns') or []
    head = [c['title'] for c in cols]
    keys = [c['key'] for c in cols]
    nowrap = [i for i, c in enumerate(cols) if c.get('nowrap')]
    ellip = [i for i, c in enumerate(cols) if c.get('ellip')]
    tags = [i for i, c in enumerate(cols) if c.get('tag')]
    monos = [i for i, c in enumerate(cols) if c.get('mono')]
    head_js = json.dumps(head, ensure_ascii=False)
    keys_js = json.dumps(keys, ensure_ascii=False)
    b4 = """
  /* ★ 2026-11-12 由 register-archive-kind.py 自动注册（kinds/%s.json） */
  ARCHIVE_COLS.%s = {
    label: '%s',
    typeLabel: '%s',
    typeCol: '%s',
    rankCol: '', rankLabel: '',
    head: %s,
    row: function (r) {
      return [%s];
    },
    cell: function (r, i) {
      var cols = %s;
      if (cols[i] && cols[i].tag) {
        var lv = String(r[cols[i].key] || '');
        var cls = 'tag info';
        if (lv === '国家级') cls = 'tag warn';
        else if (lv === '省级') cls = 'tag danger';
        else if (lv === '地市级') cls = 'tag ok';
        return '<span class="' + cls + '">' + esc(lv || '—') + '</span>';
      }
      if (cols[i] && cols[i].mono) return '<span class="mono">' + esc(r[cols[i].key] || '—') + '</span>';
      if (cols[i] && cols[i].ellip) return '<span class="ellip-text">' + esc(r[cols[i].key] || '—') + '</span>';
      return esc(r.__c[i] || '—');
    },
    nowrap: %s,
    ellip: %s,
  };
""" % (k, k, label, cfg.get('typeLabel', '分类'), typeCol, head_js,
       ', '.join('r[%s]' % json.dumps(x, ensure_ascii=False) for x in keys),
       keys_js, json.dumps(nowrap), json.dumps(ellip))
    return b1, b2, b3, b4, _profiles_block(cfg)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--project', required=True, help='admin-server 目录路径')
    ap.add_argument('--kind', default='')
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args()

    kinds = load_kinds()
    if not kinds:
        print('[FATAL] 没读到 kinds 配置: %s' % KINDS_DIR)
        sys.exit(1)

    targets = sorted(kinds) if args.all else [args.kind]
    if not args.all and args.kind not in kinds:
        print('[FATAL] 未注册的 kind: %s（可用: %s）' % (args.kind, ', '.join(sorted(kinds))))
        sys.exit(1)

    # ── --check ──
    if args.check:
        print('=== 档案档位注册校验 ===')
        print('  项目: %s' % args.project)
        print('  kind: %s' % (', '.join(targets)))
        print('')
        bad = 0
        for k in targets:
            cfg = kinds[k]
            if not cfg.get('platform', True):
                print('  【%s】— 未上线到平台（platform=false，跳过）' % k)
                continue
            ok, detail = check_kind(args.project, k, cfg)
            n_missing = sum(1 for d in detail if not d[2])
            print('  【%s】%s' % (k, ('✓ %d 处齐全' % len(detail)) if ok
                                  else '✗ 缺 %d 处' % n_missing))
            for desc, rel, hit, note in detail:
                print('      %s %-28s %s %s' % ('✓' if hit else '✗', desc, rel, note))
            if not ok:
                bad += 1
        print('')
        # ★ 集合一致性：平台各处声明的档位集合必须完全一致
        #   （比「逐个档位查 N 处」更强 —— 能发现**没登记在案**的注册点）
        cons_ok, cons_detail = check_consistency(args.project)
        sets = _collect_kinds(args.project)
        print('=== 各处档位集合一致性 ===')
        base = sets.get('后端档位 KINDS') or set()
        for name, ks in sorted(sets.items()):
            miss = base - ks
            same = '✓' if not miss else '✗'
            note = '' if not miss else '  缺[%s]' % ','.join(sorted(miss))
            print('  %s %-24s %2d 档%s' % (same, name, len(ks), note))
        print('')
        online = [k for k in targets if kinds[k].get('platform', True)]
        print('=== 结果：%d/%d 个档位注册齐全%s ==='
              % (len(online) - bad, len(online),
                 '，各处集合一致' if cons_ok else '，★ 各处集合不一致'))
        sys.exit(1 if (bad or not cons_ok) else 0)

    # ── --apply ──
    if args.apply:
        stamp = time.strftime('%Y%m%d-%H%M%S')
        touched = []
        for k in targets:
            cfg = kinds[k]
            # ★ apply 与 --check 必须用同一份「哪些档该上线」判据。
            #   修复前 --apply --all 会把 platform:false 的已下线档
            #   （leisure / tobacco）也注册进平台 —— check 跳过、apply 不跳过，
            #   两边口径不一致就是「一起绿」的隐患。
            if not cfg.get('platform', True):
                print('=== 跳过 %s（platform=false，已下线，不注册） ===' % k)
                continue
            b1, b2, b3, b4, b5 = gen_blocks(cfg)
            print('=== 注册 %s ===' % k)
            ops = [
                ('src/lib/archive-store.js', b1),
                ('tools/build-archive-index.js', b2),
                ('src/routes-archive.js', b5),
            ]
            for rel, block in ops:
                p = os.path.join(args.project, rel.replace('/', os.sep))
                if not os.path.exists(p):
                    print('  ! %s 不存在，跳过' % rel)
                    continue
                backup(p, stamp)
                # ★ routes-archive.js 的档位表叫 PROFILES，不是 KINDS
                obj = 'PROFILES' if rel.endswith('routes-archive.js') else 'KINDS'
                did, msg = insert_into_kinds_block(args.project, rel, k, block, obj_name=obj)
                print('  %s %-34s %s' % ('✓' if did else '-', rel, msg))
                if did:
                    touched.append(p)

            # web/app.js 三处
            p = os.path.join(args.project, 'web', 'app.js')
            if os.path.exists(p):
                backup(p, stamp)
                # ③ PAGES：插在 PAGES 对象的 police 条目之后
                #   ★ 不能先调一次「空插入」来探路 —— 空插入也会返回 True，
                #     导致真正带内容的第二次调用被 if not did 跳过（2026-11-12 实测踩到）
                did, msg = insert_after_marker(
                    args.project, 'web/app.js',
                    "render: function () { return BIZ_PAGES.renderArchive('police'); } },",
                    '\n' + b3,
                    r"^\s*%s:\s*\{\s*title:" % re.escape(k))
                print('  %s web/app.js PAGES         %s' % ('✓' if did else '-', msg))
                if did:
                    touched.append(p)

                # ④ ARCHIVE_COLS：插在 ARCHIVE_COLS.police 之后
                # ★ 守卫正则要同时覆盖两种风格：
                #   simple → ARCHIVE_COLS.xxx = simpleArchiveCol(...)
                #   custom → ARCHIVE_COLS.xxx = { ... }
                #   之前只匹配 `{` → simple 风格**重复插入**（2026-11-12 实测踩到）
                did, msg = insert_after_marker(
                    args.project, 'web/app.js',
                    "  ARCHIVE_COLS.police.typeLabel = '机构类型';",
                    b4,
                    r"ARCHIVE_COLS\.%s\s*=" % re.escape(k))
                print('  %s web/app.js ARCHIVE_COLS  %s' % ('✓' if did else '-', msg))
                if did:
                    touched.append(p)

                # ⑤ MENU.items：插在 menu_after 之后
                after = cfg.get('menu_after')
                if after:
                    did, msg = insert_after_marker(
                        args.project, 'web/app.js',
                        "        '%s'," % after,
                        "\n        '%s'," % k,
                        r"^\s*'%s'," % re.escape(k))
                    print('  %s web/app.js MENU          %s' % ('✓' if did else '-', msg))
                    if did:
                        touched.append(p)

            # ⑥⑦ ARCHIVE_ORDER
            for rel in ('src/lib/dashboard.js', 'src/lib/cockpit.js'):
                p = os.path.join(args.project, rel.replace('/', os.sep))
                if not os.path.exists(p):
                    continue
                backup(p, stamp)
                # ★ 守卫不能用「行首锚点」：既有档位常写在同一行里
                #   （dashboard/cockpit 的 `'smoke', 'lottery', 'hotel', ...`）。
                #   行首锚点匹配不到 → 误判「不存在」→ 重复插入一行，
                #   而 --check 的集合比对（set）看不出重复 → 假绿。
                did, msg = insert_after_marker(
                    args.project, rel,
                    "  'police',",
                    "\n  '%s'," % k,
                    r"'%s'," % re.escape(k))
                print('  %s %-34s %s' % ('✓' if did else '-', rel, msg))
                if did:
                    touched.append(p)

        print('')
        print('改动文件 %d 个，备份后缀 .bak-%s' % (len(set(touched)), stamp))
        print('')
        print('=== 自动校验 ===')
        rc = os.system('%s %s --project "%s" --check --all'
                       % (sys.executable, os.path.abspath(__file__), args.project))
        sys.exit(0 if rc == 0 else 1)

    ap.error('需要 --check 或 --apply')


if __name__ == '__main__':
    main()
