# 就业工具链

[![License: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/License-PolyForm%20Noncommercial%201.0.0-blue.svg)](LICENSE)

校招岗位采集与简历投递的一套本地工具：三省（湖南 / 湖北 / 江西）高校就业网的宣讲会、双选会、校内岗位、非校内招聘公告爬虫，加上一个跑在本机的简历工作台。

**授权：PolyForm Noncommercial License 1.0.0（SPDX：`PolyForm-Noncommercial-1.0.0`），仅限非商业用途。** 完整条款见 [LICENSE](LICENSE)。白话版：个人学习、研究、自用求职，以及慈善、教育、公立科研、公共卫生、环保、政府机构使用都可以；企业内部生产经营、付费服务与 SaaS、倒卖抓取数据不行，商业授权需另行联系作者。

仓库只放代码与文档。抓取产物（`jobs.json`、`companies.json`、`index.html`、日志、备份）体积大且可由爬虫重建，一律不入库；所以克隆下来是「没有数据」的干净代码，需要先跑一次爬虫才有页面。

> 文中 `<仓库根目录>` 指你克隆下来的仓库所在目录；命令默认在仓库根目录执行。

## 目录

| 目录 | 作用 | 入口 |
| --- | --- | --- |
| `简历工作台/` | 本机简历编辑器：上传 Word/PDF 解析成结构化条目，按目标 JD 找缺口并给改写建议，导出网申版 PDF / ATS 单列 DOCX，可同步塔塔网申 | `run.bat` |
| `jobkit/` | 岗位库共享库：把各省 `jobs.json` 归一成「公司 → 岗位」索引，生成按公司浏览的页面；三省校内岗位爬虫共用同一份实现 | `python -m jobkit.build` |
| `非校内招聘信息/` | 企业直接发在高校就业网上的招聘公告（不开宣讲会那类）爬虫与汇总页，按省存放 | `crawler/crawl.py` |
| `湖南/` | 湖南省高校宣讲会 / 双选会场次聚合爬虫与页面 | `crawler.py` |
| `湖北/project/` | 湖北省宣讲会 / 双选会爬虫 | `crawler.py` |
| `江西/project/` | 江西省宣讲会 / 双选会爬虫 | `crawler.py` |
| `湖南/校内岗位/`、`湖北/校内岗位/`、`江西/校内岗位/` | 各省高校就业网校内岗位爬虫，产物是省内岗位页与公司索引 | `crawler.py` |
| `岗位库/` | 三省四类来源合并后的公司 → 岗位索引存放处 | `重建岗位库.bat` |
| `宣讲会岗位归档/` | 旧宣讲会项目的岗位数据冻结快照，不再随事件刷新 | 只读 |

## 环境要求

- Windows（所有 `.bat` 按 Windows 写的；Python 代码本身跨平台，Linux/macOS 用命令行等价执行）
- Python 3.8 以上跑爬虫；简历工作台建议 3.10 以上（FastAPI + uvicorn + 图像/OCR 依赖）
- 宣讲会爬虫（湖南 / 湖北 / 江西 `project`）需要 Playwright 无头浏览器
- 能正常访问各高校就业网的网络；抓取频率已内置延迟，不要调成 0

## 操作说明

### 1. 简历工作台

首次启动：双击 `简历工作台\run.bat`，脚本会自动建 `.venv` 并装依赖（需联网，耗时几分钟），装完直接起服务并打开浏览器。

手动启动：

```bat
cd /d <仓库根目录>\简历工作台
.venv\Scripts\python.exe scripts\run_server.pyw
```

- 端口不写死：优先复用已在跑的实例（`/api/health` 返回 `resume-workbench` 才算），8765 被别的程序占用时自动顺延，实际端口写进 `data\port.txt`，`run.bat` 按这个文件开浏览器
- 数据全在本机 `data\`：SQLite 库、上传的简历、证件照，不入库也不上传；只有点「同步塔塔」才会写进你自己的塔塔账号
- 依赖清单：`requirements.txt`（锁定版本见 `requirements.lock.txt`）
- 回归脚本：`scripts\test_parsing.py`、`test_matching.py`、`test_reparse.py`、`test_analysis.py`、`test_cache.py`、`test_portals.py`、`test_expert.py`，用工作台 venv 的解释器跑

### 2. 宣讲会 / 双选会爬虫（湖南、湖北、江西）

三个省各一份独立项目，逻辑一致，按省 `config.py` 里的学校清单抓场次。第一次先把浏览器装上：

```bat
python -m playwright install chromium
```

日常刷新：

```bat
cd /d <仓库根目录>\湖南
一键刷新.bat
```

等价命令行与常用参数：

```bat
:: 全量刷新并重建 index.html
python crawler.py

:: 只重试上次真失败的学校
python crawler.py --retry-failed

:: 只爬名称含该关键词的学校（调试用）
python crawler.py --only 湖南大学

:: 额外导出 CSV
python crawler.py --export-csv
```

- 产物：`index.html`（双击可看）、`data.json`、`dist\`（静态托管用）、`failed.json`（真失败才写）、`run.log`
- 同一目录只允许一个实例：`.crawler.lock` 文件锁；`data.json` / `index.html` 原子写入，中途被杀不会留半截文件
- 不联网的核心逻辑回归：`python -m unittest discover -s tests -v`

### 3. 校内岗位爬虫（湖南 / 湖北 / 江西 `校内岗位/`）

三个目录里的 `crawler.py` 只是薄入口，抓取、去重、原子写、备份、页面渲染都在 `jobkit/campus.py`，改一处三省同时生效。命令在各自目录下执行：

```bat
cd /d <仓库根目录>\湖南\校内岗位
python crawler.py --pages 8 --csu-pages 5 --days 365
```

可用参数（共用实现提供）：

| 参数 | 作用 |
| --- | --- |
| `--pages N` | 每校列表最多翻几页 |
| `--csu-pages N` | 中南大学单独翻页数 |
| `--whu-pages N` | 武汉大学招聘信息翻页数（湖北用） |
| `--days N` | 发布时间窗口（天） |
| `--school 关键词` | 只跑名称含该词的学校 |
| `--detail-workers N` | 每个域名的详情并发，1 为串行 |
| `--school-workers N` | 校际并发，1 为逐校串行 |
| `--timeout N` | 单请求超时秒数 |
| `--detail-ttl-days N` | 详情缓存有效期，0 为不复用 |
| `--detail-fresh-days N` | 发布时间在 N 天内的岗位强制刷新详情 |

- 产物：`jobs.json`、`companies.json`、`index.html`，每次刷新前自动留 `jobs.备份-时间.json`
- 详情解析在 `jobkit/bysjy_detail.py`：新版云就业详情页从 `window.PAGE_DATA.job` 直接取 `job_descript / job_require / intro_apply`，旧版 SeaJS 模板改走 `/detail/getjobdetail` JSON；单条详情失败不丢列表记录

### 4. 非校内招聘信息

纯标准库实现，不装第三方依赖也能抓列表；PDF / OCR 附件要靠简历工作台的 venv（`pypdf`、`pymupdf`、`rapidocr_onnxruntime`、`numpy`）。

```bat
cd /d <仓库根目录>\非校内招聘信息
一键刷新.bat
```

它依次做三件事：抓三省公告 → 抓江西 10 校在线职位 → 岗位级去重并重建 `index.html`。也可以单跑：

```bat
:: 只刷一个省（湖南 / 湖北 / 江西）
python crawler\crawl.py --province 湖南

:: 只刷名称含该词的学校，不重建索引
python crawler\crawl.py --only 长沙理工大学

:: 抓最近 30 天，每校列表最多翻 5 页
python crawler\crawl.py --days 30 --max-pages 5

:: 不重建 index.html 与岗位库索引
python crawler\crawl.py --no-index

:: 江西 10 校在线职位（默认最近 90 天，可限定单校）
python crawler\crawl_online_jx.py --days 30
python crawler\crawl_online_jx.py --school ecut

:: 已入库数据岗位级去重（不联网）
python crawler\dedupe_files.py
```

- 产物：各省 `jobs.json`、`index.html`（四份数据内联，双击即开，可切省份）
- `--only` 只写数据不重建索引，调试时不会动到全量页面

### 5. 重建岗位库索引

在仓库根目录执行（`jobkit` 按包导入，必须在根目录跑）：

```bat
python -m jobkit.build --report
```

或双击根目录 `重建岗位库.bat`。常用参数：

| 参数 | 作用 |
| --- | --- |
| `--province 湖南` | 只重建某个省 |
| `--report` | 打印字段完整度报告 |
| `--no-page` | 只写 JSON，不生成 HTML |
| `--max-jobs N` | 页面里每家公司最多内联多少岗位，0 为全部 |
| `--merged-page` | 额外生成合并库 HTML（数据量大，默认只出 JSON） |

产物：`岗位库\companies.json`（`schema_version=3`，简历工作台读这份）与各省 `校内岗位\index.html`。

### 6. 数据流

```
各省爬虫（宣讲会 / 校内岗位 / 非校内公告）→ jobs.json（原始，一条投放一行）
        ↓ jobkit.build
companies.json（公司 → 岗位，已去重、已补公司字段）
        ↓ jobkit.render
index.html（公司一级入口，点开展开岗位）
        ↓
简历工作台「找岗位」按学校 / 公司 / 国企视图筛选，匹配后进投递库
```

## 常见问题

- **克隆后没有 `index.html` / 页面是空的**：产物不入库，先跑对应目录的爬虫
- **换了机器 PDF / 图片识别失效**：非校内爬虫要用工作台 venv 的解释器，否则 PDF/OCR 会被跳过（HTML 解析不受影响）
- **Playwright 报缺浏览器**：补 `python -m playwright install chromium`
- **证书报错**：默认校验证书；只有确认目标站证书异常且必须抓时，才把域名写进对应 `config.py` 的 `TLS_INSECURE_HOSTS`
- **端口冲突 / 打开的是旧页面**：删掉 `简历工作台\data\port.txt` 再启动，`run.bat` 会重写

## 合规与免责

- 只抓取无需登录的公开页面，不绕过登录、验证码或访问控制
- 请遵守各高校就业网的 robots 协议、用户协议与相关法律法规，控制抓取频率；默认延迟不要改小
- 抓取内容与页面数据的权利归原网站及发布单位，本仓库不主张任何权利，也不对数据准确性、时效性作担保
- 因使用本项目产生的任何后果由使用者自行承担；本项目采用 **PolyForm Noncommercial License 1.0.0**（SPDX：`PolyForm-Noncommercial-1.0.0`）授权，仅限非商业用途，完整条款见 [LICENSE](LICENSE)
