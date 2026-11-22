# 高校校招宣讲会 / 双选会聚合爬虫

把多所高校就业网的宣讲会 / 双选会信息聚合成一个可筛选、可搜索的网页。本地跑完爬虫双击 `index.html` 即可查看；同一份产物也会打包到 `dist/` 目录，上传到国内静态托管即可公开访问。

![页面预览](docs/screenshot.png)

## 功能

### 数据采集

- 一键爬取多所高校就业网的校招宣讲会和双选会，多进程并发
- 采集时即过滤已结束场次；历史数据合并后再次全局剔除过期与超期场次，不会残留旧场次
- 自动按 `(学校, 标题, 日期, 时间)` 去重；单校异常自动重试 1 次（共 2 次尝试）
- 双选会归属校验：有主办方时按本校名匹配；无主办方时标题或地点必须含本校名，外校场次自动剔除
- 企业名自动清洗：只剥离「宣讲会 / 双选会 / 招聘会 / 空中 / 线上 / 秋招 / 春招」等事件类型尾词，保留「校园招聘」这类内容词；两字企业名（华为、京东等）不会被误删
- 线上、专场标签自动识别并展示
- 只有真异常（网络、浏览器、未知引擎）才写入 `failed.json`；抽取 0 条时单独告警，区分「页面是空列表」和「选择器失效/需要登录」
- 可选导出 CSV（含标签列）
- 稳定性：同一目录只允许一个实例运行（`.crawler.lock` 文件锁）；`data.json` / `index.html` / `failed.json` 原子写入，进程中途被杀不会留下半截文件；`dist/` 按文件覆盖，不再整目录删除

### 岗位数据边界

本目录只负责宣讲会 / 双选会的**时间、地点、场次**，不再生成岗位文件，也不包含岗位抽取脚本。原宣讲会岗位脚本和历史数据已迁到 `<仓库根目录>\宣讲会岗位归档\湖南`，作为冻结快照供简历工作台只读，不参与本目录刷新。

### 页面展示与筛选

- 顶部统计：覆盖高校数、未来场次总数、近 7 天场次；统计口径只算未来场次
- 类型切换：全部 / 宣讲会 / 双选会，日历角标与学校下拉跟随当前类型
- 学校下拉按本校名合并（同一所学校的宣讲会与双选会是同一个选项）
- 快捷时间筛选：今天 / 明天 / 本周（自然周一到周日）/ 近 7 天；再次点击同一项取消，状态写进地址栏 hash
- 日历视图：只有「未来且当天有场次」的日期可点，显示场次数量；过去和 0 场日期置灰不可点；再次点击同一天取消
- 关键词搜索：支持空格分隔多词，按「企业名 + 地点 + 学校」同时匹配，大小写不敏感；Esc 清空
- 清除筛选：有任一筛选条件时结果显示「清除筛选」；空状态提供「清除筛选，查看全部」按钮
- 分页加载：首屏 30 张卡片，「加载更多」显示剩余场次，避免一次性渲染全部列表
- 筛选条件同步到地址栏 hash，刷新或复制链接后筛选状态保留，可直接分享
- 切换筛选后自动滚动回卡片区；空状态按关键词 / 日期 / 学校 / 类型分别给出对应提示
- 页面顶部显示精确到分钟的数据更新时间
- 卡片新标签页打开官方详情页（`rel="noopener"`）
- 侧边栏「人工代投」入口：弹窗带焦点圈定、Esc 关闭、关闭后焦点还原
- 响应式布局：大屏双栏，手机端自动上下堆叠，日历格子在小屏放大

## 技术栈

- Python 3.8+，[Playwright](https://playwright.dev/) 无头浏览器渲染动态列表页
- 多进程并发爬取，引擎插件化（`engines.py` 注册新平台即可）
- 纯静态前端：原生 CSS/JS，无构建步骤、无前端框架依赖
  - 在线访问时页面同源加载外置 `data.json`；同时内置一份数据快照作为兜底
  - 本地 `file://` 双击打开时浏览器拦截外部 JSON 请求，页面静默回退到内置快照，不弹提示；线上 http/https 加载失败时才提示当前为内置快照

## 快速开始

### 1. 安装 Python

需要 Python 3.8 以上。[下载地址](https://www.python.org/downloads/)

### 2. 安装依赖

```bash
pip install -r requirements.txt
playwright install chromium
```

> Windows 如果用 PowerShell 报错，试试 `python -m playwright install chromium`。

### 3. 运行

```bash
python crawler.py
```

跑完会在项目根目录生成 `index.html`、`data.json`，同时生成 `dist/` 静态部署目录；根目录页面供本地双击查看，`dist/` 供上传托管。Windows 用户也可以直接双击 `一键刷新.bat`，它会重新爬取并自动打开页面。

> 仓库里不包含 `index.html`、`data.json`、`dist/` 等运行产物（已在 `.gitignore` 中忽略），所以克隆后需要先跑一次 `python crawler.py` 才会生成页面。

### 4. 其他命令

```bash
python crawler.py --retry-failed    # 只重试上次真失败的学校
python crawler.py --only 湖南大学    # 只爬名称含该关键词的学校（调试用）
python crawler.py --export-csv      # 额外导出 CSV 表格
python detector.py <就业网URL>        # 探测新学校用哪个引擎
python -m unittest discover -s tests -v   # 不联网的核心逻辑回归测试
```

退出码：`0` 正常；`1` 全部目标都没有有效结果；`2` 配置错误（未启动浏览器）；`3` 已有另一个实例在运行。

## 公开部署（纯静态，面向国内访问）

当前版本**不依赖后端服务器和数据库**：`dist/` 里的全部内容上传到静态托管即可访问。爬虫仍然在你自己电脑上本地运行，跑完把新产物重新上传，属于手动刷新更新。

### 1. 部署目录内容

每次运行 `python crawler.py` 后，`dist/` 自动生成如下结构：

```
dist/
├── index.html        # 页面（内置数据快照兜底）
├── data.json         # 在线加载的外置数据
├── robots.txt        # 允许抓取；配置 SITE_URL 后才追加 Sitemap 行
├── sitemap.xml       # 站点地图（仅配置 SITE_URL 时生成）
└── assets/
    └── xianyu.jpg    # 页面素材
```

### 2. 填写站点域名（生成 sitemap 用）

打开 `config.py`，把 `SITE_URL` 改成你的正式域名（带 `https://`，结尾不加斜杠）：

```python
SITE_URL = "https://campus.example.com"
```

留空时只生成不带 sitemap 的 `robots.txt`，**不会**写入 `https://example.com` 占位地址；正式上线前填上真实域名再重跑一次爬虫，才会生成 `sitemap.xml`。

### 3. 国内静态托管选择

面向国内用户访问，优先使用国内云厂商的对象存储 + 静态网站功能，CDN 加速后国内访问稳定：

| 平台 | 做法 | 备注 |
|------|------|------|
| 腾讯云 COS | 新建存储桶 → 开启「静态网站」→ 上传 `dist/` 全部文件 → 可选绑定 CDN 域名 | 国内节点，文档与控制台在国内 |
| 阿里云 OSS | 新建 Bucket → 开启「静态页面」→ 上传 `dist/` 全部文件 → 可选绑定 CDN 域名 | 与阿里云其他产品打通方便 |
| 七牛云 / 又拍云 | 对象存储或 CDN 回源静态目录 | 同样属于国内节点方案 |

**域名与备案说明**：使用国内云厂商节点并绑定自己的域名，域名需要完成 ICP 备案才能通过 CDN / 静态域名正常对外访问；不绑定域名时，平台分配的临时访问域名可用于预览，但正式公开建议绑定备案域名。GitHub Pages、Vercel、Netlify、Cloudflare Pages 等海外免费平台无需备案，但国内访问速度和稳定性一般，不作为国内用户主选方案。

### 4. 首次上传步骤

1. 本地跑 `python crawler.py` 生成最新 `dist/`；
2. 进入对象存储控制台的「静态网站 / 静态页面」设置，把 `dist/` 目录下**所有文件按原目录结构**上传（`assets/` 文件夹要保留，不要把图片单独平铺到根目录）；
3. 记录平台分配的访问域名，或绑定已备案的自有域名；
4. 用浏览器打开首页，确认页面加载出场次列表、时间戳正常、图片能显示；
5. 浏览器开发者工具 Network 面板确认 `data.json` 状态码为 200，页面没有红色报错。

### 5. 日常手动刷新更新

数据不自动更新，需要新内容时按这个顺序操作：

1. 本地运行 `python crawler.py`（异常学校可加 `--retry-failed`）；
2. 重新生成 `dist/`；
3. 把 `dist/` 里改动的 `index.html`、`data.json`、`assets/` 重新上传覆盖；
4. 浏览器强制刷新（Ctrl+F5）确认看到最新时间戳。

对象存储通常支持批量上传覆盖；如果开了 CDN，上传后需要到 CDN 控制台刷新缓存，访客才会拿到新的 `data.json`。

### 6. 后续接后端的预留位置

前端启动逻辑集中在 `templates/index.html` 末尾的 `boot()` 函数：当前是 `fetch('data.json')` 读取静态文件。以后需要在线接口时，只把这个请求地址替换成后端 API 地址，数据解析结构保持 `{updated_at, data}` 即可，页面其余筛选、渲染逻辑无需改动。爬虫本身不建议部署到公网小服务器：Playwright 启动 Chromium 内存占用高，且机房 IP 容易被高校就业网限流。

## 怎么加自己的学校

### 第一步：探测引擎

打开学校就业网的宣讲会列表页，复制浏览器地址栏的 URL，然后跑：

```bash
python detector.py https://xxx.bysjy.com.cn/module/careers
```

脚本会自动试所有引擎，告诉你用哪个，并打印好配置行。

### 第二步：加到 config.py

打开 `config.py`，在 `SCHOOLS` 列表里加一行宣讲会；如果学校还有双选会，再照下面「宣讲会和双选会怎么配对配置」补一行双选会：

```python
{"name": "你的大学", "base": "https://xxx.bysjy.com.cn",
 "list_path": "/module/careers", "engine": "bysjy"},
```

### 目前支持的引擎

| engine | 适用场景 | 列表页特征 |
|--------|---------|-----------|
| `bysjy` | 云就业平台宣讲会卡片布局 | 卡片 `li.career-card`；域名可能是 `bysjy.com.cn`，也可能是同结构的其他域名 |
| `bysjy_jobfair` | 云就业平台双选会卡片布局 | 卡片 `li.jobfair-card`，路径 `/module/jobfairs` |
| `bysjy_table` | 云就业平台旧版表格宣讲会 | 宣讲会以表格行 `tr` 展示，没有卡片 |
| `bysjy_table_jobfair` | 云就业平台旧版表格双选会 | 双选会以表格行 `tr` 展示，列位与宣讲会表格不同 |
| `teachin` | 中南大学 / 南华大学同款独立站宣讲会 | 路径 `/teachin`，URL 驱动翻页 |
| `teachin_jobfair` | 中南大学 / 南华大学同款独立站双选会 | 路径 `/jobfair`，结构与宣讲会一致 |

如果学校用的是其他平台，需要在 `engines.py` 里新加一个引擎（参考现有写法），然后在 `ENGINES` 字典里注册。

### 宣讲会和双选会怎么配对配置

同一所学校通常配两行：一行宣讲会、一行双选会，双选会的来源名**必须带 `(双选会)`**，程序据此把标签标成「双选会」并归到对应类型里：

```python
{"name": "长沙理工大学", "base": "https://csust.bysjy.com.cn",
 "list_path": "/module/careers?menu_id=56&self_id=43428", "engine": "bysjy"},
{"name": "长沙理工大学(双选会)", "base": "https://csust.bysjy.com.cn",
 "list_path": "/module/jobfairs", "engine": "bysjy_jobfair"},
```

> 注意：云就业平台的 `/module/jobfairs` 是**全省双选会大厅**，列表里会混入外校场次。程序会按「主办方 = 本校名」，或主办方为「云校招」且标题 / 地点带本校名来识别本校场次；无主办方时标题或地点必须含本校名，外校场次自动剔除。

## 配置说明

打开 `config.py`：

```python
MAX_PAGES = 15                 # 每所学校最多翻多少页
MAX_DAYS_FUTURE = 180          # 只保留未来多少天内的场次
RETRY_ON_ERROR = 2              # 单校异常时的总尝试次数（不再按“条数少”盲目重爬）
CONCURRENCY = 3                # 并发进程数（不要超过 4，避免给学校服务器压力）
REQUEST_DELAY = 1.5            # 每所学校之间的随机延迟秒数（礼貌爬取）
DEBUG_DUMP = False             # True = 保存每校第一页 HTML 到 debug/
HEADLESS = True                # False = 显示浏览器窗口（调试用）
PAGE_WAIT_MS = 1500            # 网络空闲后再固定等待多少毫秒
ITEMS_PER_PAGE = 30            # 前端每页加载多少张卡片（加载更多）
SITE_URL = ""                  # 公开部署后的站点域名，用于生成 sitemap.xml，上线前填写
```

## 文件说明

```
project/
├── crawler.py          # 主程序（调度、并发、数据清洗、页面生成）
├── templates/
│   └── index.html      # 页面模板（HTML/CSS/JS，含 __DATA__ 等占位符）
├── config.py           # 配置文件（加学校、改参数在这里）
├── engines.py          # 引擎插件（bysjy / bysjy_jobfair / bysjy_table / bysjy_table_jobfair / teachin / teachin_jobfair）
├── detector.py         # 新学校探测脚本
├── tests/              # 不联网的核心逻辑回归测试
├── requirements.txt    # 依赖清单
├── 一键刷新.bat        # 双击即重新爬取并打开页面（Windows）
├── assets/             # 页面素材（店铺名片图，部署时随 dist/assets 上传）
├── docs/               # README 预览截图
├── dist/               # 公开静态部署目录（自动生成，上传托管用）
├── index.html          # 本地查看页面（自动生成）
├── data.json           # 最新数据（自动生成，本地与 dist 各一份）
├── failed.json         # 真失败学校清单及原因（自动生成）
├── run.log             # 本次运行日志（自动生成）
├── run.log.1           # 上一次运行日志（自动生成，便于回溯）
└── .crawler.lock       # 单实例锁文件（自动生成）
```

## 常见问题

**Q: 跑起来报错 "Executable doesn't exist"**
A: 没装浏览器内核，跑 `playwright install chromium`。

**Q: 某所学校一直抓不到数据**
A: 先跑 `python detector.py <那所学校的URL>` 看能不能抓到。如果抓不到，可能是学校改版了、需要登录，或当前确实没有未来场次。把 `config.py` 里的 `DEBUG_DUMP` 改成 `True`，跑完去 `debug/` 目录看第一页 HTML 长什么样。

**Q: `failed.json` 里为什么有学校？**
A: 只记录真正抛异常的学校（网络、浏览器、未知引擎等）。抽取 0 条会在日志里单独告警，不会写进 `failed.json`；这类学校下次跑 `python crawler.py --retry-failed` 不会被误重试。

**Q: 跑一次要多久？**
A: 26 个配置项全量约 1 分钟（并发 3 进程 + 浏览器复用）；原实现每所学校冷启动一次浏览器、还会盲目重爬，约 2 分钟。

**Q: 双击打开会显示"在线数据加载失败，显示内置快照"吗？**
A: 不会。本地 `file://` 双击时浏览器拦截外部 `data.json` 请求属于预期行为，页面静默改用内嵌快照渲染，不弹提示条；只有部署到 http/https 环境后在线加载 `data.json` 失败，才会显示内置快照提示。

**Q: 可以定时自动跑吗？**
A: 爬虫可以定时：Windows 用任务计划程序，macOS/Linux 用 crontab，定时执行 `python crawler.py`。纯静态版本本身不会自动同步到托管平台，跑完后仍需把新的 `dist/` 上传覆盖；后续接入后端或 CI 自动部署后才能做到线上自动更新。

## 免责声明

- 本项目仅用于个人求职信息聚合与学习交流，爬取的数据版权归各高校就业网所有
- 页面中的时间、地点以各高校官方页面为准，使用前请回到官方详情页核对
- 请遵守各高校就业网的 robots 协议，不要频繁请求给学校服务器造成压力
- 页面侧边栏的代投咨询入口由站点运营者自行维护，相关服务与责任由运营者承担
- 因不当使用造成的后果由使用者自行承担

## License

[MIT](LICENSE)
