#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全国彩票网点名录 · Excel 校验

检查项：
  ① 总表行数 = 去重后的源数据条数
  ② 每行都有 省 / 市 / 县 三级
  ③ 省份 Sheet 行数总和 = 总表行数
  ④ 城市 Sheet 行数总和 = 总表行数
  ⑤ 场所全称与源数据一致（★ 必须有 —— 字段名不匹配会整列为空且不报错）
  ⑥ 详细地址与源数据一致
  ⑦ 联系电话与源数据一致
  ⑧ 业态值都在业主点名的 4 类内
  ⑨ ★ 4 类每一类都必须有量
  ⑩ 无公式注入（= 开头）
  ⑪ 统计表合计与总表一致
  ⑫ 坐标格式正确
"""
import argparse
import collections
import json
import os
import sys

try:
    from openpyxl import load_workbook
except ImportError:
    print('[FATAL] 缺 openpyxl')
    sys.exit(1)

EXPECT_TYPES = {'体彩店', '福彩店', '彩票店', '刮刮乐'}

# 每类的最小合理量（低于此说明漏抓或规则失效）
# ★ 刮刮乐天然稀少（全国只有几百个带「刮刮乐」字样的店名）
# ★ 阈值按 2026-11-06 实测校准：
#   刮刮乐天然稀少（全国只有 172 个店名带「刮刮乐」字样）
#   彩票店也少（多数网点都写明「中国体育彩票」「中国福利彩票」）
MIN_COUNT = {
    '体彩店': 100000, '福彩店': 80000, '彩票店': 2000, '刮刮乐': 100,
}

ok = 0
bad = 0


def _read_numfmt(xlsx, col_idx):
    """从 xlsx 的 XML 直接读某列的 number_format（不重开 workbook）"""
    import re
    import zipfile
    with zipfile.ZipFile(xlsx) as z:
        numfmts = {}
        try:
            st = z.read('xl/styles.xml').decode('utf-8', 'ignore')
            for m in re.finditer(r'<numFmt numFmtId="(\d+)" formatCode="([^"]*)"', st):
                numfmts[int(m.group(1))] = m.group(2)
        except KeyError:
            return 'General'
        target = None
        for n in z.namelist():
            if n.startswith('xl/worksheets/sheet') and n.endswith('.xml'):
                target = n
                break
        if not target:
            return 'General'
        data = z.read(target).decode('utf-8', 'ignore')
        m = re.search(r'<row[^>]*r="2"[^>]*>(.*?)</row>', data, re.S)
        if not m:
            return 'General'
        cells = re.findall(r'<c\b[^>]*?(?:/>|>.*?</c>)', m.group(1), re.S)
        if col_idx > len(cells):
            return 'General'
        cm = re.search(r's="(\d+)"', cells[col_idx - 1])
        if not cm:
            return 'General'
        sidx = int(cm.group(1))
        cm2 = re.search(r'<cellXfs[^>]*>(.*?)</cellXfs>', st, re.S)
        if not cm2:
            return 'General'
        xfs = re.findall(r'<xf\b[^>]*?(?:/>|>.*?</xf>)', cm2.group(1), re.S)
        if sidx >= len(xfs):
            return 'General'
        nf = re.search(r'numFmtId="(\d+)"', xfs[sidx])
        if not nf:
            return 'General'
        return numfmts.get(int(nf.group(1)), 'General')


def ck(name, cond, detail=''):
    global ok, bad
    if cond:
        ok += 1
        print('  [OK] %s %s' % (name, detail))
    else:
        bad += 1
        print('  [XX] %s —— %s' % (name, detail))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', required=True, help='lottery-classified.jsonl')
    ap.add_argument('--xlsx', required=True)
    args = ap.parse_args()

    src = []
    with open(args.input, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if not r.get('is_lottery'):
                continue
            src.append(r)
    print('【源】%d 条（保留彩票网点）' % len(src))

    wb = load_workbook(args.xlsx, read_only=True)

    # ★ 总表可能因 1048576 行上限被拆成多个 Sheet
    main_sheets = [s for s in wb.sheetnames
                    if s == '总表' or (s.startswith('总表') and s[2:].isdigit())]
    main_sheets.sort(key=lambda s: 0 if s == '总表' else int(s[2:]))
    print('【Excel】总表 Sheet %d 个（%s）' % (len(main_sheets), ' + '.join(main_sheets)))

    data = []
    hdr = []
    for sn in main_sheets:
        it = wb[sn].iter_rows(values_only=True)
        h = [str(x) if x is not None else '' for x in next(it)]
        if not hdr:
            hdr = h
        for row in it:
            if row and row[0] is not None:
                data.append(row)
    idx = {h: i for i, h in enumerate(hdr)}
    print('【Excel】总表 %d 行 × %d 列\n' % (len(data), len(hdr)))

    ck('总表行数与源数据一致', len(data) == len(src),
       '%d vs %d' % (len(data), len(src)))

    miss = sum(1 for r in data
               if not (r[idx['省']] and r[idx['市']] and r[idx['县']]))
    ck('每行都有省/市/县三级', miss == 0, '缺失 %d 行' % miss)

    prov_sheets = [s for s in wb.sheetnames if s.startswith('省-')]
    city_sheets = [s for s in wb.sheetnames if s.startswith('市-')]
    pn = 0
    for s in prov_sheets:
        for i, x in enumerate(wb[s].iter_rows(values_only=True)):
            if i and x and x[0] is not None:
                pn += 1
    ck('分省 Sheet 行数总和 = 总表', pn == len(data),
       '%d vs %d（%d 个省）' % (pn, len(data), len(prov_sheets)))

    cn = 0
    for s in city_sheets:
        for i, x in enumerate(wb[s].iter_rows(values_only=True)):
            if i and x and x[0] is not None:
                cn += 1
    ck('分市 Sheet 行数总和 = 总表', cn == len(data),
       '%d vs %d（%d 个市）' % (cn, len(data), len(city_sheets)))

    src_map = {}
    for r in src:
        src_map[r.get('poi_id', '')] = r
    name_bad = name_empty = addr_bad = tel_bad = 0
    checked = 0
    for r in data:
        s = src_map.get(r[idx['POI_ID']])
        if not s:
            continue
        checked += 1
        n_x = str(r[idx['场所全称']] or '').strip()
        n_s = str(s.get('poi_name') or '').strip()
        if n_x.startswith("'") and n_x[1:] == n_s:
            n_x = n_s
        if not n_x:
            name_empty += 1
        elif n_x != n_s:
            name_bad += 1
        a_x = str(r[idx['详细地址']] or '').strip()
        a_s = str(s.get('address') or '').strip()
        if a_x.startswith("'") and a_x[1:] == a_s:
            a_x = a_s
        if a_x in ('[]', '{}'):
            a_x = ''
        if a_s in ('[]', '{}'):
            a_s = ''
        if a_x != a_s:
            addr_bad += 1
        t_x = str(r[idx['联系电话']] or '').strip()
        t_s = str(s.get('tel') or '').strip()
        if t_x != t_s:
            tel_bad += 1
    ck('场所全称与源数据一致', name_bad == 0 and name_empty == 0,
       '核对 %d 条，不一致 %d，空值 %d' % (checked, name_bad, name_empty))
    ck('详细地址与源数据一致', addr_bad == 0,
       '核对 %d 条，不一致 %d' % (checked, addr_bad))
    ck('联系电话与源数据一致', tel_bad == 0,
       '核对 %d 条，不一致 %d' % (checked, tel_bad))

    types = collections.Counter(r[idx['业态']] for r in data)
    illegal = [t for t in types if t not in EXPECT_TYPES]
    ck('业态值都在业主点名的 4 类内', not illegal, '异常: %s' % illegal)
    print('     业态分布: %s' % dict(types.most_common()))

    thin = []
    for t, need in MIN_COUNT.items():
        got = types.get(t, 0)
        if got < need:
            thin.append('%s %d<%d' % (t, got, need))
    ck('★ 4 类业态均有足量', not thin, '／'.join(thin) if thin else '全部达标')

    inject = 0
    for r in data:
        for v in r:
            if isinstance(v, str) and v[:1] == '=':
                inject += 1
                break
    ck('无公式注入（= 开头）', inject == 0, '可疑单元格 %d 个' % inject)

    total_in_stat = None
    for r in wb['统计'].iter_rows(values_only=True):
        if r and r[0] == '总记录数':
            total_in_stat = r[1]
            break
    ck('统计表总数与总表一致', total_in_stat == len(data),
       '%s vs %d' % (total_in_stat, len(data)))

    fmt = _read_numfmt(args.xlsx, idx['经度'] + 1)
    ck('经度列为 6 位小数格式', '0.000000' in str(fmt), str(fmt))

    print()
    print('【结果】%d 项通过，%d 项失败' % (ok, bad))
    print('  记录 %d 条 ｜ 有电话 %d ｜ 有地址 %d'
          % (len(data),
             sum(1 for r in data if r[idx['联系电话']]),
             sum(1 for r in data if r[idx['详细地址']])))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
