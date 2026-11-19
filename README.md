# 江西高校校内岗位

独立岗位池，和宣讲会/双选会爬虫完全分开。

## 边界

- 只读学校就业网的**岗位接口**：云就业 `module/getjobs`。
- 不读 `<仓库根目录>\江西\project` 下的 `data.json`、`jobs-platform.json`、`jobs_history.json`。
- 不抓活动时间、地点、场次；一条记录就是一个岗位。
- 独立刷新，宣讲会爬虫停跑或重跑都不影响这里。

## 文件

| 文件 | 用途 |
| --- | --- |
| `config.py` | 学校列表、翻页上限 |
| `crawler.py` | 独立爬虫，输出 `jobs.json`、`companies.json`、`index.html` |
| `jobs.json` | 原始岗位数据（一条投放一行），`schema_version=2`，`kind=校内岗位` |
| `companies.json` | **公司 → 岗位** 两级索引（已去重、已补公司字段），`schema_version=3` |
| `index.html` | 按公司浏览的页面，可直接打开 |
| `template.html` | 旧版平铺模板，仅在 jobkit 不可用时兜底 |
| `一键刷新.bat` | Windows 双击刷新入口 |

页面的去重、公司聚合、渲染都来自 `<仓库根目录>\jobkit`，三个省共用一份实现。

## 刷新

双击 `一键刷新.bat`，或：

```powershell
cd <仓库根目录>\江西\校内岗位
python crawler.py --pages 6 --days 365
```

新岗位覆盖同键旧记录，旧岗位保留；数据有变化先写 `jobs.备份-YYYYMMDD-HHMM.json`。

## 数据字段

与湖南、湖北同一套扁平结构：`school / company / title / salary / degree / majors / city / headcount / descript / require / publish_id / job_url / publish_date / end_date / source`。

## 覆盖

默认配置 6 所，均为云就业 `getjobs` 可匿名读取：

- 南昌大学 `ncdx.bysjy.com.cn`
- 江西农业大学 `jxau.bysjy.com.cn`
- 江西中医药大学 `zsjyc.jxutcm.edu.cn`（http）
- 江西师范大学 `jxsf.bysjy.com.cn`
- 江西财经大学 `career.jxufe.edu.cn`（http）
- 东华理工大学 `ecut.bysjy.com.cn`（接口可访问，但当前返回 0 条岗位；有数据后会自动进入）

未纳入：

- 江西理工大学 `jy.jxust.edu.cn` 自建站的岗位列表接口尚未定位（已知的 `lectureList` 是宣讲会、`zpList` 是双选会）。
- 华东交通、南昌航空、景德镇陶瓷走 `jxdxsjy.jx.edu.cn` 才立方子站，`/job/search` 现在要求统一身份认证，匿名抓取不可用。
