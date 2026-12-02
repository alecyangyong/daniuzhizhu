# 百度地图通道 · 实测记录（2026-11-11）

> 高德通道见 `channel-history.md`。本文只讲**百度**。
> 结论先行：**百度能当补充通道，不能当主力通道。**

---

## 一、一句话结论

| 用途 | 结论 |
| --- | --- |
| 全国百万级抓取 | ❌ **用高德**。百度要浏览器会话，慢一个量级 |
| 给高德 POI **补完整地址**（省+市+区） | ✅ **百度更好**（高德常只给"凤岗镇雁田祥新东路83号"，缺省市） |
| 拿**细分类标签**（派出所/交警大队/街道办事处） | ✅ **百度独有**（高德只有一长串 typecode 路径） |
| 拿**分时段营业时间** | ✅ **百度独有**（高德只有 `open_time` 一句话） |
| 拿**业务标签**（如"居住证办理"） | ✅ **百度独有** |
| 拿**邮编** | ❌ **百度没有这个字段**（实测 POI 详情里也无） |
| 拿**经纬度** | ⚠️ 百度只给**墨卡托**，见第四节 |

---

## 二、为什么百度必须走浏览器

百度的 web 端接口（`qt=s` 搜索 / `qt=bd` 行政区）都要求 **auth 签名**：

```
https://map.baidu.com/?qt=ssn&t=...&auth=af%3DBwvcvGcxVPCd74ZUE%3DTBBv4MPdWV8uxNTEBTHLL...
```

★ 签名由页面 JS 从会话 cookie 算出，**没有「裸调 + 固定 key」的路径**（高德就是有）。

**实测证据**：

| 试法 | 结果 |
| --- | --- |
| 裸调 `qt=s`（不带 auth） | HTTP 200，但 **POI 数 0**（返回的是城市建议列表） |
| 裸调 `qt=bd` | HTTP 200，`result.count=0`（结构里根本没有结果项） |
| 裸调 `qt=ssn` | 返回未登录用户信息，**没有 auth** |
| 裸调 `qt=inv` / `qt=rgc`（逆地理） | 返回 **HTML 首页**（这两个接口 web 端已废弃） |
| **浏览器页面上下文内 fetch** | ✅ **正常返回 POI 列表** |

→ 所以脚本是 **puppeteer 驱动**，在页面上下文里发请求（自动带签名）。

---

## 三、真正的搜索接口（拦截浏览器拿到的）

```
https://map.baidu.com/?newmap=1&reqflag=pcmap&biz=1&from=webmap&da_par=direct
  &pcevaname=pc4.1&qt=s&da_src=searchBox.button
  &wd=<关键词>&c=<百度城市码>&src=0&wd2=&pn=<页码从0开始>&sug=0&l=12
  &b=(<墨卡托x1>,<墨卡托y1>;<墨卡托x2>,<墨卡托y2>)
```

★ 关键参数：
- `c=` 是**百度城市码**（东莞 119、北京 131），**与高德 adcode 不是一回事**
- `pn=` 页码从 **0** 开始
- `b=` 视口（墨卡托）
- `wd=` 关键词

★ 返回：`content` 是**数组**，每个元素是**字符串化的 JSON**（要 `JSON.parse` 一次），
里面 `place_info` 才是 POI 主体。

★ **`qt=con`（坐标反查）返回结构化地址链** —— 对「按地址定邮编」很有用：
```json
"address_norm": "[广东省(440000)|PROV|0|][东莞市(441900)|CITY|0|][莞樟路()|ROAD|0|]大岭脚路126号168室",
"admin_info": { "area_id": 441900, "area_name": "东莞市", "city_name": "东莞市", "province_name": "广东省" }
```
★ 但它的 `wd` 要**经纬度**（传墨卡托会定位到别处）。

---

## 四、★坐标：百度的坑（重要）

百度 POI 的 `geo` 形如 `"1|12668272.46,2620558.27;..."`，是 **BD09MC（百度自定义墨卡托）**，
**不是标准 Web 墨卡托**。

**实测：同一个 POI（东莞市公安局东城派出所 / 振兴路233号）**

| 来源 | 坐标 |
| --- | --- |
| 高德（GCJ-02，直接可用） | `113.793202, 23.038786` |
| 百度 → **标准墨卡托公式**反算 | `113.7945, 22.8993` → **纬度差 0.14°（约 15 公里）** |
| 百度 → `BMap.Project.convertMC2LL` | 返回 `{lat:0, lng:0}`（**是空壳**） |
| 百度 → `BMap.Project.MCBAND/MC2LL` 常量 + 手搓分带算法 | 两次都算错 |

★ 结论：
1. **`BMap.Project.convertMC2LL` 不可用**（静态方法，返回 0,0）
2. 常量能取到（`MCBAND` 6 项、`MC2LL` 6 组），但**分带选取的算法不能手抄**
   —— 抄错了**不报错、只差 15 公里**，肉眼完全看不出来
3. → **坐标一律用高德**（GCJ-02 直接可用）。百度只用来补信息字段。
   确实需要 BD09 经纬度时，**必须用百度自己的算法实现**，不要套标准墨卡托公式。

★ 参考：官方常量已实测取到并留存（`BMap.Project.MCBAND` / `MC2LL` / `LLBAND` / `LL2MC`）。

---

## 五、百度独有的字段（`ext.detail_info`）

| 字段 | 路径 | 示例 | 高德有没有 |
| --- | --- | --- | --- |
| 完整地址 | `poi_address` | 广东省东莞市振兴路233号 | ★ **高德常缺省市**（只给"凤岗镇雁田祥新东路83号"） |
| 细分类标签 | `tag` | 派出所 / 交警大队 / 街道办事处 | ❌ 没有 |
| 分类全路径 | `std_tag` | 政府机构;公检法机构 | ≈ 有（但高德是 typecode 路径） |
| **分时段营业时间** | `vs_content.gray_line.realtime_computation.business_time.data[].text` | 周一至周五 户籍办理：08:30-12:00,14:30-17:30 | ❌ 只有 `open_time` 一句话 |
| **业务标签** | `poi_tags.content_tag[]` | 居住证办理 | ❌ 没有 |
| 行政区 id | `areaid` | 119（东莞） | ❌ 没有（高德是 adcode 6 位） |
| 电话 | `phone` | (0769)22267467 | ≈ 有 |
| 唯一 id | `place_info.uid` | a5b0d9e54592c0c50b69d9d0 | ≈ 有 poi_id |

★ **营业时间这一项对「24 小时营业」的判定很有用** ——
高德那条铁律（判 24 小时必须用 `biz_ext.open_time`，不能看名称）在百度这里有结构化版本。

---

## 六、脚本用法

```bash
cd ~/.workbuddy/skills/daniuzhuashunengshou/scripts

node baidu-poi-fetch.js --city 东莞 --keyword 派出所 --out var/baidu --limit 30
node baidu-poi-fetch.js --city 北京 --keyword 派出所 --citycode 131 --out var/baidu
```

- `--city` 城市名（**不带"市"也行**，脚本会归一）
- `--citycode` 直接给百度城市码（内置表里没有的城市用这个）
- `--keyword` 关键词
- `--limit` 条数上限
- `--out` 输出目录（生成 `poi.jsonl` + `poi.csv`，CSV 带 BOM，Excel 直接开）

★ 依赖 `puppeteer-core`。找不到时会提示，可设 `PUPPETEER_CORE_PATH` 指向它。

---

## 七、用法建议：百度当"高德的补全器"

典型场景 —— 高德 POI 缺完整地址：

```bash
# 1) 高德抓主体（GCJ-02 坐标 + 基础字段）
node amap-poi-fetch.js --counties my.csv --types 130501 --out var/gd

# 2) 百度补完整地址/标签/营业时间（按同名 + 同城匹配）
node baidu-poi-fetch.js --city 东莞 --keyword 派出所 --out var/bd

# 3) 按 名称 + 城市 关联两表
```

★ 关联键建议用 **`名称 + 城市`**（不要用坐标 —— 百度给的是墨卡托，跨源算距离没意义）。

---

## 八、与其他通道的取舍速查

| 需求 | 选谁 |
| --- | --- |
| 全国百万级 POI | **高德** |
| 完整省市区地址 | **百度** |
| 24 小时营业判定 | **高德**（`biz_ext.open_time`）或 **百度**（`business_time`，结构化更好） |
| 业务标签（居住证办理等） | **百度** |
| 经纬度（可直接用于计算） | **高德**（GCJ-02） |
| **邮编** | ❌ 都不行 → 走**公开区划邮编表**（adcode→zipcode） |
