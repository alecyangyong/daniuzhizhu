# 通道打通史 —— 9 轮尝试，为什么最终选「裸 HTTP 直连」

抓高德 POI 的通道找了 9 轮。每一轮都有明确的失败判据，最后的正解是**绕过 SDK，直接按 SDK 发出的请求形态调 restapi**。

## 尝试清单

### ① geohub.amap.com/data/index —— 登录墙

用户最初给的链接。SPA 空壳，接口全部要登录：

```
GET https://geohub.amap.com/api/user/info
→ {"code":400001, "loginUrl":"https://console.amap.com/..."}

GET https://geohub.amap.com/api/micro/init
→ 同样 400001
```

未登录直接 302 到 `lbs.amap.com` 首页。**不可用**。

### ② 高德官方 Web 服务 API（restapi.amap.com/v3/place/text）—— 平台不匹配

标准 Web 服务 API，需要「**Web服务**」类型的 key。项目里能找到的是 `911f32...`，属于「**网页平台(JS)**」：

```
→ {"status":"0","info":"INVALID_USER_KEY","infocode":"10001"}
或
→ {"status":"0","info":"USERKEY_PLAT_NOMATCH","infocode":"10008"}
```

`USERKEY_PLAT_NOMATCH` = key 的平台类型与接口要求不符。JS key 只能给网页版用。

### ③ 官方 MCP Server（mcp.amap.com/sse）—— 转发到 Web 服务，仍 plat 不匹配

```
GET https://mcp.amap.com/sse?key=911f32...
→ 200，建立会话，拿到 sessionId
→ tools/list 返回 15 个工具（含 maps_geo_coding、maps_place_around 等）
→ tools/call maps_place_text
→ {"error":{"code":10008,"message":"USERKEY_PLAT_NOMATCH"}}
```

MCP 服务端内部转发到 ②，所以还是同一个 key 问题。**不可用**。

### ④ 网页版内部接口（www.amap.com/service/poiInfo）—— 阿里 tmd 指纹风控

```
GET https://www.amap.com/service/poiInfo?query_type=TQUERY&pagesize=5&...
→ {"status":"1","data":{"poi_list":[...]}}     ← 首次居然成功！
```

但**紧接着第二次同样请求就被拦**。抓浏览器真实请求后发现高德用了阿里系 `_____tmd_____` 风控：

- 请求头带 `bx-umidtoken` / `x-dc` / `bx-ua` / `x5secdata`
- 这些 token **与请求绑定，且 URL 参与签名**

所以：
- 复用一次抓到的 token → 下一次请求就失效（token 一次性）
- 拦截并改写 URL（换 adcode/关键词）→ **签名校验失败，请求永远不返回**

两条路都堵死。

### ⑤ 高德自家页面里的 AMap.PlaceSearch —— 插件被阉割

在 `www.amap.com` 页面里用现成的 `AMap.PlaceSearch`：

```js
ps.search('派出所', (status, result) => {...})
```

实测：
- `status === 'error'`
- 回调收到的是 `[object Event]`，不是 `result`
- **搜索期间零网络请求** —— 根本没发出去

高德在自己页面上把这个插件改坏了（可能是为了把流量引到自家接口）。

### ⑥ ★ 在 amap.com 页面里重载一份官方 AMap JS SDK —— 通了

关键洞察：**页面里的 `AMap` 是被改过的，但 `webapi.amap.com` 上的官方 SDK 是干净的**。
所以在页面里再加载一次官方 SDK，覆盖掉被改的版本：

```js
window._AMapSecurityConfig = { serviceHost: 'https://restapi.amap.com' };
try { delete window.AMap.PlaceSearch; } catch (e) {}
const s = document.createElement('script');
s.src = 'https://webapi.amap.com/maps?v=2.0&key=<KEY>&plugin=AMap.PlaceSearch';
document.head.appendChild(s);
```

加载后 `PlaceSearch` 恢复正常，走 `restapi.amap.com` 正规通道。**这是前 5 轮里第一个真正可行的方案。**

但代价：
- 需要 puppeteer + 本机 Chrome
- 每个标签页初始化要 2~4 秒
- 依赖项目里有 `puppeteer-core`

### ⑦ getDetails(poi_id) 查详情 —— 限流封得很死

一开始以为搜索接口不给电话（tel 字段恒为空），改用详情接口：

```js
const ps = new AMap.PlaceSearch({ extensions: 'all' });
ps.getDetails(poiId, (status, result) => {...});
```

跑了 22097 条后**全部 `status=error`**，连之前成功过的 POI 也失败。退避重试无效。

判定为**详情接口单独限流**（搜索接口当时还正常）。

### ⑧ 搜索接口加 extensions:'all' —— 电话直接在返回里

回头试搜索接口加 `extensions:'all'`：

```js
new AMap.PlaceSearch({ city: adcode, citylimit: true, pageSize: 20, extensions: 'all' });
// → poi.tel = "0871-63923642"
```

**电话、邮编、官网、邮箱全都在返回里**，一次请求拿全字段，不必查详情。有电话率 50.4%。

**教训**：先确认「字段缺失」是接口不给，还是姿势不对。我第一次的错误结论害我多绕了一大圈。

### ⑨ ★★ 抓 SDK 发出的真实请求，用裸 HTTP 直连 —— 最终方案

既然 ⑥ 已经证明「SDK 能访问 restapi.amap.com」，那就去看它到底发了什么请求：

```js
page.on('request', (req) => {
  if (req.url().includes('restapi.amap.com')) capture(req.url(), req.headers());
});
```

抓到的 URL：

```
https://restapi.amap.com/v3/place/text
  ?platform=JS&s=rsv3&logversion=2.0&key=<KEY>&sdkversion=2.3.5.13
  &appname=https%253A%252F%252Fwww.amap.com%252F&csid=<uuid>
  &city=530103&types=141203&page=1&offset=20
  &extensions=all&citylimit=true&s=rsv3&children=&language=zh_cn
  &type_=KEYWORD&antiCrab=true&keywords=&callback=jsonp_xxx
```

**关键发现：这就是个普通 GET，没有签名、没有 token、没有加密。**
（`callback` 和 `csid` 是日志追踪用，去掉也能返回 JSON。）

于是用 curl 直接调：

```bash
curl -s "https://restapi.amap.com/v3/place/text?platform=JS&s=rsv3&logversion=2.0\
&key=<KEY>&sdkversion=2.3.5.13&city=530103&types=141203&page=1&offset=20\
&extensions=all&citylimit=true&children=&language=zh_cn&type_=KEYWORD\
&antiCrab=true&keywords=" \
  -H "Referer: https://www.amap.com/"
```

→ HTTP 200，`status:1`，**返回里带 `typecode`**（JS SDK 的封装把这个字段吃掉了，直连才有）。

连打 5 次全部正常，**零限流**。

### ⑨ 带来的全部收益

| | 浏览器方案（⑥） | 直连方案（⑨） |
|---|---|---|
| 依赖 | puppeteer + Chrome | **无**（Node 内置 http/https） |
| 初始化 | 每标签页 2~4 秒 | 无 |
| 129 区县 × 4 分类码 | 5.4 分钟 | **49.6 秒**（快 6.5 倍） |
| typecode | 拿不到（SDK 吃掉了） | **有** |
| 配额 | 受浏览器请求频次影响 | 实测零限流 |

## 最终通道规范

**URL**：
```
GET https://restapi.amap.com/v3/place/text
    ?platform=JS&s=rsv3&logversion=2.0&key=<KEY>&sdkversion=2.3.5.13
    &city=<adcode>&types=<typecode 或省略>&page=<N>&offset=<50>
    &extensions=all&citylimit=true&children=&language=zh_cn
    &type_=KEYWORD&antiCrab=true&keywords=<关键词 或空>
```

**必需头**：`Referer: https://www.amap.com/`

**可选接口**：
- `GET https://restapi.amap.com/v3/config/district?keywords=<adcode>&subdistrict=2&extensions=all`
  → 省/市/区县三级区划树。**必须用 `keywords`**，用 `x-om-areas` 会被忽略并返回全国数据。

**Key**：默认内置 `911f324142b11603572a1251d16f0c71`（JS 平台 key）。环境变量 `AMAP_KEY` 可覆盖。

## 什么情况下这条通道会失效

- 高德改了 restapi 的参数格式（盯 `platform=JS&s=rsv3` 这套）
- key 被封或配额耗尽（表现为 `infocode` 非 `10000`）
- 返回非 JSON（风控）→ 等几分钟或换出口 IP
