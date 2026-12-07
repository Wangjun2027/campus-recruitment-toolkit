# 江西高校校招宣讲会 / 双选会聚合

采集江西省有推免资格高校的宣讲会与双选会，生成可筛选的 `index.html`，同时打包 `dist/` 供静态托管。
结构、字段、页面与 `<仓库根目录>\湖北\project`（湖北版）、`旧版湖南目录`（湖南版）一致；
区别是本版不用浏览器——10 所都能纯 HTTP 拿到结构化数据（三个引擎，见「配置」与「数据源约定」）。

## 运行

```bash
python crawler.py                  # 全量
python crawler.py --retry-failed   # 只重试上次真失败的学校
python crawler.py --only 南昌大学    # 只跑名称含关键词的学校
python crawler.py --export-csv     # 额外导出 校招场次汇总.csv
```

Windows 可双击 `一键刷新.bat`（只抓宣讲会 / 双选会时间、地点、场次，不抽取岗位；优先用 `<仓库根目录>\简历工作台\.venv` 的解释器，找不到就用 PATH 里的 python）。
不需要 `pip install`：`requirements.txt` 里只有注释，代码只用标准库。

## 配置

学校清单与全局参数都在 `config.py`。当前 10 个来源、三个引擎：

- 云就业（`bysjy`）：南昌大学、东华理工大学、江西农业大学、江西师范大学、江西财经大学、江西中医药大学
- 江西理工自建站（`jxust`）：`/api/portal/zp/lectureList`（宣讲会）、`/api/portal/zp/zpList`（双选会）
- 省平台子站（`cailifang`）：华东交通大学 `/ecjtu/`、南昌航空大学 `/nchu/`、景德镇陶瓷大学 `/jci/`

新增学校：

- 云就业：`{"name": ..., "base": "https://<host>", "list_path": "/module/careers", "engine": "bysjy"}`
- 省平台子站：`{"name": ..., "base": "https://jxdxsjy.jx.edu.cn/<子站前缀>", "list_path": "/teachin/index", "engine": "cailifang"}`

先跑 `python detector.py <就业网地址>` 确认接口有数，再改配置。
`PENDING_SCHOOLS` 目前为空（10 所全部接入），页面顶部仍会显示「已接入 10 所」。

`SITE_URL` 留空时只生成不带 sitemap 的 `dist/robots.txt`，不会写 `example.com` 占位；填写真实域名后才会生成 `dist/sitemap.xml`。

## 数据源约定

- **宣讲会** `GET /module/getcareers?type=inner&k=&day=&status=&order=&start_page=1&start=<页>&count=100`
  `type=inner` 是「校内宣讲会」，返回行 `school_name` 为空（服务端按站点所属学校过滤）；
  `type=outer` 外校、`type=mixed` 全省混合（带 `school_name`，用来交叉核对）。
  字段：`meet_name / company_name / meet_day / meet_time / address / career_talk_id / is_yun`。
- **双选会** `GET /module/getjobfairs?type=1&keyword=&status=&start_page=1&start=<页>&count=100`
  `type=1` 只返回本校场次（`school_name` 全是本校，可直接核对）。
  字段：`title / meet_day / meet_time / address / organisers / fair_id`。
- 两个接口都支持 `count=100` 与 `with_counts=1`（同时返回 `data.total`），翻页按 total 算，不硬编码页数；
  `k/day/status/order`（双选会为 `keyword/status`）必须存在，可为空串，缺了会 400。
- **江西理工（jxust）** `GET /api/portal/zp/lectureList?more=true&pageNum=<页>&pageSize=100`、
  `GET /api/portal/zp/zpList?more=true&pageNum=1&pageSize=100`，匿名 200，按日期倒序；
  详情是页内弹层，没有独立详情 URL，链接统一指向 `#/recruitment/xnxjh`（宣讲）/`#/recruitment/xnzph`（双选）。
- **省平台子站（cailifang）** `/teachin/index?page=N`、`/jobfair/index?page=N`，每页 20 条。
  页面里的行数据压在 `Base64.decode(unzip("…"))` 块里：zlib(wbits=15) → 剥掉 `viewNd` 前缀再 base64 一次
  → `<ul class="infoList teachinList">` 行块；行结构 `span8`（名称+详情链接）/ `span5`（地点）/ 日期行。
  详情链接形如 `/nchu/teachin/view/id/223707`，是普通 HTML，不含结构化岗位。
- `allow_empty: True`：站点已确认当前没有未来场次（东华理工、江西中医药、江西师范），
  抓取结果记为 `empty` 而不是 `suspect`，不输出 WARNING、不保留旧行。
- 页面顶部「已接入 N 所 / 待接入 N 所」由 `config.SCHOOLS` 与 `config.PENDING_SCHOOLS` 生成，
  所以 0 场次的学校也会列出来（只靠 `data.json` 画界面时，0 场的学校会整个消失）。
- 详情页 `/detail/career?id=`、`/detail/jobfair?id=` 是 Vue 渲染：场次信息在页面内嵌的
  `window.PAGE_DATA` 里（`career` / `jobfair` 对象）；本目录只取场次字段，不解析岗位数组。

## 文件

```text
project/
├── crawler.py            # 主程序（HTTP 调度、并发、CLI）
├── crawler_core/         # 纯逻辑核心（记录解析、原子存储、页面生成、合并）
├── crawler_engines/      # 按平台拆分的引擎（bysjy / jxust / cailifang）
├── engines.py            # 引擎兼容入口（from crawler_engines import ENGINES）
├── templates/index.html  # 页面模板（含 __DATA__ / __UPDATED_AT__ / __PER_PAGE__ 占位符）
├── config.py             # 学校清单与参数
├── detector.py           # 单站探测脚本（不启动浏览器，直接验接口）
├── tests/                # 不联网回归测试（34 项）
├── requirements.txt      # 空（纯标准库）
├── assets/               # 页面素材
├── dist/                 # 静态部署产物（自动生成）
├── index.html            # 本地页面（自动生成）
├── data.json             # 场次数据（自动生成）
├── failed.json           # 真失败学校（自动生成）
├── run.log / run.log.1   # 本次 / 上次日志（自动生成）
└── .crawler.lock         # 单实例锁（自动生成）
```

## 岗位数据边界

本目录只负责宣讲会 / 双选会的**时间、地点、场次**，不再生成岗位文件，也不包含岗位抽取脚本。原宣讲会岗位脚本和历史数据已迁到 `<仓库根目录>\宣讲会岗位归档\江西`，作为冻结快照供简历工作台只读，不参与本目录刷新。

## 稳定性约定

- 同一目录只允许一个实例：第二个实例退出码 `3`，不会清空 `run.log`
- `data.json` / `index.html` / `failed.json` 原子写入，进程被杀不会留下半截文件
- 全量运行会清理已经从 `SCHOOLS` 删除的来源；单校 / 重试模式保留其它来源
- `failed.json` 合并：本次跑过的学校以本次为准，未跑到的保留
- 退出码：`0` 正常 / `1` 全部目标无有效结果 / `2` 配置错误 / `3` 已有实例
- 日志轮转：启动时把上一轮 `run.log` 备份成 `run.log.1`

## 代码分层

- `crawler.py`：并发调度、CLI、配置装配、日志与锁。
- `crawler_core/`：不联网的逻辑，`records.py`（标题/日期/链接清洗）、`storage.py`（原子写）、
  `render.py`（页面注入与 `dist/`）、`merge.py`（历史数据合并）。
- `crawler_engines/`：一平台一模块，接口是 `fetch(school, max_pages) -> list[dict]`，
  返回 `name / ymd / tm / loc / host / box / href / kind` 八个键，交给 `parse_records` 标准化。

## 测试

```bash
python -m unittest discover -s tests -v
```

## 说明

`data.json` 同时内嵌到页面作为兜底；线上 http/https 会优先同源加载 `data.json`，本地 `file://` 双击时自动回退到内置快照。
