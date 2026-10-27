# 高校校招宣讲会聚合爬虫

把多所高校就业网的宣讲会/双选会信息聚合成一个可筛选、可搜索的网页，双击 `index.html` 就能看。

## 功能

- 一键爬取多所高校的校招宣讲会和双选会
- 自动过滤已结束的宣讲会
- 卡片式展示：日期 + 企业名 + 地点 + 时间 + 学校
- 日历视图：点日期筛选当天宣讲会，日期上显示场次数量
- 快捷过滤：今天 / 明天 / 本周
- 学校下拉筛选 + 企业名/地点关键词搜索
- 线上/专场标签自动识别
- 点击卡片直接跳转该校就业网详情页
- 自动去重、自动重试失败的学校
- 多进程并发爬取，支持 `--retry-failed` 只重试失败学校
- 可选导出 CSV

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

跑完会生成 `index.html`，用浏览器打开即可。

### 4. 其他命令

```bash
python crawler.py --retry-failed    # 只重试上次失败的学校
python crawler.py --export-csv      # 额外导出 CSV 表格
python detector.py <就业网URL>        # 探测新学校用哪个引擎
```

## 怎么加自己的学校

### 第一步：探测引擎

打开学校就业网的宣讲会列表页，复制浏览器地址栏的 URL，然后跑：

```bash
python detector.py https://xxx.bysjy.com.cn/module/careers
```

脚本会自动试所有引擎，告诉你用哪个，并打印好配置行。

### 第二步：加到 config.py

打开 `config.py`，在 `SCHOOLS` 列表里加一行：

```python
{"name": "你的大学", "base": "https://xxx.bysjy.com.cn",
 "list_path": "/module/careers", "engine": "bysjy"},
```

### 目前支持的引擎

| engine | 适用场景 | 列表页特征 |
|--------|---------|-----------|
| `bysjy` | 云就业平台宣讲会 | URL 含 `bysjy.com.cn`，卡片布局 |
| `bysjy_jobfair` | 云就业平台双选会 | URL 含 `bysjy.com.cn`，路径是 `/module/jobfairs` |
| `teachin` | 中南大学/南华大学同款独立站 | 路径是 `/teachin`，URL 驱动翻页 |

如果学校用的是其他平台，需要在 `engines.py` 里新加一个引擎（参考现有写法），然后在 `ENGINES` 字典里注册。

## 配置说明

打开 `config.py`：

```python
MAX_PAGES = 15                 # 每所学校最多翻多少页
MAX_DAYS_FUTURE = 180           # 只保留未来多少天内的宣讲会
RETRY_IF_LESS_THAN = 3          # 少于多少条自动重爬一次
CONCURRENCY = 3                 # 并发进程数（不要超过 4）
REQUEST_DELAY = 1.5             # 学校之间的随机延迟秒数
DEBUG_DUMP = False              # True = 保存每校第一页 HTML 到 debug/
HEADLESS = True                 # False = 显示浏览器窗口（调试用）
```

## 文件说明

```
wang_jiuye/
├── crawler.py          # 主程序（调度、并发、输出）
├── config.py           # 配置文件（加学校改这里）
├── engines.py          # 引擎插件（bysjy / teachin）
├── detector.py         # 新学校探测脚本
├── requirements.txt    # 依赖清单
├── index.html          # 输出页面（自动生成）
├── data.json           # 最新数据（自动生成）
├── failed.json         # 失败学校清单（自动生成）
└── run.log             # 运行日志（自动生成）
```

## 常见问题

**Q: 跑起来报错 "Executable doesn't exist"**
A: 没装浏览器内核，跑 `playwright install chromium`。

**Q: 某所学校一直抓不到数据**
A: 先跑 `python detector.py <那所学校的URL>` 看能不能抓到。如果抓不到，可能是学校改版了，或者需要登录。把 `config.py` 里的 `DEBUG_DUMP` 改成 `True`，跑完去 `debug/` 目录看第一页 HTML 长什么样。

**Q: 跑一次要多久？**
A: 10 所学校大概 1-2 分钟（并发 3 进程）。学校越多越久。

**Q: 可以定时每天自动跑吗？**
A: Windows 用任务计划程序，macOS/Linux 用 crontab，定时执行 `python crawler.py`。

## 免责声明

- 本项目仅供学习交流使用，爬取的数据版权归各高校就业网所有
- 请遵守各高校就业网的 robots 协议，不要频繁请求给学校服务器造成压力
- 请勿将本项目用于商业用途
- 因不当使用造成的后果由使用者自行承担

## License

[MIT](LICENSE)
