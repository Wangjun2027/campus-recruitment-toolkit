# 湖南高校校内岗位

独立岗位池，和宣讲会/双选会爬虫完全分开。页面按**公司 → 岗位**两级展示。

## 边界

- 只读学校就业网的**岗位接口**：云就业 `module/getjobs`、中南大学 `job/search`。
- 不读 `<仓库根目录>\湖南\jobs.json`、`jobs_history.json`，也不读任何宣讲会/双选会 `data.json`。
- 不抓宣讲会、双选会的时间、地点、场次；这里一条记录就是一个岗位。
- 独立刷新，不影响宣讲会数据；宣讲会爬虫重跑也不会覆盖这里。
- 宣讲会/双选会的**时间地点**仍由 `<仓库根目录>\湖南\crawler.py` 负责，两条链路互不依赖。

## 文件

| 文件 | 用途 |
| --- | --- |
| `config.py` | 省份参数（翻页上限、窗口天数、详情并发、校际并发、超时、详情缓存、TLS 白名单）；学校清单在 `<仓库根目录>\jobkit\schools.py` |
| `crawler.py` | 入口，只把省份配置传给 `jobkit/campus.py` |
| `jobs.json` | 原始岗位数据（一条投放一行），`schema_version=2`，`kind=校内岗位` |
| `companies.json` | **公司 → 岗位** 两级索引（已去重、已补公司字段），`schema_version=3` |
| `index.html` | 按公司浏览的页面，可直接双击打开 |
| `detail_cache.json` | 中南详情缓存（运行产物，不入库）；1 天内列表字段未变时复用 |
| `template.html` | 旧版平铺模板，当前共享实现不再调用（保留备查） |
| `一键刷新.bat` | Windows 双击刷新入口 |

抓取、合并、原子写、单实例锁、备份判断、渲染都在 `<仓库根目录>\jobkit\campus.py`；
三省共用一份，改规则只需改那一处。学校清单在 `jobkit/schools.py`，新增学校只改一处。

## 刷新

双击 `一键刷新.bat`，或：

```powershell
cd <仓库根目录>\湖南\校内岗位
python crawler.py --pages 8 --csu-pages 5 --days 365
```

常用参数：

```powershell
python crawler.py --school 长沙理工 --pages 2     # 只跑一所，快速验证
python crawler.py --days 30                        # 只收最近 30 天发布的岗位
```

只重建页面和索引、不重新抓取：

```powershell
cd <仓库根目录>
python -m jobkit.build --province 湖南
```

刷新口径：本次抓到的新岗位覆盖同键旧记录；旧岗位保留，不因为翻页窗口缩小而删除。
数据有变化才备份，备份名为 `jobs.备份-YYYYMMDD-HHMMSS.json`；只保留最近 3 份，
另外最近 3 个日期各留 1 份，超出的自动清理（手工命名的备份不动）。
`updated_at` 每次都变，但备份判断只比较 `data`，所以“没新增”的第二次运行不会多出备份。

其它参数：

```powershell
python crawler.py --school 长沙理工 --pages 2      # 只跑一所，快速验证
python crawler.py --days 30                        # 只收最近 30 天发布的岗位
python crawler.py --detail-workers 1               # 详情改为串行（默认 2/域名）
python crawler.py --school-workers 1               # 校际改为串行（默认 5 所并行）
python crawler.py --timeout 30                     # 单请求超时（默认 15s）
python crawler.py --detail-ttl-days 0              # 不使用详情缓存，全量重抓
```

退出码（`一键刷新.bat` 不判断，调度/定时任务可用）：

| 退出码 | 含义 |
| --- | --- |
| 0 | 全部学校成功 |
| 2 | 有学校失败，已抓到的学校和旧数据已完整写入 |
| 3 | 已有实例在跑（`.crawler.lock`），本次未写任何文件 |
| 4 | 旧 `jobs.json` 损坏，拒绝覆盖写入；先从 `jobs.备份-*.json` 恢复 |

进程锁：同一目录同时只允许一个实例；写文件走 `.tmp + os.replace`，
中途被杀/断电不会留下半截 JSON。
重试：只对超时、连接错误、5xx 重试 1 次，退避 1~1.5s 带抖动；
404 等 4xx 和 JSON 解析错误直接失败，日志会写“不可重试”。
TLS 默认验证证书；只有确认证书异常且必须抓取的域名才写进
`config.py` 的 `TLS_INSECURE_HOSTS`，降级时日志会留一行。

校际并发：湖南默认 2 所学校同时抓（10 所云就业各是独立域名，中南单独一个域名且优先启动），
单校内部翻页仍串行并保留 `REQUEST_DELAY`；`--school-workers 1` 可回逐校串行。
详情缓存：`detail_cache.json` 只存中南详情；1 天内且标题/公司/城市/发布日期未变才复用，
新岗位或列表字段变化会重抓；`--detail-ttl-days 0` 强制全量。
被限流返回的“访问过于频繁”不会写入缓存，也不会覆盖旧的有效详情；
中南详情解析会去掉导航和页脚，只保留“职位说明”之后的内容。

## 数据字段

`jobs.json`（原始层）顶层：

```json
{
  "schema_version": 2,
  "kind": "校内岗位",
  "province": "湖南",
  "updated_at": "2026-11-16 18:00:00",
  "count": 1234,
  "data": [ ... ]
}
```

`data[]` 每条岗位：

| 字段 | 含义 |
| --- | --- |
| `school` | 学校 |
| `company` | 企业 |
| `title` | 岗位名称 |
| `salary` / `degree` / `majors` / `city` / `headcount` | 薪资、学历、专业、城市、招聘人数 |
| `descript` / `require` | 职责/要求原文（接口给就抓） |
| `publish_id` / `job_url` | 岗位唯一 ID / 原页 |
| `publish_date` / `end_date` | 发布日期 / 截止日期 |
| `source` / `source_host` | 来源接口说明 / 站点 |
| `company_id` | 平台企业 ID（云就业全局唯一，是公司这一级的身份） |
| `company_property` / `company_industry` / `company_scale` | 企业性质 / 行业 / 规模 |
| `company_logo` | 企业 logo（接口返回带尺寸参数的外链） |
| `salary_min` / `salary_max` | 结构化月薪（千元），比从 `salary` 字符串反解可靠 |

`companies.json`（聚合层）：

```json
{
  "schema_version": 3,
  "generated_at": "2026-11-16 23:00:00",
  "stats": { "raw_records": 6083, "unique_jobs": 4786, "companies": 1650, "...": "..." },
  "companies": [
    {
      "id": "c476875", "company_id": "476875",
      "name": "崇左中电环保有限公司", "short": "崇左中电环保",
      "property": "国有企业", "industry": "电力、热力、燃气及水生产和供应业",
      "scale": "50-150人", "logo": "https://...",
      "cities": ["崇左市"], "schools": ["长沙理工大学"],
      "job_count": 3, "first_publish": "...", "last_publish": "...",
      "jobs": [ { "title": "...", "salary": "...", "schools": ["...", "..."], "...": "..." } ]
    }
  ]
}
```

公司键：有平台 `company_id` 用 `c<id>`，否则用企业名归一后的稳定哈希 `n<hash>`。
去重键：优先 `publish_id`，没有才用「公司 + 岗位名 + 城市 + 薪资」。
详细口径见 `<仓库根目录>\jobkit\README.md`。

## 覆盖

默认配置 11 所：

- 云就业 `getjobs`：长沙理工大学、湘潭大学、湖南农业大学、中南林业科技大学、湖南大学、湖南科技大学、湖南师范大学、湖南工业大学、湖南第一师范学院、湖南中医药大学。
- 中南大学独立站：`career.csu.edu.cn/job/search`，逐条抓详情里的学历、人数、薪资、职责。

南华大学 `jiuye.usc.edu.cn/job/search` 的岗位列表是动态结构，暂未找到稳定详情链接，未纳入默认配置。需要扩校时，在 `config.py` 增加 `bysjy` 或 `csu` 项即可。

## 已知限制

- 云就业列表接口不返回职位描述 / 任职要求；新版详情 HTML 的 `window.PAGE_DATA.job` 已包含
  `job_descript / job_require / intro_apply` 等公开字段，共用解析器 `jobkit/bysjy_detail.py`
  直接解析，无需浏览器渲染。湖南师范大学等旧版 SeaJS 模板没有内联数据，按页面实际脚本改走
  `/detail/getjobdetail?publish_id=...`；确认旧站后同站后续请求直接走 JSON。源页面本身未填写的字段
  仍留空，单条详情失败不丢列表记录。
- 云就业匿名列表存在深分页限制：实测绝对偏移 500 可返回，501 起为空，不能据此认定历史末页。
  日常增量合并会保留已抓历史；首次从零重建长窗口时，平台上限之外的记录可能无法补齐。
- 中南大学用独立站结构，没有 `company_id`，该公司按企业名归一后聚合。
