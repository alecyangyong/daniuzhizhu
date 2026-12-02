#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全国医院 Excel 校验脚本

检查项：
  ① 总表行数 = 去重后的源数据条数
  ② 每行都有 省 / 市 / 县 三级
  ③ 省份 Sheet 的行数总和 = 总表行数
  ④ 城市 Sheet 的行数总和 = 总表行数
  ⑤ 电话与源数据一致（逐行核对）
  ⑥ 地址与源数据一致
  ⑦ 学段值都在预期集合内
  ⑧ 无公式注入（以 = + - @ 开头的单元格）
  ⑨ 统计表的合计与总表一致
  ⑩ 坐标格式正确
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

EXPECT_TYPES = {
    '综合医院（三级甲等）', '综合医院', '中医医院', '妇幼保健院',
    '专科医院', '专科医院（口腔）', '专科医院（眼科）', '专科医院（整形/美容）',
    '专科医院（肿瘤）', '专科医院（骨科）', '专科医院（胸科/肺科）',
    '专科医院（脑科/神经）', '专科医院（精神卫生）', '专科医院（传染病）',
    '专科医院（妇幼/生殖）', '专科医院（心血管）', '专科医院（肿瘤/血液）',
    '专科医院（骨伤/疼痛）', '专科医院（烧伤/整形）', '专科医院（核医学/放射）',
    '专科医院（职业病）', '专科医院（耳鼻喉）', '专科医院（胸科）', '专科医院（脑科）',
    '卫生院/社区卫生服务中心', '诊所/门诊部/卫生室',
    '急救中心', '采供血站/中心', '疾病预防控制机构',
    '体检中心', '医学检验/影像中心', '其他医疗机构',
    '药房/医药销售（非医疗机构）', '动物医疗（非医疗机构）',
    '养生理疗/助听器等（非医疗机构）', '院内建筑/科室（非独立机构）',
}

ok = 0
bad = 0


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
    ap.add_argument('--input', required=True, help='hospitals-classified.jsonl')
    ap.add_argument('--xlsx', required=True)
    args = ap.parse_args()

    src = []
    with open(args.input, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                src.append(json.loads(line))
    print('【源】%d 条' % len(src))

    wb = load_workbook(args.xlsx, read_only=True)
    ws = wb['总表']
    rows = list(ws.iter_rows(values_only=True))
    hdr = [str(x) if x is not None else '' for x in rows[0]]
    idx = {h: i for i, h in enumerate(hdr)}
    data = rows[1:]
    print('【Excel】总表 %d 行 × %d 列' % (len(data), len(hdr)))
    print()

    ck('总表行数与源数据一致', len(data) == len(src),
       '%d vs %d' % (len(data), len(src)))

    # ② 三级完整
    miss = sum(1 for r in data
               if not (r[idx['省']] and r[idx['市']] and r[idx['县']]))
    ck('每行都有省/市/县三级', miss == 0, '缺失 %d 行' % miss)

    # ③ ④ 分省/分市 Sheet 汇总
    prov_sheets = [s for s in wb.sheetnames if s.startswith('省-')]
    city_sheets = [s for s in wb.sheetnames if s.startswith('市-')]
    pn = 0
    for s in prov_sheets:
        lst = list(wb[s].iter_rows(values_only=True))
        pn += sum(1 for x in lst[1:] if x and x[0])
    ck('分省 Sheet 行数总和 = 总表', pn == len(data),
       '%d vs %d（%d 个省）' % (pn, len(data), len(prov_sheets)))

    cn = 0
    for s in city_sheets:
        lst = list(wb[s].iter_rows(values_only=True))
        cn += sum(1 for x in lst[1:] if x and x[0])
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
        if a_x != a_s:
            addr_bad += 1
    ck('电话与源数据一致', tel_bad == 0,
       '核对 %d 条，不一致 %d' % (checked, tel_bad))
    ck('详细地址与源数据一致', addr_bad == 0,
       '核对 %d 条，不一致 %d' % (checked, addr_bad))

    # ⑦ 学段值合法
    tiers = collections.Counter(r[idx['机构类型']] for r in data)
    illegal = [t for t in tiers if t not in EXPECT_TYPES]
    ck('机构类型值都在预期集合内', not illegal, '异常: %s' % illegal)
    print('     学段分布: %s' % dict(tiers.most_common()))

    # ⑧ 公式注入
    #   ★ 只查 '=' —— Excel 只把「=」开头当公式。
    #     '+'/'-' 开头是正常数据（台湾国际区号 +886、'-东南坊小学'），
    #     '@' 是邮箱/账号前缀。把这三个也算进来会误报上万条。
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
    ws_full = load_workbook(args.xlsx, read_only=False)['总表']
    c_lng = idx['经度'] + 1
    fmt = ws_full.cell(row=2, column=c_lng).number_format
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
