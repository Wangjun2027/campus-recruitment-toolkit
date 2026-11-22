# 湖北高校校招宣讲会 / 双选会聚合

采集湖北省有推免资格高校的宣讲会与双选会，生成可筛选的 `index.html`，同时打包 `dist/` 供静态托管。

## 运行

```bash
pip install -r requirements.txt
python -m playwright install chromium   # 或 playwright install chromium
python crawler.py
```

Windows 可双击 `一键刷新.bat`（只抓宣讲会 / 双选会时间、地点、场次，不抽取岗位）。

- 全量抓取：`python crawler.py`
- 只重试上次真失败的学校：`python crawler.py --retry-failed`
- 只跑名称含关键词的学校：`python crawler.py --only 武汉大学`
- 导出 CSV：`python crawler.py --export-csv`

## 配置

学校清单与全局参数都在 `config.py`。当前 15 个来源，覆盖：

- 才立方平台（`cailifang`）：华中农业大学、华中师范大学、湖北大学、武汉科技大学、中南民族大学、长江大学、三峡大学
- 武汉大学（`whu` / `whu_jobfair`）
- 华中科技大学 4 个列表（`hust`）
- 武汉理工大学（`whut`）
- 中南财经政法大学（`zuel`）
- 中国地质大学(武汉)（`bysjy` / `bysjy_jobfair`）

新增平台时在 `crawler_engines/` 下按平台新建模块，实现 `extract(page)` / `next(page)`，再在 `crawler_engines/__init__.py` 的 `ENGINES` 注册；`engines.py` 只保留兼容入口。

`SITE_URL` 留空时只生成不带 sitemap 的 `dist/robots.txt`，不会写 `example.com` 占位；填写真实域名后才会生成 `dist/sitemap.xml`。

## 岗位数据边界

本目录只负责宣讲会 / 双选会的**时间、地点、场次**，不再生成岗位文件，也不包含岗位抽取脚本。原宣讲会岗位脚本和历史数据已迁到 `<仓库根目录>\宣讲会岗位归档\湖北`，作为冻结快照供简历工作台只读，不参与本目录刷新。

## 数据源约定

- `allow_empty: True`：站点已确认当前没有记录，抓取结果记为 `empty` 而不是 `suspect`，不输出 WARNING、不保留旧行。目前用于 `华中科技大学(基层)`（`type=7` 页面正文为“共0条记录”）。
- `zuel`：详情链接按接口 `type` 拼接，`1` 为 `/home/career/preachmore?id=<id>`，`2` 为 `/home/career/cloudmore?id=<id>`。
- `whut`：宣讲会详情为 `/#/preachMeeting/<id>/1`，双选会为 `/#/doubleElection/<id>`，`id` 取自移动端接口，不自行拼接其它路径。
- `中国地质大学(武汉)` 两个来源当前没有未来场次属于站点现状：`careers` 的 500 条均已结束，`jobfairs` 的未开始场次都在外校并被校名过滤；日志按“无未来场次”记录，不是选择器失效。

## 文件

```text
project/
├── crawler.py          # 主程序（浏览器调度、并发、CLI）
├── crawler_core/       # 纯逻辑核心（记录解析、原子存储、页面生成、合并）
├── crawler_engines/    # 按平台拆分的引擎（bysjy / cailifang / whu / hust / zuel / whut）
├── templates/
│   └── index.html      # 页面模板（含 __DATA__ / __UPDATED_AT__ / __PER_PAGE__ 占位符）
├── config.py           # 学校清单与参数
├── engines.py          # 引擎兼容入口（from crawler_engines import ENGINES）
├── detector.py         # 单站探测脚本
├── tests/              # 不联网回归测试
├── requirements.txt
├── assets/             # 页面素材
├── dist/               # 静态部署产物（自动生成）
├── index.html          # 本地页面（自动生成）
├── data.json           # 数据（自动生成）
├── failed.json         # 真失败学校（自动生成）
├── run.log             # 本次日志（自动生成）
├── run.log.1           # 上次日志（自动生成）
└── .crawler.lock       # 单实例锁（自动生成）
```

## 稳定性约定

- 同一目录只允许一个实例：第二个实例退出码 `3`，不会清空 `run.log`
- `data.json` / `index.html` / `failed.json` 原子写入，进程被杀不会留下半截文件
- 全量运行会清理已经从 `SCHOOLS` 删除的来源；单校 / 重试模式保留其它来源
- `failed.json` 合并：本次跑过的学校以本次为准，未跑到的保留
- 退出码：`0` 正常 / `1` 全部目标无有效结果 / `2` 配置错误 / `3` 已有实例
- 日志轮转：启动时把上一轮 `run.log` 备份成 `run.log.1`

## 代码分层

- `crawler.py`：只负责浏览器生命周期、并发调度、CLI 和配置装配。
- `crawler_core/`：不启动浏览器的逻辑，包括 `records.py`（标题/日期/链接清洗）、`storage.py`（原子写）、`render.py`（页面注入与 `dist/`）、`merge.py`（历史数据合并）。
- `crawler_engines/`：一平台一模块，只依赖 Playwright `Page`；新增学校优先复用已有平台，确实不适配再新增引擎。

## 测试

```bash
python -m unittest discover -s tests -v
```

开发依赖（ruff）：

```bash
pip install -r requirements-dev.txt
python -m ruff check .
```

## 说明

`data.json` 同时内嵌到页面作为兜底；线上 http/https 会优先同源加载 `data.json`，本地 `file://` 双击时自动回退到内置快照。
