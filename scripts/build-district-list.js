#!/usr/bin/env node
/**
 * 行政区划清单生成器 —— 生成抓取用的 adcode 清单（CSV）
 *
 * 数据源：国家统计局《统计用区划代码和城乡划分代码》/ 人社部区划代码表
 *         （GB/T 2260 六位 adcode，与高德 city 参数**天然对齐**）
 *
 * ★ 为什么必须用 adcode 而不是名称
 *   全国 34 组同名区县（「开发区公安分局」22 个、「高新区公安分局」12 个）。
 *   city=名称 → 命中第一个同名 → 串到别的省。city=<adcode> → 精确命中。
 *
 * 数据源优先级（自动按序尝试）：
 *   ① --from <csv>       已有的区划 CSV（自带 adcode 列）→ 直接转成清单
 *   ② --from <xlsx>      官方区划 Excel → 解析出 省/市/区县 三级
 *   ③ --province <码>    在线从高德拉（用 restapi 的 district 接口）
 *
 * 用法：
 *   node build-district-list.js --from 全国分区.xlsx --out districts.csv
 *   node build-district-list.js --province 530000 --out yn.csv
 *   node build-district-list.js --from existing.csv --out districts.csv
 */
'use strict';

const fs = require('fs');
const path = require('path');
const http = require('http');
const https = require('https');
const { URL } = require('url');

const argv = process.argv.slice(2);
function arg(k, d) {
  const hit = argv.find((a) => a === `--${k}` || a.startsWith(`--${k}=`));
  if (!hit) return d;
  const i = argv.indexOf(hit);
  return hit.includes('=') ? hit.split('=').slice(1).join('=') : (argv[i + 1] ?? d);
}

const KEY = process.env.AMAP_KEY || arg('key', '911f324142b11603572a1251d16f0c71');
const FROM = arg('from', '');
const PROVINCE = arg('province', '');
const OUT = arg('out', 'districts.csv');

function httpGet(urlStr, timeoutMs = 25000) {
  return new Promise((resolve, reject) => {
    const u = new URL(urlStr);
    const mod = u.protocol === 'https:' ? https : http;
    const req = mod.request(u, {
      method: 'GET',
      headers: {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0 Safari/537.36',
        'Referer': 'https://www.amap.com/',
        'Accept': 'application/json, text/plain, */*',
      },
    }, (res) => {
      let body = '';
      res.setEncoding('utf8');
      res.on('data', (c) => { body += c; });
      res.on('end', () => resolve(body));
    });
    req.setTimeout(timeoutMs, () => req.destroy(new Error('超时')));
    req.on('error', reject);
    req.end();
  });
}

/* ── 在线拉取（高德 district 接口） ─────────────────────────── */
async function fetchDistrict(adcodeOrName, subdistrict) {
  const p = new URLSearchParams({
    platform: 'JS', s: 'rsv3', logversion: '2.0', key: KEY,
    sdkversion: '2.3.5.13', subdistrict: String(subdistrict),
    extensions: 'all',
    /* ★ 用 keywords 传 adcode 或省名 —— 不传就返回**全国**所有区县。
     *   （试过 x-om-areas，参数被忽略，返回 20 个无关的县级单位。） */
    keywords: adcodeOrName,
  });
  const url = 'https://restapi.amap.com/v3/config/district?' + p.toString();
  let d;
  try {
    d = JSON.parse(await httpGet(url));
  } catch (e) {
    throw new Error('district 接口请求失败: ' + e.message);
  }
  if (!d || d.status !== '1') {
    throw new Error('district 接口返回 status=' + (d && d.status) + ' info=' + (d && d.info)
      + '（该 key 可能没有行政区查询权限）');
  }
  return d.districts || [];
}

/** 把高德 district 树摊平成「省/市/区县」三级行
 *
 * ★ 高德的 district 树层级：省级 → 市级 → 区县级 → 街道/乡镇级
 *   subdistrict=2 正好到区县层；再深一层就是乡镇（几百条，没用）。
 */
function flatten(nodes, provinceName, cityName, out, depth) {
  for (const n of nodes) {
    const ad = String(n.adcode || '');
    const name = n.name || '';
    const lv = String(n.level || '');
    if (depth === 0) {
      out.push({ adcode: ad, level: 'province', name, city_name: '', province: name });
      flatten(n.districts || [], name, '', out, 1);
    } else if (depth === 1) {
      out.push({ adcode: ad, level: 'city', name, city_name: name, province: provinceName });
      flatten(n.districts || [], provinceName, name, out, 2);
    } else {
      /* 区县级；直辖市的市级节点本身就是「市局」层（110100），下面直接是分局 */
      out.push({ adcode: ad, level: 'county', name, city_name: cityName, province: provinceName });
    }
  }
}

/* ── 从 Excel 解析（用 python 侧的 openpyxl，这里调它） ────── */
function parseExcelViaPython(file) {
  const { execFileSync } = require('child_process');
  const py = `
import sys, json, re
try:
    import openpyxl
except ImportError:
    print(json.dumps({"ok": False, "err": "缺 openpyxl：pip install openpyxl"})); sys.exit(0)
wb = openpyxl.load_workbook(sys.argv[1], data_only=True, read_only=True)
out = []
IS = re.compile(r'^\\d{6}$')
for sn in wb.sheetnames:
    ws = wb[sn]
    rows = []
    for r in ws.iter_rows(values_only=True):
        rows.append(['' if c is None else str(c).strip() for c in r])
    # 找「名称列」：含中文且长度 2~12
    for ri, row in enumerate(rows):
        for ci, v in enumerate(row):
            if IS.match(v):
                # 右侧第一列非纯数字的当名称
                nm = ''
                for k in range(ci + 1, min(ci + 4, len(row))):
                    cand = row[k]
                    if cand and not IS.match(cand) and re.match(r'^[\\u4e00-\\u9fa5]', cand):
                        nm = cand; break
                if nm:
                    out.append({"code": v, "name": nm, "row": ri, "sheet": sn})
                break
print(json.dumps({"ok": True, "rows": out}, ensure_ascii=False))
`;
  const tmp = path.join(require('os').tmpdir(), '_district_parse_' + Date.now() + '.py');
  fs.writeFileSync(tmp, py, 'utf8');
  try {
    const stdout = execFileSync('python', [tmp, FROM], { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
    const r = JSON.parse(stdout);
    if (!r.ok) throw new Error(r.err);
    return r.rows;
  } finally {
    try { fs.unlinkSync(tmp); } catch (e) {}
  }
}

/* ── 主流程 ─────────────────────────────────────────────────── */
(async () => {
  const rows = [];

  if (FROM && /\.xlsx?$/i.test(FROM)) {
    console.log('【源】解析 Excel: ' + FROM);
    if (!fs.existsSync(FROM)) { console.error('[FATAL] 文件不存在'); process.exit(1); }
    const parsed = parseExcelViaPython(FROM);
    if (!parsed.length) { console.error('[FATAL] 没解析出 6 位区划码'); process.exit(1); }
    /* Excel 里是「省级 + 市级 + 县级」平铺，按码长与前缀归组 */
    const byCode = new Map();
    for (const r of parsed) {
      const code = r.code;
      if (!byCode.has(code)) byCode.set(code, { code, name: r.name, row: r.row, sheet: r.sheet });
    }
    const codes = [...byCode.keys()].sort();
    /* 省市县归属：6 位码前 4 位 = 市，前 2 位 = 省 */
    const nameOf = (c) => (byCode.get(c) ? byCode.get(c).name : '');
    for (const c of codes) {
      const prov = c.slice(0, 2) + '0000';
      const city = c.slice(0, 4) + '00';
      rows.push({
        adcode: c,
        level: c.endsWith('0000') ? 'province' : (c.endsWith('00') ? 'city' : 'county'),
        name: nameOf(c),
        city_name: c.endsWith('0000') ? '' : nameOf(city),
        province: nameOf(prov),
      });
    }
    console.log('【解析】' + codes.length + ' 个区划码');
  } else if (FROM && /\.csv$/i.test(FROM)) {
    console.log('【源】读取已有 CSV: ' + FROM);
    const txt = fs.readFileSync(FROM, 'utf8').replace(/^﻿/, '');
    const lines = txt.split('\n').map((l) => l.trim()).filter(Boolean);
    const head = lines[0].split(',').map((h) => h.replace(/"/g, '').trim());
    const iAd = head.indexOf('adcode');
    if (iAd < 0) { console.error('[FATAL] CSV 必须有 adcode 列，实际: ' + head.join(',')); process.exit(1); }
    for (const l of lines.slice(1)) {
      const c = l.split(',').map((x) => x.replace(/"/g, '').trim());
      if (!c[iAd]) continue;
      const r = { adcode: c[iAd] };
      head.forEach((h, i) => { if (i !== iAd) r[h] = c[i] || ''; });
      rows.push(r);
    }
  } else if (PROVINCE) {
    console.log('【源】在线拉取省级区划: ' + PROVINCE);
    /* subdistrict=2 → 省/市/区县 三级（再深就是乡镇，几百条没用） */
    const tree = await fetchDistrict(PROVINCE, 2);
    flatten(tree, '', '', rows, 0);
    console.log('【拉取】' + rows.length + ' 个节点');
  } else {
    console.error('[FATAL] 缺 --from 或 --province');
    console.error('  例：--from 全国分区.xlsx   或   --province 530000');
    process.exit(1);
  }

  if (!rows.length) { console.error('[FATAL] 无有效数据'); process.exit(1); }

  /* 输出 CSV（统一列） */
  const cols = ['adcode', 'level', 'name', 'county_name', 'city_name', 'province'];
  const csvCell = (x) => {
    const s = x === undefined || x === null ? '' : String(x);
    return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  };
  fs.mkdirSync(path.dirname(path.resolve(OUT)), { recursive: true });
  const out = [cols.join(',')];
  for (const r of rows) {
    out.push([
      r.adcode, r.level || '',
      r.name || r.county_name || '',
      r.county_name || r.name || '',
      r.city_name || '', r.province || '',
    ].map(csvCell).join(','));
  }
  fs.writeFileSync(OUT, out.join('\n') + '\n', 'utf8');

  const lv = {};
  for (const r of rows) lv[r.level || 'county'] = (lv[r.level || 'county'] || 0) + 1;
  console.log('\n【完成】' + rows.length + ' 个区划码 → ' + path.resolve(OUT));
  console.log('  层级: ' + JSON.stringify(lv));
  console.log('\n★ 下一步：node amap-poi-fetch.js --counties ' + OUT + ' --types <码> --out var/poi');
})().catch((e) => { console.error('[FATAL]', e && e.stack || e); process.exit(1); });
