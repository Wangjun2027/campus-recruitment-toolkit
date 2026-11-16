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
| `config.py` | 学校列表、翻页上限、时间窗口 |
| `crawler.py` | 独立爬虫，输出 `jobs.json`、`companies.json`、`index.html` |
| `jobs.json` | 原始岗位数据（一条投放一行），`schema_version=2`，`kind=校内岗位` |
| `companies.json` | **公司 → 岗位** 两级索引（已去重、已补公司字段），`schema_version=3` |
| `index.html` | 按公司浏览的页面，可直接双击打开 |
| `template.html` | 旧版平铺模板，仅在 jobkit 不可用时兜底 |
| `一键刷新.bat` | Windows 双击刷新入口 |

页面的去重、公司聚合、渲染都来自 `<仓库根目录>\jobkit`，三个省共用一份实现，改规则只需改那一处。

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
每次数据有变化会先写一份 `jobs.备份-YYYYMMDD-HHMM.json`。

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

- 云就业岗位列表接口不返回职位描述 / 任职要求，详情页是 Vue SPA 且没有可用的 JSON 接口
  （`/module/getjobdetail`、`/module/getjob` 等实测 404），所以 `descript` 长期为空。
  补这块要每个岗位渲染一次详情页，6000+ 次请求对学校服务器压力过大，当前不做。
- 中南大学用独立站结构，没有 `company_id`，该公司按企业名归一后聚合。
