# 江西省高校就业信息（宣讲会 / 双选会 + 招聘公告）

和 `<仓库根目录>\湖北`、`旧版湖南目录` 是同一套东西的江西版，两个库分开管：

```
江西/
├─ project/              宣讲会 + 双选会（对应 湖北/project、wang_jiuye）
│   ├─ crawler.py        主程序（纯标准库，不用浏览器）
│   ├─ config.py         学校清单（10 所推免高校）
│   ├─ crawler_engines/  三个引擎：bysjy（云就业）、jxust（江西理工自建站）、cailifang（省平台子站）
│   ├─ crawler_core/     记录清洗、原子写、页面生成、历史合并
│   ├─ templates/        页面模板
│   ├─ data.json         场次数据（自动生成）
│   ├─ index.html        本地页面（自动生成，双击即开）
│   ├─ jobs.json         宣讲会岗位库（自动生成，简历工作台导入用）
│   └─ dist/             静态托管产物
├─ 待爬高校清单.md        10 所推免高校名单 + 每所实测状态 + 接口证据链
└─ README.md
```

招聘公告/岗位不在这里，在 `<仓库根目录>\非校内招聘信息\江西\jobs.json`
（同一个云就业平台，取 `/module/getjobs`），两边的学校清单与状态见 `待爬高校清单.md`。

## 怎么跑

```
双击 project\一键刷新.bat        # 抓全部 10 所，约 45 秒
python crawler.py --only 南昌大学
python crawler.py --retry-failed
python crawler.py --export-csv
python extract_jobs_xuanjiang.py   # 再抽一遍宣讲会岗位（约 20 秒，只覆盖云就业站点）
python extract_jobs_platform.py    # 补抽岗位：江西理工 lectureDetail + 省平台双选会单位表
```

跑完双击 `project\index.html`：按类型（宣讲会/双选会）、学校、日期、关键词筛选，有日历视图。

## 现状（2026-11-15 19:06）

- 10 所推免高校**全部接入**，共 75 条未来场次：
  南昌大学 28、景德镇陶瓷 13、江西理工 11、华东交通 8、江西财经 7、南昌航空 6、江西农业 2；
  东华理工、江西中医药、江西师范接口有历史数据但都在过去，当前 0 条，属站点现状。
- 岗位库 `jobs.json`：32 场宣讲会共 132 条岗位（只覆盖云就业 4 所的详情页 `window.PAGE_DATA`）；
  补充库 `jobs-platform.json`：16 条（江西理工 6 场宣讲会，走 `lectureDetail.positionList` 接口）。
  这两份 + `<仓库根目录>\非校内招聘信息\江西\jobs.json`（1212 条公告岗位）+ `<仓库根目录>\非校内招聘信息\江西\jobs-online.json`
  （3075 条省平台 10 所在线职位，岗位级去重后 1880 条）都已加进简历工作台的 `DEFAULT_SOURCES`
  （2026-11-15 去重后同步池子 10652 条，江西 10 所合计 3240 条）。
- 三个新引擎：`jxust`（江西理工 `/api/portal/zp/*`）、`cailifang`（省平台子站 `unzip` 压缩块还原）、
  细节见 `待爬高校清单.md` 第四节。

## 和湖北版 / 湖南版的差别

湖北、湖南两版用 Playwright 渲染页面再抓 DOM；江西这 10 所都能纯 HTTP 拿到结构化数据：
6 所云就业站点走 `/module/getcareers`（宣讲会）与 `/module/getjobfairs`（双选会）的 JSON 接口，
江西理工走自建 `/api/portal/zp/*`，省平台三校走子站列表页里 `unzip(Base64.decode(...))` 的压缩块。
所以这一版**没有 playwright 依赖**，`requirements.txt` 是空的，`pip install` 不用装任何东西。

云就业详情页（`/detail/career?id=`、`/detail/jobfair?id=`）是 Vue 渲染，但场次与岗位数据都内嵌在
`window.PAGE_DATA` 里（`career.jobs[]`），所以岗位库也能纯 HTTP 抽出来，不用浏览器。
招聘公告/岗位另存 `<仓库根目录>\非校内招聘信息\江西\jobs.json`（`/module/getjobs` 按校隔离口径）。
