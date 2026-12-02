#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全国休闲娱乐场所 Excel 校验脚本

检查项（10 项）：
  ① 总表行数 = 去重后的源数据条数
  ② 每行都有 省 / 市 / 县 三级
  ③ 省份 Sheet 的行数总和 = 总表行数
  ④ 城市 Sheet 的行数总和 = 总表行数
  ⑤ 电话与源数据一致（逐行核对）
  ⑥ 地址与源数据一致
  ⑦ 业态值都在预期集合内
  ⑧ 无公式注入（以 = 开头的单元格）
  ⑨ 统计表的合计与总表一致
  ⑩ 坐标格式正确
  ⑪ ★业态分布合理性：15 类业主点名的业态**每一类都必须有量**
      （茶室/桑拿/木桶浴曾经只有 523/285/248 条 → 这项能直接抓出漏抓）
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

# 业主点名的 15 类 + 兜底类，全部必须非空
EXPECT_TYPES = {
    '养生馆', '修脚店', '茶室', '棋牌室', '台球室', '木桶浴',
    '足疗店', '按摩店', '游戏厅', '网吧', '桑拿', '汗蒸', '推拿店',
    '美容/美发',
    '其他休闲娱乐',
}

# 15 类里每类的最小合理量（低于此说明漏抓或规则失效）
# ★ 阈值按 2026-11-05 实测结果校准：
#   桑拿/木桶浴 天然稀少（高德里这两类基本混在 071400 洗浴推拿里），
#   但只要不为 0 就说明规则生效；给 300 的下限即可。
MIN_COUNT = {
    '养生馆': 10000, '修脚店': 5000, '茶室': 20000, '棋牌室': 10000,
    '台球室': 10000, '木桶浴': 300, '足疗店': 10000, '按摩店': 10000,
    '游戏厅': 5000, '网吧': 10000, '桑拿': 300, '汗蒸': 1000,
    '推拿店': 300, '美容/美发': 50000,
}

ok = 0
bad = 0


def _read_numfmt(xlsx, sheet_name, col_idx):
    """从 xlsx 的 XML 直接读某列的 number_format（不重开 workbook）

    ★ 用法：校验百万行的大表时，load_workbook(read_only=False) 会把整表再载入一遍，
      内存和时间都翻倍。这里直接解压 xl/worksheets/*.xml 看 styles。
    """
    import re
    import zipfile
    with zipfile.ZipFile(xlsx) as z:
        # 找 styles.xml 里的 numFmt 定义
        numfmts = {}
        try:
            st = z.read('xl/styles.xml').decode('utf-8', 'ignore')
            for m in re.finditer(r'<numFmt numFmtId="(\d+)" formatCode="([^"]*)"', st):
                numfmts[int(m.group(1))] = m.group(2)
        except KeyError:
            return 'General'
        # 找 sheet xml
        target = None
        for n in z.namelist():
            if n.startswith('xl/worksheets/sheet') and n.endswith('.xml'):
                target = n
                break
        if not target:
            return 'General'
        data = z.read(target).decode('utf-8', 'ignore')
        # 找第一行的第 col_idx 个单元格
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
        # cellXfs 第 sidx 个 xf 的 numFmtId
        cm2 = re.search(r'<cellXfs[^>]*>(.*?)</cellXfs>', st, re.S)
        if not cm2:
            return 'General'
        xfs = re.findall(r'<xf\b[^>]*?(?:/>|>.*?</xf>)', cm2.group(1), re.S)
        if sidx >= len(xfs):
            return 'General'
        nf = re.search(r'numFmtId="(\d+)"', xfs[sidx])
        if not nf:
            return 'General'
        fid = int(nf.group(1))
        return numfmts.get(fid, 'General')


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
    ap.add_argument('--input', required=True, help='leisure-classified.jsonl')
    ap.add_argument('--xlsx', required=True)
    args = ap.parse_args()

    src = []
    with open(args.input, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            # ★ 只统计 is_leisure=True 的（Excel 里也只写这些）
            if not r.get('is_leisure'):
                continue
            src.append(r)
    print('【源】%d 条（保留业态）' % len(src))

    wb = load_workbook(args.xlsx, read_only=True)

    # ★ 总表可能因 1048576 行上限被**拆成多个 Sheet**（「总表」「总表2」…）
    #   实测踩过：只读「总表」→ 行数比源数据少 13 万，其他检查连带全错。
    main_sheets = [s for s in wb.sheetnames
                    if s == '总表' or (s.startswith('总表') and s[2:].isdigit())]
    main_sheets.sort(key=lambda s: 0 if s == '总表' else int(s[2:]))
    print('【Excel】总表 Sheet %d 个（%s）' % (len(main_sheets), ' + '.join(main_sheets)))

    data = []
    hdr = []
    for sn in main_sheets:
        ws = wb[sn]
        it = ws.iter_rows(values_only=True)
        h = [str(x) if x is not None else '' for x in next(it)]
        if not hdr:
            hdr = h
        for row in it:
            if row and row[0] is not None:
                data.append(row)
    idx = {h: i for i, h in enumerate(hdr)}
    print('【Excel】总表 %d 行 × %d 列' % (len(data), len(hdr)))
    print()

    ck('总表行数与源数据一致', len(data) == len(src),
       '%d vs %d' % (len(data), len(src)))

    # ② 三级完整
    miss = sum(1 for r in data
               if not (r[idx['省']] and r[idx['市']] and r[idx['县']]))
    ck('每行都有省/市/县三级', miss == 0, '缺失 %d 行' % miss)

    # ③ ④ 分省/分市 Sheet 汇总
    #   ★ 流式统计，别 list() 全量载入 —— 453 个 Sheet × 百万行会吃光内存
    prov_sheets = [s for s in wb.sheetnames if s.startswith('省-')]
    city_sheets = [s for s in wb.sheetnames if s.startswith('市-')]
    pn = 0
    for s in prov_sheets:
        for i, x in enumerate(wb[s].iter_rows(values_only=True)):
            if i == 0:
                continue
            if x and x[0] is not None:
                pn += 1
    ck('分省 Sheet 行数总和 = 总表', pn == len(data),
       '%d vs %d（%d 个省）' % (pn, len(data), len(prov_sheets)))

    cn = 0
    for s in city_sheets:
        for i, x in enumerate(wb[s].iter_rows(values_only=True)):
            if i == 0:
                continue
            if x and x[0] is not None:
                cn += 1
    ck('分市 Sheet 行数总和 = 总表', cn == len(data),
       '%d vs %d（%d 个市）' % (cn, len(data), len(city_sheets)))

    # ⑤ ⑥ 电话 / 地址 与源一致
    src_map = {}
    for r in src:
        src_map[r.get('poi_id', '')] = r
    tel_bad = 0
    addr_bad = 0
    checked = 0
    for r in data:
        pid = r[idx['POI_ID']]
        s = src_map.get(pid)
        if not s:
            continue
        checked += 1
        t_x = str(r[idx['联系电话']] or '').strip()
        t_s = str(s.get('tel') or '').strip()
        if t_x != t_s:
            tel_bad += 1
        a_x = str(r[idx['详细地址']] or '').strip()
        a_s = str(s.get('address') or '').strip()
        # ★ 表里可能加了前置单引号（防公式注入）→ 去掉再比
        if a_x.startswith("'") and a_x[1:] == a_s:
            a_x = a_s
        # ★ 源里可能是高德的空数组 []，Excel 已归一成空 → 两边都归一后再比
        if a_x in ('[]', '{}'):
            a_x = ''
        if a_s in ('[]', '{}'):
            a_s = ''
        if a_x != a_s:
            addr_bad += 1
    ck('电话与源数据一致', tel_bad == 0,
       '核对 %d 条，不一致 %d' % (checked, tel_bad))
    ck('详细地址与源数据一致', addr_bad == 0,
       '核对 %d 条，不一致 %d' % (checked, addr_bad))

    # ⑤⑦ 场所全称与源数据一致
    #   ★ 这项必须有！实测踩过：抓取器写的是 `poi_name`，
    #     Excel 脚本读的是 `name` → 名称列**整列为空**，
    #     而其它检查（行数/电话/地址）**全都通过**，非常隐蔽。
    name_bad = 0
    name_empty = 0
    for r in data:
        pid = r[idx['POI_ID']]
        s = src_map.get(pid)
        if not s:
            continue
        n_x = str(r[idx['场所全称']] or '').strip()
        n_s = str(s.get('poi_name') or s.get('name') or '').strip()
        # ★ 表里可能加了前置单引号（防公式注入）→ 去掉再比。
        #   实测有 19 个名称以 + - @ 开头（'+晴新中式美睫美甲美肤'、'-小帅造型'…）
        if n_x.startswith("'") and n_x[1:] == n_s:
            n_x = n_s
        if not n_x:
            name_empty += 1
        elif n_x != n_s:
            name_bad += 1
    ck('场所全称与源数据一致', name_bad == 0 and name_empty == 0,
       '核对 %d 条，不一致 %d，空值 %d' % (checked, name_bad, name_empty))

    # ⑦ 业态值合法
    types = collections.Counter(r[idx['业态']] for r in data)
    illegal = [t for t in types if t not in EXPECT_TYPES]
    ck('业态值都在预期集合内', not illegal, '异常: %s' % illegal)
    print('     业态分布: %s' % dict(types.most_common()))

    # ⑪ ★业态分布合理性：15 类每一类都必须有量
    thin = []
    for t, need in MIN_COUNT.items():
        got = types.get(t, 0)
        if got < need:
            thin.append('%s %d<%d' % (t, got, need))
    ck('15 类业主点名业态均有足量', not thin, '／'.join(thin) if thin else '全部达标')

    # ⑧ 公式注入
    inject = 0
    for r in data:
        for v in r:
            if isinstance(v, str) and v[:1] == '=':
                inject += 1
                break
    ck('无公式注入（= 开头）', inject == 0, '可疑单元格 %d 个' % inject)

    # ⑨ 统计表合计
    ws2 = wb['统计']
    srows = list(ws2.iter_rows(values_only=True))
    total_in_stat = None
    for r in srows:
        if r and r[0] == '总记录数':
            total_in_stat = r[1]
            break
    ck('统计表总数与总表一致', total_in_stat == len(data),
       '%s vs %d' % (total_in_stat, len(data)))

    # ⑩ 坐标格式
    #   ★ 别用 load_workbook(read_only=False) 重开全表 —— 270MB 的表会再载入一次，
    #     内存和时间都翻倍。直接读 xlsx 里的 XML 看 numFmt。
    fmt = _read_numfmt(args.xlsx, '总表', idx['经度'] + 1)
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
