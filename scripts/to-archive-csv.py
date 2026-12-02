#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把抓到的 POI 数据转成「甲级平台档案库」的标准 CSV（通用转换器）。

平台档案索引（tools/build-archive-index.js）要求 CSV 表头固定为：
    province, city_name, county_name, <typeCol>, name, <idCol>, address, tel, type, lng, lat, poi_id

★★★ 通用化（2026-11-12）★★★
  原来 kind 是**硬编码**的（leisure/tobacco/lottery 三选一），加新类别必须改代码。
  现在改成**配置驱动**：
    · `kinds/<kind>.json`  —— 声明 typeCol / idCol / 字段映射 / 过滤规则 / 可选清洗模块
    · `kinds/<kind>_rules.py` —— 可选插件，实现 `clean(rows) -> (kept, stats)`
  → **加新档 = 加一个 json（+ 可选 rules 模块），不改本文件。**

用法：
    # 通用（读 kinds/<kind>.json）
    python to-archive-csv.py --kind gov --input gov.jsonl --output gov.csv

    # 旧用法**完全兼容**（kind 走配置，行为不变）
    python to-archive-csv.py --kind leisure --input ktv-classified.jsonl --output leisure.csv

    # 列出所有已注册 kind
    python to-archive-csv.py --list-kinds

★ 关键：平台是**按 CSV 行偏移量**建索引的，
  所以字段名必须严格对上，且行顺序即索引顺序。
"""
import argparse
import csv
import io
import json
import os
import sys
import collections

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
KINDS_DIR = os.path.join(SKILL_DIR, 'kinds')

# ★ 向后兼容：原来硬编码的三个 kind，配置缺失时用这里的兜底定义
LEGACY_SPECS = {
    'leisure': ('leisure_type', 'leisure_subject', '娱乐场所档案'),
    'tobacco': ('tobacco_type', 'tobacco_subject', '烟酒电子烟档案'),
    'lottery': ('lottery_type', 'lottery_subject', '彩票网点档案'),
}


def load_kind(kind):
    """载入 kind 配置。优先 kinds/<kind>.json，其次用硬编码兜底。"""
    p = os.path.join(KINDS_DIR, kind + '.json')
    if os.path.exists(p):
        with io.open(p, encoding='utf-8') as f:
            cfg = json.load(f)
        cfg.setdefault('kind', kind)
        return cfg, p
    if kind in LEGACY_SPECS:
        typeCol, idCol, label = LEGACY_SPECS[kind]
        cfg = {
            'kind': kind, 'label': label, 'typeCol': typeCol, 'idCol': idCol,
            'filter': {'field': 'is_' + ('lottery' if kind == 'lottery'
                                         else 'tobacco' if kind == 'tobacco' else 'ktv'),
                       'truthy': True},
            'subject': {'field': 'subject', 'fallback': 'poi_name',
                        'strip_bracket_suffix': True},
            'field_map': {
                'province': 'province', 'city_name': 'city_name',
                'county_name': 'county_name', 'type_col': typeCol,
                'name': 'poi_name', 'address': 'address', 'tel': 'tel',
                'type_raw': 'poi_type', 'lng': 'lng', 'lat': 'lat',
                'poi_id': 'poi_id',
            },
            'rules': '',
        }
        return cfg, '(硬编码兜底)'
    return None, None


def list_kinds():
    ks = []
    if os.path.isdir(KINDS_DIR):
        for fn in sorted(os.listdir(KINDS_DIR)):
            if fn.endswith('.json'):
                ks.append(fn[:-5])
    for k in LEGACY_SPECS:
        if k not in ks:
            ks.append(k)
    print('已注册 kind（%d 个）：' % len(ks))
    for k in ks:
        cfg, src = load_kind(k)
        if not cfg:
            continue
        has_rules = ' +规则模块' if cfg.get('rules') else ''
        print('  %-12s %-16s typeCol=%-14s idCol=%-14s [%s]%s'
              % (k, cfg.get('label', ''), cfg.get('typeCol', ''),
                 cfg.get('idCol', ''), os.path.basename(src) if src != '(硬编码兜底)' else src,
                 has_rules))
    return ks


def load_rules(modname):
    """载入清洗规则插件（kinds/<modname>.py）。

    插件接口（**两种都支持**）：
      ① 流式（推荐）：`clean_one(row) -> (keep: bool, row: dict)`
         → 大数据量用这个，峰值内存恒定
      ② 批量：`clean(rows) -> (kept, stats)`
         → 小数据量用这个
    转换器**优先用流式接口**。
    """
    if not modname:
        return None
    p = os.path.join(KINDS_DIR, modname + '.py')
    if not os.path.exists(p):
        raise SystemExit('[FATAL] 规则模块不存在: ' + p)
    import importlib.util
    spec = importlib.util.spec_from_file_location(modname, p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, 'clean') and not hasattr(mod, 'clean_one'):
        raise SystemExit('[FATAL] 规则模块缺 clean(rows) 或 clean_one(row): ' + p)
    return mod


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--kind', default='', help='档案档位名（见 --list-kinds）')
    ap.add_argument('--input', default='')
    ap.add_argument('--output', default='')
    ap.add_argument('--field', default='', help='覆盖分类字段名（默认用配置的 type_col 映射）')
    ap.add_argument('--list-kinds', action='store_true')
    args = ap.parse_args()

    if args.list_kinds:
        list_kinds()
        return
    if not args.kind or not args.input or not args.output:
        ap.error('需要 --kind / --input / --output（或用 --list-kinds 看已注册项）')
    # ★ 不在 argparse 层写死 choices —— 档位是**配置驱动**的，
    #   新增 kinds/<kind>.json 即生效，写死 choices 会让新档用不了。
    if load_kind(args.kind)[0] is None:
        print('[FATAL] 未注册的 kind: %s（用 --list-kinds 看可用项）' % args.kind)
        sys.exit(1)

    cfg, src = load_kind(args.kind)
    if not cfg:
        print('[FATAL] 未注册的 kind: %s（用 --list-kinds 看可用项）' % args.kind)
        sys.exit(1)

    typeCol = cfg['typeCol']
    idCol = cfg['idCol']
    label = cfg.get('label', args.kind)
    fmap = cfg.get('field_map', {})
    flt = cfg.get('filter') or None
    subj_cfg = cfg.get('subject') or {}

    def s(v):
        return (str(v) if v is not None else '').strip()

    def get(r, key):
        """按 field_map 取源字段；未配置则退回标准字段名本身。"""
        return r.get(fmap.get(key, key))

    def subject_of(r):
        """主体名称：优先配置的 subject 字段，退回 fallback 字段。"""
        v = s(r.get(subj_cfg.get('field', 'subject')))
        if v:
            return v
        nm = s(r.get(subj_cfg.get('fallback', 'poi_name')))
        if subj_cfg.get('strip_bracket_suffix'):
            if '（' in nm:
                nm = nm.split('（')[0].strip()
            if '(' in nm:
                nm = nm.split('(')[0].strip()
        return nm

    def strip_prefix(nm, r):
        """去掉名称前面的行政区前缀（省/市/县），得简称。
        配置 `name_strip_prefix: true` 时启用。
        例：「XX市XX区人民政府」→「人民政府」
        ★ 主体名（subject）保持**全称**不变 → 全称放 idCol，简称放 name 列。
        """
        for key in ('province', 'city_name', 'county_name'):
            p = s(r.get(fmap.get(key, key)))
            if p and nm.startswith(p):
                rest = nm[len(p):].strip()
                if rest:
                    return rest
        return nm

    # ── ① 读入前先算总量提示（流式，不缓存）──
    strip_pre = bool(cfg.get('name_strip_prefix'))

    # ★★★ 全流式：读一行 → 映射 → 清洗 → 写一行 → 丢弃 ★★★
    #   为什么必须流式：全量 rows 列表实测 RSS 6.4 GB（180 万行 × dict）
    #   → 再 fork 子进程（Excel）→ 父子抢内存 → 被 OOM 杀掉（2026-11-12 实测）。
    #   → 峰值内存恒定在几百 MB。

    def map_row(r):
        """源行 → 标准字段行。"""
        nm = s(get(r, 'name'))
        st = {
            'province': s(get(r, 'province')),
            'city_name': s(get(r, 'city_name')),
            'county_name': s(get(r, 'county_name')),
            'type_col': s(get(r, 'type_col')),
            'name': strip_prefix(nm, r) if strip_pre else nm,
            'subject': subject_of(r),
            'address': s(get(r, 'address')),
            'tel': s(get(r, 'tel')),
            'type_raw': s(get(r, 'type_raw')),
            'lng': get(r, 'lng') if get(r, 'lng') not in (None, '') else '',
            'lat': get(r, 'lat') if get(r, 'lat') not in (None, '') else '',
            'poi_id': s(get(r, 'poi_id')),
            # ★ 剥前缀前的原名 —— rules 插件要靠它判层级（简称已丢掉区划前缀）
            '_full_name': nm,
        }
        # 透传源字段（不覆盖已映射的标准字段）→ 插件能拿到 typecode / gov_type
        for k, v in r.items():
            if k not in st:
                st[k] = v
        return st

    out = os.path.abspath(args.output)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    # ★★★ 行终止符必须用 '\n'，不能用 csv 模块默认的 '\r\n' ★★★
    #   平台的索引构建脚本（tools/build-archive-index.js）按字节扫描换行：
    #       if (b2[i] === 0x0a) { ... }        ← 只认 LF
    #   用 CRLF 时 '\r' 会留在行内容里：
    #   - 行尾的 '\r' 读的时候会被 replace(/\r$/,'') 洗掉（无害）
    #   - 但**跨块时 carry 拼接**会把 '\r' 留在**字段中间** → 出现「��酒店」这种乱码
    #     （实测：香港那条 362304 行，只此 1 行乱码，因为它正好在块边界上）
    #   → 所以必须 lineterminator='\n'。
    header = ['province', 'city_name', 'county_name', typeCol, 'name',
              idCol, 'address', 'tel', 'type', 'lng', 'lat', 'poi_id']
    extra = cfg.get('extra_cols') or []

    rules = load_rules(cfg.get('rules'))
    streaming = rules is not None and hasattr(rules, 'clean_one')
    batch = []      # 仅批量插件接口用到

    n_read = n_keep = n_drop = 0
    drop_reason = {}
    tc = collections.Counter()
    subj_set = set()
    tel_cnt = 0
    stats = {}

    f = io.open(out, 'w', encoding='utf-8-sig', newline='')
    w = csv.writer(f, quoting=csv.QUOTE_MINIMAL, lineterminator='\n')
    w.writerow(header + extra)

    def emit(st):
        nonlocal n_keep, tel_cnt
        w.writerow([st.get('province', ''), st.get('city_name', ''), st.get('county_name', ''),
                    st.get('type_col', ''), st.get('name', ''), st.get('subject', ''),
                    st.get('address', ''), st.get('tel', ''), st.get('type_raw', ''),
                    st.get('lng', ''), st.get('lat', ''), st.get('poi_id', '')]
                   + [st.get(c, '') for c in extra])
        n_keep += 1
        tc[st.get('type_col', '')] += 1
        subj_set.add(st.get('subject', ''))
        if st.get('tel'):
            tel_cnt += 1

    for line in open(args.input, encoding='utf-8'):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        n_read += 1
        if flt:
            keep = r.get(flt.get('field', ''))
            if flt.get('truthy', True):
                if not keep:
                    n_drop += 1
                    continue
            elif keep == flt.get('equals'):
                pass
        st = map_row(r)
        if streaming:
            ok, st = rules.clean_one(st)
            if not ok:
                n_drop += 1
                drop_reason[st.get('_drop_reason') or 'other'] = \
                    drop_reason.get(st.get('_drop_reason') or 'other', 0) + 1
                continue
            emit(st)
        elif rules is None:
            # 无规则插件 → 直接写出
            emit(st)
        else:
            batch.append(st)

    if rules and not streaming:
        # 批量插件接口（小数据量）
        st2, stats = rules.clean(batch)
        print('  清洗：公安排除 %d · 企业噪声 %d%s'
              % (stats.get('police_dropped', 0), stats.get('corp_dropped', 0),
                 (' · 性质修正 %d' % stats['type_fixed']) if stats.get('type_fixed') else ''))
        for st in st2:
            emit(st)
    f.close()

    print('【%s】读入 %d 条 → 写出 %d 行（配置: %s）'
          % (label, n_read, n_keep,
             os.path.basename(src) if src != '(硬编码兜底)' else src))
    if drop_reason:
        # ★ 清洗剔除明细必须打印出来 —— 否则「排除了多少公安」无从核对
        names = {'police': '公安排除', 'corp': '企业噪声', 'out_of_scope': '超出收录范围'}
        detail = ' · '.join('%s %d' % (names.get(k, k), v)
                            for k, v in sorted(drop_reason.items()))
        print('  清洗剔除：%s' % detail)
    if not n_keep:
        print('[FATAL] 无可保留数据')
        sys.exit(1)
    if streaming and hasattr(rules, 'clean_one'):
        pass

    # ── ⑤ 统计 ──
    subj = len(subj_set)
    tel = tel_cnt
    print('【%s】写出 %d 行 × %d 列 → %s'
          % (label, n_keep, len(header) + len(extra), out))
    print('  业态 %d 类：%s' % (len(tc), dict(tc.most_common())))
    print('  主体名称 %d ｜ 有电话 %d（%.1f%%）'
          % (subj, tel, tel * 100.0 / max(n_keep, 1)))
    print('  大小 %.1f MB' % (os.path.getsize(out) / 1024.0 / 1024.0))


if __name__ == '__main__':
    main()
