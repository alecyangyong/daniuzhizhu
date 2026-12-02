#!/usr/bin/env node
/**
 * 高德 POI 分类码探测器 —— 零依赖版
 *
 * 用途：给定一个大类码（如 140000 科教文化服务），自动枚举出高德实际使用的细分码。
 * 原理：大类查询会返回该类下的 POI，每个 POI 带自己的 typecode —— 收集去重即可。
 * 好处：以后要抓新行业（医院/加油站/超市/养老院…）不必去官网下码表，跑一下就有。
 *
 * 用法：
 *   node discover-typecodes.js --type 140000 --city 530100
 *   node discover-typecodes.js --type 190000 --city 110100   # 政府机构及社会团体
 *   node discover-typecodes.js --type 090000 --city 530100   # 医疗保健
 *   node discover-typecodes.js --type 140000 --city 530100 --json   # 机器可读输出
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
const TYPE = arg('type', '140000');
const CITY = arg('city', '530100');
const PAGES = Math.max(1, Number(arg('pages', '8')));
const OFFSET = Math.min(50, Number(arg('offset', '50')));
const AS_JSON = argv.includes('--json');
const OUT = arg('out', '');

function httpGet(urlStr, timeoutMs = 25000) {
  return new Promise((resolve, reject) => {
    const u = new URL(urlStr);
    const mod = u.protocol === 'https:' ? https : http;
    const req = mod.request(u, {
      method: 'GET',
      headers: {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
          + '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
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

function buildUrl(page) {
  const p = new URLSearchParams({
    platform: 'JS', s: 'rsv3', logversion: '2.0', key: KEY,
    sdkversion: '2.3.5.13', city: CITY, types: TYPE,
    page: String(page), offset: String(OFFSET),
    extensions: 'all', citylimit: 'true', children: '',
    language: 'zh_cn', type_: 'KEYWORD', antiCrab: 'true', keywords: '',
  });
  return 'https://restapi.amap.com/v3/place/text?' + p.toString();
}

(async () => {
  const seen = new Map();
  let total = 0;
  for (let pi = 1; pi <= PAGES; pi++) {
    let d;
    try {
      d = JSON.parse(await httpGet(buildUrl(pi)));
    } catch (e) {
      console.log('  第' + pi + '页失败: ' + e.message);
      break;
    }
    if (!d || d.status !== '1') {
      console.log('  第' + pi + '页 status=' + (d && d.status) + ' info=' + (d && d.info));
      break;
    }
    const pois = d.pois || [];
    if (!pois.length) break;
    for (const p of pois) {
      /* ★ typecode 可能是**多值组合**（如 "141200|141400" = 同时是学校和培训机构）。
       *   必须按 | 拆开，逐个登记 —— 否则「按细分码拉」会漏掉组合型 POI。 */
      const raw = String(p.typecode || '');
      if (!raw) continue;
      for (const tc of raw.split('|')) {
        const code = tc.trim();
        if (!code) continue;
        if (!seen.has(code)) {
          seen.set(code, { typecode: code, type: p.type || '', n: 0, sample: p.name || '' });
        }
        seen.get(code).n++;
      }
    }
    total = Number(d.count) || total;
    process.stdout.write('  第' + pi + '页 ' + pois.length + ' 条，累积细分码 '
      + seen.size + ' 个（count=' + total + '）\r');
    await new Promise((r) => setTimeout(r, 300));
  }
  console.log('');

  const list = [...seen.values()].sort((a, b) => a.typecode.localeCompare(b.typecode));

  if (AS_JSON) {
    const out = { big_type: TYPE, probe_city: CITY, claimed_count: total, sub_types: list };
    console.log(JSON.stringify(out, null, 1));
    if (OUT) {
      fs.mkdirSync(path.dirname(OUT), { recursive: true });
      fs.writeFileSync(OUT, JSON.stringify(out, null, 1), 'utf8');
      console.log('已写 ' + path.resolve(OUT));
    }
    process.exit(0);
  }

  console.log('=== 大类 ' + TYPE + ' 的细分码（共 ' + list.length + ' 个）===');
  for (const v of list) {
    console.log('  ' + v.typecode.padEnd(10) + ' ' + (v.type || '').slice(0, 46).padEnd(48)
      + ' 命中 ' + String(v.n).padStart(4) + '  例: ' + (v.sample || '').slice(0, 20));
  }
  console.log('\n可直接用的 type 列表：');
  console.log(list.map((v) => v.typecode).join(','));
  console.log('\n★ 注意：大类的 count（' + total + '）通常虚高 —— 翻页到上限就断。');
  console.log('  必须按上面的细分码逐个拉，才能拿全。');
  process.exit(0);
})().catch((e) => { console.error('[FATAL]', e && e.stack || e); process.exit(1); });
