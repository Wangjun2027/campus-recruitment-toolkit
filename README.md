# 湖北高校校内岗位

独立岗位池，和宣讲会/双选会爬虫完全分开。

## 边界

- 只读学校就业网的**岗位接口**；不读 `<仓库根目录>\湖北\project` 下的宣讲会/双选会 `data.json`。
- 不抓活动时间、地点、场次；一条记录就是一个岗位。
- 独立刷新，宣讲会爬虫停跑或重跑都不影响这里。

## 文件

| 文件 | 用途 |
| --- | --- |
| `config.py` | 省份参数（翻页上限、详情并发、TLS 白名单）；学校清单在 `<仓库根目录>\jobkit\schools.py` |
| `crawler.py` | 入口，只把省份配置传给 `jobkit/campus.py` |
| `jobs.json` | 原始岗位数据（一条投放一行），`schema_version=2`，`kind=校内岗位` |
| `companies.json` | **公司 → 岗位** 两级索引（已去重、已补公司字段），`schema_version=3` |
| `index.html` | 按公司浏览的页面，可直接打开 |
| `template.html` | 旧版平铺模板，仅在 jobkit 不可用时兜底 |
| `一键刷新.bat` | Windows 双击刷新入口 |

抓取、合并、原子写、单实例锁、备份判断、渲染都在 `<仓库根目录>\jobkit\campus.py`；
三省共用一份。学校清单在 `jobkit/schools.py`，新增学校只改一处。

## 刷新

双击 `一键刷新.bat`，或：

```powershell
cd <仓库根目录>\湖北\校内岗位
python crawler.py --whu-pages 4 --days 365
```

武汉大学接口的翻页用 `--whu-pages`；每页 30 条招聘信息，详情里的职位会展开成多条岗位。
新岗位覆盖同键旧记录，旧岗位保留；数据有变化才备份，
备份名为 `jobs.备份-YYYYMMDD-HHMMSS.json`，只保留最近 3 份 + 最近 3 个日期各 1 份。
`updated_at` 每次都变，但备份判断只比较 `data`，“没新增”的第二次运行不会多出备份。

其它参数：

```powershell
python crawler.py --school 武汉大学 --whu-pages 1   # 只跑武大，快速验证
python crawler.py --detail-workers 1                 # 详情改为串行（默认 2/域名）
```

退出码：0 全部成功；2 有学校失败但数据已写入；3 已有实例在跑、未写文件；
4 旧 `jobs.json` 损坏、拒绝覆盖。详情抓取只重试超时/连接错误/5xx，
404 等 4xx 直接失败；TLS 默认验证证书，只有 `config.py` 的 `TLS_INSECURE_HOSTS`
列出的域名才降级。

## 数据字段

与湖南同一套扁平结构：`school / company / title / salary / degree / majors / city / headcount / descript / require / publish_id / job_url / publish_date / end_date / source`，
另有公司维度字段：`company_id / company_property / company_industry / company_scale / company_logo / salary_min / salary_max`。

武汉大学的企业字段来自招聘信息里的 `corporationinfo`：企业 id 取自
`corporationinfo.url` 的 `corporationinfoId` 参数（形如 `JG0023178`），性质取
`corporationNatureValue`，规模取 `corporationScaleValue`；默认占位 logo 会被清空，不写进数据。
该平台不提供行业字段，`company_industry` 留空而不做推断。

## 覆盖

- **武汉大学** `xsjy.whu.edu.cn`：招聘信息列表接口匿名可读（固定 token `111`），详情接口返回
  `recruitmentPositionList`，可展开到职位名称、学历、专业、招聘人数、薪资、城市、职责原文。
  这是当前湖北唯一能稳定拿到**结构化职位**的匿名来源。
- **中国地质大学（武汉）** `cug.bysjy.com.cn`：已接入云就业 `module/getjobs`，但该接口当前返回空数组；
  岗位模块有数据后会自动出现，不需要改代码。

未纳入：

- 华中科技大学 `job.hust.edu.cn` 的 `zpxx` 是招聘公告正文，没有结构化职位表；强行把公告当岗位会重演“岗位粒度错误”，默认不接。
- 湖北多数 `*.91wllm.cn` 子站的 `/job/search` 现在跳转学生登录页，匿名 HTTP 取不到岗位列表。
- 武汉理工、中南财经政法等需要登录或私有接口的来源未接入。

需要扩校时，在 `config.py` 增加 `whu` / `bysjy` 项；`hust` 仅适合公告型来源，不建议混进岗位池。
