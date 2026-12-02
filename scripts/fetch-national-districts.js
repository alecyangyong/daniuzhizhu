#!/usr/bin/env node
/**
 * 全国省 → 市 → 县 三级区划拉取器（并行）
 *
 * 一次性拉齐全国 34 个省级单位的区划树，输出扁平 CSV：
 *   adcode, level, name, county_name, city_name, province, province_code, city_code
 *
 * ★ 用法：
 *   node fetch-national-districts.js --out national-districts.csv
 *   node fetch-national-districts.js --out x.csv --provinces 530000,110000   # 只拉指定省
 *
 * ★ 为什么不用关键词批量拉：
 *   keywords=中国 只返回顶层「中华人民共和国」；
 *   keywords=100000 也只返回自己。必须逐个省级单位拉。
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
const OUT = arg('out', 'national-districts.csv');
const PROV_LIST = String(arg('provinces', '')).split(',').map((s) => s.trim()).filter(Boolean);
const CONCURRENCY = Math.max(1, Number(arg('concurrency', '6')));

function httpGet(urlStr, timeoutMs = 30000) {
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

async function fetchDistrict(keywords, subdistrict) {
  const p = new URLSearchParams({
    platform: 'JS', s: 'rsv3', logversion: '2.0', key: KEY,
    sdkversion: '2.3.5.13', subdistrict: String(subdistrict),
    extensions: 'all', keywords: String(keywords),
  });
  const d = JSON.parse(await httpGet('https://restapi.amap.com/v3/config/district?' + p.toString()));
  if (!d || d.status !== '1') {
    throw new Error('status=' + (d && d.status) + ' info=' + (d && d.info));
  }
  return d.districts || [];
}

/** 已知 34 个省级单位的国标码（不含港澳台） */
const PROVINCES = [
  ['110000', '北京市'], ['120000', '天津市'], ['130000', '河北省'], ['140000', '山西省'],
  ['150000', '内蒙古自治区'], ['210000', '辽宁省'], ['220000', '吉林省'], ['230000', '黑龙江省'],
  ['310000', '上海市'], ['320000', '江苏省'], ['330000', '浙江省'], ['340000', '安徽省'],
  ['350000', '福建省'], ['360000', '江西省'], ['370000', '山东省'], ['410000', '河南省'],
  ['420000', '湖北省'], ['430000', '湖南省'], ['440000', '广东省'], ['450000', '广西壮族自治区'],
  ['460000', '海南省'], ['500000', '重庆市'], ['510000', '四川省'], ['520000', '贵州省'],
  ['530000', '云南省'], ['540000', '西藏自治区'], ['610000', '陕西省'], ['620000', '甘肃省'],
  ['630000', '青海省'], ['640000', '宁夏回族自治区'], ['650000', '新疆维吾尔自治区'],
  ['710000', '台湾省'], ['810000', '香港特别行政区'], ['820000', '澳门特别行政区'],
].filter(([c]) => !PROV_LIST.length || PROV_LIST.includes(c));

(async () => {
  const rows = [];
  let cursor = 0;
  const stats = { done: 0, err: 0, nodes: 0 };

  async function worker() {
    while (true) {
      const i = cursor++;
      if (i >= PROVINCES.length) return;
      const [code, name] = PROVINCES[i];
      try {
        /* subdistrict=2 → 省/市/区县 三级 */
        const tree = await fetchDistrict(code, 2);
        const root = tree[0] || {};
        const provName = root.name || name;
        let nCity = 0, nCounty = 0;
        for (const city of (root.districts || [])) {
          const cityCode = String(city.adcode || '');
          const cityName = city.name || '';
          rows.push({
            adcode: cityCode, level: 'city', name: cityName,
            county_name: '', city_name: cityName,
            province: provName, province_code: code, city_code: cityCode,
          });
          nCity++;
          for (const cty of (city.districts || [])) {
            const ctyCode = String(cty.adcode || '');
            if (!ctyCode) continue;
            rows.push({
              adcode: ctyCode, level: 'county', name: cty.name || '',
              county_name: cty.name || '', city_name: cityName,
              province: provName, province_code: code, city_code: cityCode,
            });
            nCounty++;
          }
        }
        stats.nodes += nCity + nCounty;
        console.log('  ✓ ' + provName + ' → ' + nCity + ' 市 / ' + nCounty + ' 区县');
      } catch (e) {
        stats.err++;
        console.log('  ✗ ' + name + ' (' + code + ') → ' + e.message);
      }
      stats.done++;
    }
  }

  console.log('【拉取】' + PROVINCES.length + ' 个省级单位，并发 ' + CONCURRENCY);
  const ws = [];
  for (let i = 0; i < CONCURRENCY; i++) ws.push(worker());
  await Promise.all(ws);

  /* 排序：按省 → 市 → 区县（adcode 字典序天然满足） */
  rows.sort((a, b) => a.adcode.localeCompare(b.adcode));

  const cols = ['adcode', 'level', 'name', 'county_name', 'city_name',
                'province', 'province_code', 'city_code'];
  const csvCell = (x) => {
    const s = x === undefined || x === null ? '' : String(x);
    return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  };
  const out = [cols.join(',')];
  for (const r of rows) out.push(cols.map((c) => csvCell(r[c])).join(','));

  fs.mkdirSync(path.dirname(path.resolve(OUT)), { recursive: true });
  fs.writeFileSync(OUT, out.join('\n') + '\n', 'utf8');

  const lv = {};
  for (const r of rows) lv[r.level] = (lv[r.level] || 0) + 1;
  console.log('\n【完成】' + stats.done + ' 个省 ｜ 市级 ' + (lv.city || 0)
    + ' ｜ 县级 ' + (lv.county || 0) + ' ｜ 错 ' + stats.err);
  console.log('【输出】' + path.resolve(OUT));
})().catch((e) => { console.error('[FATAL]', e && e.stack || e); process.exit(1); });
