# -*- coding: utf-8 -*-
"""非校内招聘信息爬虫（按省份分开存）。

抓"企业直接发在就业网上的招聘公告/招聘信息"，不含宣讲会、双选会——
那两类留在各自省份的宣讲会项目里，不进这个库。

平台
  才立方（91wllm 系、career.csu.edu.cn、jiuye.usc.edu.cn 同款）
      列表  https://<host>/campus
      详情  https://<host>/campus/view/id/<id>
      列表正文大多不在 HTML 里，而是内联在
          $("#content<随机id>").each(function(){ $(this).replaceWith(
              Base64.decode(unzip("<bz+deflate+base64>")<.substr(N)>)); });
      的压缩块中，解码后才是 <ul class="infoList">；也有站点（如中南大学）
      本身就服务端渲染，直接当普通 HTML 解析。两种情况按"能解出就解码"处理。
  华科（job.hust.edu.cn）
      列表  /zpxx123123/index[_N].htm 与 /searchJob.do?type=3|4|6
      详情  /zpinfo1|3/<id>.htm  正文在 div.txt；岗位表列名不固定，按表头关键字映射。

产物
  <省份>/jobs.json   {"updated_at","province","announcements","count",
                      "data":[{school,company,title,date,time,expired,views,url,body,
                               jobs:[{title,salary,degree,majors,city,headcount,descript,
                                      require,keywords,welfare,publish_id,job_url}]}]}
  字段与宣讲会项目的 jobs.json 兼容，简历工作台能直接合并导入。
  index.html         两份 json 内联进去，双击即可看（file:// 下 fetch 会被 CORS 拦）。

用法
  python crawl.py                        # 三省都刷；默认抓最近 90 天
  python crawl.py --province 湖北
  python crawl.py --only 华中科技大学     # 只刷一所；不重建 index / 不更新岗位库索引
  python crawl.py --days 30              # 改抓最近 30 天（届别归档规则不变）
  python crawl.py --no-index             # 只更新数据，不重建 index.html / 岗位库索引

产物补充
  <省份>/jobs_history.json  窗口外（非当前届）的旧记录，移动归档，不销毁
  <省份>/failed.json        本次失败清单（学校 / 阶段 / 目标 / 错误 / 时间）
  <省份>/window.json        本次届别窗口，便于排查
  run.log                   本次运行日志（保留上一份 run.log.1）

退出码
  0 成功；2 有失败但数据已写入；3 已有实例在跑；4 旧数据损坏未写入。
"""
import argparse
import base64
import json
import os
import random
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from html import unescape
from urllib.parse import quote, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # <仓库根目录>\非校内招聘信息
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:   # 脚本入口与 `import crawl` 两种方式都能找到同目录模块
    sys.path.insert(0, _HERE)

DEFAULT_DAYS = 90   # 默认只抓最近 90 天，减少翻页和 404；不影响届别归档
# 80 页实测会截断武大/华科/中南的 90 天窗口；武大接口 2026-11-23 报告 237 页。
# 250 只是异常安全上限，正常仍按 cutoff 或平台 totalPage 提前停止。
DEFAULT_MAX_PAGES = 250
JOBKIT_ROOT = os.path.dirname(ROOT)                                  # <仓库根目录>（jobkit 所在目录）

# 共享工具放在 <仓库根目录>\jobkit：届别窗口、原子写、单实例锁、备份保留。
# 三个省的校内爬虫也会用同一份实现，避免各写一套。
if JOBKIT_ROOT not in sys.path:
    sys.path.insert(0, JOBKIT_ROOT)
from jobkit.bysjy_detail import load_job_detail as load_bysjy_job_detail  # noqa: E402
from jobkit.docread import (  # noqa: E402
    enrich_detail as enrich_doc_detail, is_login_wall, is_placeholder,
)
from jobkit.cohort import (  # noqa: E402
    cohort_of, cohort_window, recruit_cohort_of_record,
)
from jobkit.expiry import drop_expired  # noqa: E402
from jobkit.fsutil import (  # noqa: E402
    FileLock, atomic_write_json, atomic_write_text, backup_json,
)
from salary_fallback import extract_salary  # noqa: E402  正文叙述式薪资兜底

LOCK_PATH = os.path.join(ROOT, ".crawler.lock")
LOG_PATH = os.path.join(ROOT, "run.log")
DOC_CACHE_DIR = os.path.join(ROOT, ".doc_cache")   # PDF/图片抽出来的正文，按 URL 缓存 30 天

# 退出码（写进 README；调度侧据此判断成败）
EXIT_OK = 0          # 全部成功
EXIT_PARTIAL = 2     # 有学校/页面失败，或索引更新失败；数据已写入
EXIT_LOCKED = 3       # 已有实例在跑
EXIT_OLD_DATA = 4    # 旧 jobs.json 损坏，拒绝覆盖写入

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
TIMEOUT = 25
RETRY = 3
WORKERS = 6      # 单所学校内部的详情并发
SCHOOL_WORKERS = 6  # 跨学校并发（各校域名不同，限速互不挤占）
DELAY = 0.12     # 同一域名内两次请求的最小间隔（秒）

# ---------------------------------------------------------------- 企业名清洗
# 规则实现已抽到同目录 company.py（纯函数、无 IO），本模块只导入，保留原名可用。
from company import (  # noqa: E402
    FAIR_TITLE_RE,
    clean_company,
    infer_company_from_title,
    is_fair_notice,
)

# ---------------------------------------------------------------- 数据源清单

SOURCES = {
    "湖北": [
        {
            # 自建站，列表/详情都是 POST ajax 接口，token 是前端 init.js 里写死的游客值 "111"
            "school": "武汉大学", "kind": "whu", "base": "https://xsjy.whu.edu.cn",
            "types": [{"type": 1, "name": "招聘信息"}, {"type": 2, "name": "实习信息"}],
        },
        {"school": "华中师范大学", "kind": "cailifang", "base": "https://ccnu.91wllm.cn"},
        {"school": "华中农业大学", "kind": "cailifang", "base": "https://hzau.91wllm.cn"},
        {"school": "湖北大学",     "kind": "cailifang", "base": "https://hubu.91wllm.cn"},
        {"school": "武汉科技大学", "kind": "cailifang", "base": "https://wust.91wllm.cn"},
        {"school": "中南民族大学", "kind": "cailifang", "base": "https://scuec.91wllm.cn"},
        {"school": "长江大学",     "kind": "cailifang", "base": "https://yangtzeu.91wllm.cn"},
        {"school": "三峡大学",     "kind": "cailifang", "base": "https://ctgu.91wllm.cn"},
        {"school": "湖北工业大学", "kind": "cailifang", "base": "https://hbut.91wllm.cn"},
        {"school": "湖北医药学院", "kind": "cailifang", "base": "https://hbmu.91wllm.cn"},
        {"school": "中国地质大学(武汉)", "kind": "cailifang", "base": "https://cug.91wllm.cn"},
        {
            "school": "华中科技大学", "kind": "hust", "base": "https://job.hust.edu.cn",
            "lists": [
                # 招聘信息走 index_N.htm 分页，是数量主体
                {"name": "招聘信息", "url": "/zpxx123123/index.htm",
                 "page": "/zpxx123123/index_{n}.htm"},
                # 医科/实习生栏目的列表页 searchJob.do 只认第一页（page 参数无效），
                # 各取最新 15 条；基层就业栏目实测没有可解析条目，未接入。
                {"name": "医科招聘信息", "url": "/searchJob.do?type=3&fbsj=", "page": ""},
                {"name": "实习生信息", "url": "/searchJob.do?type=4&fbsj=", "page": ""},
            ],
        },
    ],
    "湖南": [
        {"school": "中南大学", "kind": "cailifang", "base": "https://career.csu.edu.cn"},
        {"school": "南华大学", "kind": "cailifang", "base": "https://jiuye.usc.edu.cn"},
        # 云就业（bysjy）系：列表由前端 Vue 渲染，但取数接口是匿名 GET /module/getjobs
        {"school": "长沙理工大学",     "kind": "bysjy", "base": "https://csust.bysjy.com.cn"},
        {"school": "湘潭大学",         "kind": "bysjy", "base": "https://xtdxjy.bysjy.com.cn"},
        {"school": "湖南农业大学",     "kind": "bysjy", "base": "https://jy.hunau.edu.cn"},
        {"school": "中南林业科技大学", "kind": "bysjy", "base": "https://jy.csuft.edu.cn"},
        {"school": "湖南大学",         "kind": "bysjy", "base": "https://scc.hnu.edu.cn"},
        {"school": "湖南科技大学",     "kind": "bysjy", "base": "https://jy.hnust.edu.cn"},
        {"school": "湖南师范大学",     "kind": "bysjy", "base": "https://hnsf.bysjy.com.cn"},
        {"school": "湖南工业大学",     "kind": "bysjy", "base": "https://hngydx.bysjy.com.cn"},
        {"school": "湖南第一师范学院", "kind": "bysjy", "base": "https://hndysf.bibibi.net"},
        {"school": "湖南中医药大学",   "kind": "bysjy", "base": "https://jiuye.hnucm.edu.cn"},
    ],
    # 江西 12 所推免资格高校里已实测可取的 6 所，全部是云就业（bysjy）系；
    # 站点地址取自各校官网「就业」入口，/module/getjobs 匿名 GET 直接返回岗位字段。
    "江西": [
        {"school": "南昌大学",     "kind": "bysjy", "base": "https://ncdx.bysjy.com.cn"},
        {"school": "东华理工大学", "kind": "bysjy", "base": "https://ecut.bysjy.com.cn"},
        {"school": "江西农业大学", "kind": "bysjy", "base": "https://jxau.bysjy.com.cn"},
        {"school": "江西师范大学", "kind": "bysjy", "base": "https://jxsf.bysjy.com.cn"},
        # 这两家的 TLS 证书签的是别的域名（访问 https 会 hostname mismatch），站点本身不强制 https，
        # 实测 http 直连 200 且返回同一套接口，因此这里用 http。
        {"school": "江西财经大学", "kind": "bysjy", "base": "http://career.jxufe.edu.cn"},
        {"school": "江西中医药大学", "kind": "bysjy", "base": "http://zsjyc.jxutcm.edu.cn"},
        # 2026-11-19 复测：省平台三个子站的 /campus 公告页已不再跳登录，解压后是标准 infoList；
        # 绝对 URL 的 href 已由 CAMPUS_LINK 兼容，详情走才立方解析（多数无职位表，正文当公告）。
        {"school": "华东交通大学", "kind": "cailifang", "base": "https://jxdxsjy.jx.edu.cn/ecjtu"},
        {"school": "南昌航空大学", "kind": "cailifang", "base": "https://jxdxsjy.jx.edu.cn/nchu"},
        {"school": "景德镇陶瓷大学", "kind": "cailifang", "base": "https://jxdxsjy.jx.edu.cn/jci"},
    ],
}

# 云就业（bysjy）系已接入（接口 /module/getjobs 匿名可读），这里只留其它暂未接入的。
PENDING = {
    "湖南": [],
    "湖北": ["武汉理工大学", "中南财经政法大学"],
    # 江西 4 所里：华东交通/南昌航空/景德镇陶瓷的 /campus 公告页 2026-11-19 已恢复，已加入 SOURCES；
    # 江西理工是自建 SPA，公告走 /api/portal/zp/zpList、岗位走 lectureDetail.positionList，
    # 已由 <仓库根目录>\江西\project\extract_jobs_platform.py + crawl_online_jx.py 两条路覆盖。
    "江西": ["江西理工大学"],
}

# ---------------------------------------------------------------- HTTP

# 同一个域名内保持 DELAY 秒间隔；不同域名互不阻塞。
# 原来是一把全局锁 sleep，所有学校的请求排成一条队，跨校并行也提不速。
_gate_guard = threading.Lock()
_gate_locks = {}
_gate_last = {}
_gate_cooldown = {}   # 站点返回 404 后，整域冷却到某个时刻，避免并发 worker 继续打


def _cool(host, seconds):
    """把某个域名的下一次请求推到 seconds 秒之后；同域所有线程一起生效。"""
    with _gate_guard:
        _gate_cooldown[host] = max(_gate_cooldown.get(host, 0), time.time() + seconds)


def _gate(url):
    host = urlparse(url).netloc
    with _gate_guard:
        lock = _gate_locks.setdefault(host, threading.Lock())
    with lock:
        target = max(_gate_last.get(host, 0) + DELAY, _gate_cooldown.get(host, 0))
        wait = target - time.time()
        if wait > 0:
            time.sleep(wait)
        _gate_last[host] = time.time()


# 只重试“临时性失败”：超时、连接错误、5xx/429。
# 4xx（含 404/403）、JSON 解析错误、TLS 证书错误都直接失败，别把 3 次退避浪费在不会变的地方。
RETRY_STATUS = (408, 425, 429, 500, 502, 503, 504)


def _retryable(exc) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in RETRY_STATUS or exc.code >= 500
    if isinstance(exc, ssl.SSLError):
        return False
    if isinstance(exc, (TimeoutError, socket.timeout, ConnectionError)):
        return True
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, ssl.SSLError):
            return False
        return isinstance(reason, (TimeoutError, socket.timeout, ConnectionError, OSError))
    return False


def _backoff(attempt: int) -> None:
    # 固定 1s/3s 会让并发 worker 同时再打同一站点，加 0–0.5s 抖动
    time.sleep(1.0 + attempt * 2.0 + random.uniform(0, 0.5))


def _log_retry(attempt: int, total: int, exc: Exception, retrying: bool) -> None:
    if retrying:
        print(f"    第{attempt}/{total}次失败 {type(exc).__name__}: {exc}；退避后重试")
    else:
        print(f"    失败 {type(exc).__name__}: {exc}；不可重试")


def fetch(url, attempts=RETRY, context=None, retry_404=False, quick_404=False):
    """GET 页面，返回 utf-8 文本；可重试错误才重试，仍失败抛最后一次异常。

    retry_404 只给列表页/才立方用：这些站点在翻页或限流时会短暂返回 404，
    同一个 URL 过几秒又恢复 200。命中 404 时在 attempts 范围内整域冷却后重试。
    quick_404 只控制是否打印冷却日志；详情与列表使用相同的同域退避，避免并发重试。
    """
    last = None
    host = urlparse(url).netloc
    for i in range(attempts):
        try:
            _gate(url)
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Accept": "text/html,application/xhtml+xml",
            })
            with urllib.request.urlopen(req, timeout=TIMEOUT, context=context) as resp:
                raw = resp.read()
            return raw.decode("utf-8", "ignore")
        except Exception as exc:  # noqa: BLE001
            last = exc
            if (retry_404 and i + 1 < attempts and isinstance(exc, urllib.error.HTTPError)
                    and exc.code == 404):
                if not quick_404:
                    print(f"    404（{host}）冷却后重试")
                # 详情并发也会触发平台的临时 404；让同域所有 worker 一起冷却，
                # 否则其余请求继续打站点，0.35 秒后的单线程重试仍多半失败。
                _cool(host, 1.5 + random.uniform(0, 0.5))
                continue
            if i + 1 < attempts and _retryable(exc):
                _log_retry(i + 1, attempts, exc, True)
                _backoff(i)
                continue
            if i + 1 < attempts:
                _log_retry(i + 1, attempts, exc, False)
            break
    raise last


def fetch_bytes(url, max_bytes, referer="", attempts=2):
    """下载 PDF/图片等二进制附件，带大小上限。

    附件常挂在证书配置不规范的校就业网域名下，这里统一用宽松 TLS；
    只读取字节，不解析页面，不会把证书错误当成页面内容。
    """
    last = None
    for i in range(attempts):
        try:
            _gate(url)
            headers = {
                "User-Agent": UA,
                "Accept": "application/pdf,image/*,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9",
            }
            if referer:
                headers["Referer"] = referer
            req = urllib.request.Request(quote(url, safe=":/?#[]@!$&'()*+,;=%"), headers=headers)
            with urllib.request.urlopen(req, timeout=TIMEOUT,
                                        context=ssl._create_unverified_context()) as resp:
                chunks, total = [], 0
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(f"附件超过 {max_bytes // 1024 // 1024}MB 上限")
                    chunks.append(chunk)
                return b"".join(chunks)
        except Exception as exc:  # noqa: BLE001
            last = exc
            if i + 1 < attempts and _retryable(exc):
                _backoff(i)
                continue
            break
    raise last


def post_json(url, form, token="", referer="", attempts=RETRY, retry_404=False,
              quick_404=False):
    """POST 表单，按 JSON 解析；失败重试。"""
    last = None
    host = urlparse(url).netloc
    body = urllib.parse.urlencode(form).encode("utf-8")
    for i in range(attempts):
        try:
            _gate(url)
            headers = {
                "User-Agent": UA,
                "Accept": "application/json, text/javascript, */*",
                "X-Requested-With": "XMLHttpRequest",
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            }
            if token:
                headers["token"] = token
            if referer:
                headers["Referer"] = referer
            req = urllib.request.Request(url, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                raw = resp.read()
            return json.loads(raw.decode("utf-8", "ignore"))
        except Exception as exc:  # noqa: BLE001
            last = exc
            if (retry_404 and i + 1 < attempts and isinstance(exc, urllib.error.HTTPError)
                    and exc.code == 404):
                if not quick_404:
                    print(f"    404（{host}）冷却后重试")
                # 详情并发也会触发平台的临时 404；让同域所有 worker 一起冷却，
                # 否则其余请求继续打站点，0.35 秒后的单线程重试仍多半失败。
                _cool(host, 1.5 + random.uniform(0, 0.5))
                continue
            if i + 1 < attempts and _retryable(exc):
                _log_retry(i + 1, attempts, exc, True)
                _backoff(i)
                continue
            if i + 1 < attempts:
                _log_retry(i + 1, attempts, exc, False)
            break
    raise last


def get_json(url, referer="", attempts=RETRY, retry_404=False):
    """GET 并按 JSON 解析（云就业那类 XHR 接口用）。"""
    last = None
    host = urlparse(url).netloc
    for i in range(attempts):
        try:
            _gate(url)
            headers = {
                "User-Agent": UA,
                "Accept": "application/json, text/javascript, */*",
                "X-Requested-With": "XMLHttpRequest",
                "Accept-Language": "zh-CN,zh;q=0.9",
            }
            if referer:
                headers["Referer"] = referer
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                raw = resp.read()
            return json.loads(raw.decode("utf-8", "ignore"))
        except Exception as exc:  # noqa: BLE001
            last = exc
            if (retry_404 and i == 0 and isinstance(exc, urllib.error.HTTPError)
                    and exc.code == 404):
                print(f"    404（{host}）冷却后重试")
                _cool(host, 1.5 + random.uniform(0, 0.5))
                continue
            if i + 1 < attempts and _retryable(exc):
                _log_retry(i + 1, attempts, exc, True)
                _backoff(i)
                continue
            if i + 1 < attempts:
                _log_retry(i + 1, attempts, exc, False)
            break
    raise last


def plain(html):
    """去标签、解实体、压空白，输出纯文本。"""
    txt = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", html or "")
    txt = re.sub(r"<br[^>]*>|</p>|</div>|</li>|</tr>", "\n", txt)
    txt = re.sub(r"<[^>]+>", "", txt)
    txt = unescape(txt).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", x).strip() for x in txt.splitlines()]
    return "\n".join([x for x in lines if x])


def origin_of(url):
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


DIV_OPEN = re.compile(r"<div\b", re.I)
DIV_CLOSE = re.compile(r"</div>", re.I)


def div_slice(html, start):
    """从 start 处的 <div 开始，按标签深度取到配对的 </div>，返回内部 HTML。

    华科正文里的 div.txt 有好几个同名块，用正则懒匹配会截歪；这里按深度走。
    """
    depth, pos = 0, start
    while True:
        o = DIV_OPEN.search(html, pos)
        c = DIV_CLOSE.search(html, pos)
        if not c:
            return html[start:]
        if o and o.start() < c.start():
            depth += 1
            pos = o.end()
        else:
            depth -= 1
            pos = c.end()
            if depth <= 0:
                return html[start:c.start()]


# ---------------------------------------------------------------- 才立方解码

UNZIP_RE = re.compile(r'unzip\("([A-Za-z0-9+/=]+)"\)((?:\.substr\(\d+\))*)')


def _b64(text):
    s = re.sub(r"\s+", "", text or "")
    if len(s) < 8:
        return None
    s += "=" * (-len(s) % 4)
    try:
        return base64.b64decode(s, validate=False).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return None


def tag_inner(html, start, tag):
    """从 start 处的 <tag ...> 开始，按同名标签深度取内部 HTML。"""
    open_re = re.compile(r"<%s\b" % tag, re.I)
    close_re = re.compile(r"</%s>" % tag, re.I)
    m = open_re.match(html, start)
    if not m:
        return ""
    head_end = html.find(">", m.end())
    if head_end < 0:
        return ""
    pos, depth = head_end + 1, 1
    while True:
        o = open_re.search(html, pos)
        c = close_re.search(html, pos)
        if not c:
            return ""
        if o and o.start() < c.start():
            depth += 1
            pos = o.end()
        else:
            depth -= 1
            if depth == 0:
                return html[head_end + 1:c.start()]
            pos = c.end()


def content_container(html):
    """才立方没有 unzip 压缩块时，从常见正文容器里取正文 HTML。

    只认 section#content / div.txt / article，不拿整页充数——否则导航、登录框
    都会被当成正文。认不出就返回空串，保持原来的“没有正文”判断。
    """
    for pat, tag in (
        (r'<section[^>]*\bid=["\']content', "section"),
        (r'<article\b', "article"),
    ):
        m = re.search(pat, html or "", re.I)
        if m:
            inner = tag_inner(html, m.start(), tag)
            if len(plain(inner)) >= 20:
                return inner
    m = re.search(r'<div[^>]+class=["\'][^"\']*\btxt\b', html or "", re.I)
    if m:
        inner = div_slice(html, m.start())
        if len(plain(inner)) >= 20:
            return inner
    return ""


def cailifang_content(html):
    """解出页面里 section#content 的压缩块；没有压缩块就原样返回。

    content id 每次请求都是随机数字，不绑 id：按 unzip(...) 出现顺序取，
    挂在后面的 .substr(N) 先对解压文本切片，再 base64 解码。
    """
    got = []
    for m in UNZIP_RE.finditer(html):
        try:
            txt = zlib.decompress(base64.b64decode(m.group(1)), 15).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            continue
        for n in re.findall(r"\.substr\((\d+)\)", m.group(2)):
            txt = txt[int(n):]
        inner = _b64(txt)
        if inner is not None:
            # Base64.decode(...) 后面还可能挂一个 .substr(N)（如中南大学：先剥 JS 串前缀）
            for n in re.findall(r"\.substr\((\d+)\)", html[m.end():m.end() + 40]):
                inner = inner[int(n):]
            if "<" in inner and "</" in inner:
                got.append(inner)
        elif "<" in txt and "</" in txt:
            got.append(txt)
    return "\n".join(got) if got else html


# ---------------------------------------------------------------- 才立方：列表

INFO_BLOCK = re.compile(r'<ul class="infoList">([\s\S]*?)</ul>')
CAMPUS_LINK = re.compile(
    r'href="(?:https?://[^"]+)?(/campus/view/id/(\d+))"[\s\S]*?>([\s\S]{0,120}?)</a>')
DATE_RE = re.compile(r"20\d\d-\d\d-\d\d")


def parse_campus_list(content, base):
    items = []
    for block in INFO_BLOCK.findall(content):
        m = CAMPUS_LINK.search(block)
        if not m:
            continue
        title = plain(m.group(3)).strip()
        if not title:
            continue
        dates = DATE_RE.findall(block)
        city = ""
        cm = re.search(r'<li class="span1"[^>]*>([\s\S]*?)</li>', block)
        if cm:
            city = plain(cm.group(1)).strip()
        items.append({
            "url": base + m.group(1),
            "id": m.group(2),
            "title": title,
            "date": dates[0] if dates else "",
            "city": city,
        })
    return items


def _page_hint(html: str) -> str:
    """列表解析为空时，给一句人话提示：是登录墙还是改版。"""
    if "统一身份认证" in html:
        return "统一身份认证/SSO 登录页"
    if "学生登录" in html or "请先登录" in html:
        return "登录页，需登录态"
    if "访问受限" in html or "安全验证" in html:
        return "访问受限/验证码"
    return "列表结构可能改版"


def crawl_cailifang(src, cutoff, max_pages, failed=None):
    """按 ?page=N 翻页。

    分页条里的 href 不可靠：中南大学的分页链接是一串自我嵌套的
    /campus/index/doxxx1/career.csu.edu.cn/domain%253Djobcsu.../page/110/city/city，
    跟着它翻会拿回同一页。实测 /campus?page=N 在所有已接入的才立方站点都有效。
    """
    failed = failed if failed is not None else []
    base = src["base"].rstrip("/")
    seen, items, page = set(), [], 1
    while page <= max_pages:
        url = base + "/campus" + ("" if page == 1 else f"?page={page}")
        try:
            raw = fetch(url, retry_404=True)
        except Exception as exc:  # noqa: BLE001
            if page == 1:
                failed.append(_failure(src["school"], "列表", url, exc))
                print(f"    × 第1页失败 {type(exc).__name__}: {exc}")
                return []
            # 翻到后面才失败：保留已抓页，但必须记账；静默按末页会掩盖窗口内漏抓。
            failed.append(_failure(src["school"], "列表", url, exc))
            print(f"    [WARNING] 第{page}页失败 {type(exc).__name__}: {exc}；"
                  f"保留已抓 {len(items)} 条，按末页处理")
            break
        content = cailifang_content(raw)
        batch = parse_campus_list(content, base)
        if not batch:
            if page == 1:
                hint = _page_hint(raw)
                print(f"    ! 解不出条目：{url}（{hint}）")
                failed.append(_failure(src["school"], "列表", url,
                                       ValueError(f"列表解析为空（{hint}）")))
            break
        fresh = 0
        for it in batch:
            if it["id"] in seen:
                continue
            seen.add(it["id"])
            items.append(it)
            fresh += 1
        newest = max((x["date"] for x in batch if x["date"]), default="")
        print(f"    第{page}页 {len(batch)} 条，新增 {fresh}（累计 {len(items)}）"
              + (f"，最新 {newest}" if newest else ""))
        # 用"最新一条"判断是否翻过头：才立方列表里有置顶的旧汇总帖，
        # 拿最早的一条判会提前停页（武汉科技大学第 1 页就有 9 月的置顶帖）。
        if newest and newest < cutoff:
            break
        if page > 1 and fresh == 0:   # 站点忽略 page 参数，别再空转
            break
        page += 1
    if page > max_pages:
        failed.append(_failure(
            src["school"], "列表", src["base"],
            ValueError(f"达到页数上限 {max_pages}，cutoff {cutoff} 内公告可能未抓全"),
        ))
        print(f"    [WARNING] {src['school']} 翻到页数上限 {max_pages}，"
              f"cutoff {cutoff} 可能早于平台可翻页范围，窗口内早期公告未抓全")
    return [x for x in items if (not x["date"]) or x["date"] >= cutoff]


# ---------------------------------------------------------------- 才立方：详情


def split_majors(raw):
    out = []
    for seg in re.split(r"[、,，;；/|]", raw or ""):
        name = seg.strip()
        if name and name not in out:
            out.append(name)
    return out


def parse_cailifang_jobs(html, page_url):
    """解析详情页 <h5>职位列表</h5> 后的服务端表格（与宣讲会详情同一套结构）。"""
    m = re.search(r"<h5>\s*职位列表\s*</h5>", html)
    if not m:
        return []
    segment = html[m.end():]
    end = segment.find("</table>")
    table = segment[:end] if end > 0 else segment[:20000]

    out = []
    for row in re.findall(r"<tr>([\s\S]*?)</tr>", table):
        tds = re.findall(r"<td>([\s\S]*?)</td>", row)
        if len(tds) < 3:
            continue
        info, majors_td = tds[1], tds[2]
        # 省平台子站会输出完整 https://.../<子站>/job/view 地址，其他站用
        # 根相对 /job/view；统一按包含 /job/view/id/<数字> 的链接识别。
        link = re.search(r'<a[^>]+href="([^"]*/job/view/id/(\d+)[^"]*)"[^>]*>([\s\S]*?)</a>', info)
        if not link:
            continue
        raw_href, job_id = link.group(1), link.group(2)
        a_tag = re.search(r'<a[^>]+href="%s"[^>]*>' % re.escape(raw_href), info)
        title = ""
        if a_tag:
            t = re.search(r'title="([^"]*)"', a_tag.group(0))
            if t:
                title = unescape(t.group(1)).strip()
        if not title:
            title = plain(link.group(3)).strip()
        if not title:
            continue
        lis = [plain(x) for x in re.findall(r"<li[^>]*>([\s\S]*?)</li>", info)]
        lis = [x for x in lis if x]
        majors = []
        for x in re.findall(r'<div title="([^"]+)"><span>', majors_td):
            majors.extend(split_majors(unescape(x)))
        if not majors:
            majors = split_majors(plain(majors_td))
        out.append({
            "title": title,
            "salary": lis[0] if len(lis) > 0 else "",
            "city": lis[1] if len(lis) > 1 else "",
            "degree": lis[3] if len(lis) > 3 else "",
            "majors": majors,
            "headcount": "",
            "descript": "",
            "require": "",
            "keywords": lis[2] if len(lis) > 2 else "",
            "welfare": "",
            "publish_id": job_id,
            "job_url": urllib.parse.urljoin(page_url, unescape(raw_href)),
        })
    return out


def parse_csu_jobs(html, page_url):
    """中南大学旧版详情：`ul#vTab1` 下的 `table.standmap`，7 列。

    表头：职位编号 / 职位名称 / 需求专业 / 需求人数 / 工作性质 / 薪资 / 操作。
    与新版才立方 `<h5>职位列表</h5>` 的 3 列结构不同，必须单独解析；
    只匹配 `id=vTab1` 或 `class=standmap`，不会误伤新版页面。
    """
    m = re.search(r'id=["\']vTab1["\']', html) \
        or re.search(r'class=["\'][^"\']*standmap', html)
    if not m:
        return []
    segment = html[m.end():]
    end = segment.find("</table>")
    table = segment[:end] if end > 0 else segment[:30000]

    origin = origin_of(page_url)
    out = []
    for row in re.findall(r"<tr[^>]*>([\s\S]*?)</tr>", table):
        tds = re.findall(r"<td[^>]*>([\s\S]*?)</td>", row)
        if len(tds) < 7:
            continue   # 表头/空行
        link = re.search(
            r'<a[^>]+href="(/job/view/id/(\d+)[^"]*)"[^>]*>([\s\S]*?)</a>',
            tds[1],
        )
        if not link:
            continue
        path, job_id = link.group(1), link.group(2)
        a_tag = re.search(r'<a[^>]+href="%s"[^>]*>' % re.escape(path), tds[1])
        title = ""
        if a_tag:
            t = re.search(r'title="([^"]*)"', a_tag.group(0))
            if t:
                title = unescape(t.group(1)).strip()
        if not title:
            title = plain(link.group(3)).strip()
        if not title:
            continue
        raw_majors = plain(tds[2]).strip()
        majors = [] if raw_majors in ("不限专业", "专业不限", "不限") \
            else split_majors(raw_majors)
        out.append({
            "title": title,
            "salary": plain(tds[5]),
            "city": "",
            "degree": "",              # 旧表没有学历列，交给 refine_jobs 从正文补
            "majors": majors,
            "headcount": plain(tds[3]),
            "descript": "",
            "require": "",
            "keywords": plain(tds[4]),  # 工作性质：全职/实习
            "welfare": "",
            "publish_id": job_id,
            "job_url": origin + path,
        })
    return out


def parse_cailifang_detail(html, url):
    title = ""
    m = re.search(r'class="title-message">\s*<h5>([\s\S]*?)</h5>', html)
    if m:
        title = plain(m.group(1)).strip()
    if not title:
        m = re.search(r"<h5>([\s\S]*?)</h5>", html)
        title = plain(m.group(1)).strip() if m else ""
    if not title:
        # 旧版详情（中南大学）标题是 h1
        m = re.search(r"<h1>([\s\S]*?)</h1>", html)
        title = plain(m.group(1)).strip() if m else ""

    company = ""
    m = re.search(r'<a[^>]+class="name text-primary"[^>]*>([\s\S]*?)</a>', html)
    if m:
        company = plain(m.group(1)).strip()
    if not company:
        m = re.search(r"<dt>\s*<a[^>]*>([\s\S]*?)</a>\s*</dt>", html)
        if m:
            company = plain(m.group(1)).strip()

    expired = re.search(r"过期时间：([\d\-]+)", html)
    publish = re.search(r"发布时间：([\d\-]+(?: \d\d:\d\d)?)", html) \
        or re.search(r"发布日期：\s*<span>([\d\-]+(?: \d\d:\d\d)?)</span>", html)
    views = re.search(r"浏览次数：([\d,]+)", html) or re.search(r"浏览：([\d,]+)次", html)

    # 公告正文同样在 section#content 的压缩块里，解码后才是正文 HTML；
    # 没有压缩块说明这页本来就没正文，不要拿整页充数。
    decoded = cailifang_content(html)
    # 公告正文大多在 section#content 的压缩块里；没有压缩块的站点（如南华
    # 部分页面）正文是普通 HTML，不能因为“没解压”就当没有正文。
    decoded = cailifang_content(html)
    content_html = decoded if decoded != html else content_container(html)
    body = plain(content_html).strip()[:6000] if content_html else ""

    jobs = parse_cailifang_jobs(html, url)
    if not jobs:
        # 中南大学等旧版详情：职位表是 ul#vTab1 下的 7 列 standmap
        jobs = parse_csu_jobs(html, url)
    if not jobs and body:
        # 没有职位表：整篇公告当作一条岗位记录，正文进 descript，至少能搜、能投
        jobs = [{
            "title": title or "招聘公告",
            "salary": "", "city": "", "degree": "",
            "majors": [], "headcount": "",
            "descript": body[:4000], "require": "",
            "keywords": "公告", "welfare": "",
            "publish_id": "", "job_url": "",
        }]

    pv = publish.group(1) if publish else ""
    d = {
        "company": company,
        "title": title,
        "date": pv[:10],
        "time": pv[11:16] if len(pv) > 10 else "",
        "expired": expired.group(1) if expired else "",
        "views": views.group(1).replace(",", "") if views else "",
        "url": url,
        "body": body,
        "jobs": jobs,
    }
    d, stats, errs = enrich_doc_detail(
        d, html, url, content_html=content_html,
        fetch_bytes=fetch_bytes, cache_dir=DOC_CACHE_DIR)
    d["_doc"] = stats
    if errs:
        d["_doc_errors"] = errs
    return d


# ---------------------------------------------------------------- 华科

HUST_H4 = re.compile(r'<h4><a href="(/zpinfo\d/\d+\.htm)">([\s\S]*?)</a>[\s\S]{0,20}?<time>\[([\d\-]+)\]</time>')
HUST_ITEM = re.compile(
    r'<a href="(/zpinfo\d/\d+\.htm)"[^>]*>([\s\S]{0,120}?)</a>[\s\S]{0,80}?'
    r'(?:<time>|<span class="n2">)[^\d]{0,3}(20\d\d-\d\d-\d\d)')


def parse_hust_list(html, base):
    items, seen = [], set()
    for path, title, dt in HUST_H4.findall(html):
        if path in seen:
            continue
        seen.add(path)
        items.append({"url": base + path, "title": plain(title).strip(), "date": dt})
    for path, title, dt in HUST_ITEM.findall(html):
        if path in seen:
            continue
        seen.add(path)
        items.append({"url": base + path, "title": plain(title).strip(), "date": dt})
    return items


FIELD_KEYS = {
    "company": ("招聘单位", "单位名称", "用人单位", "企业名称", "公司名称"),
    "city": ("工作地点", "工作城市", "工作地区"),
    "title": ("岗位", "岗位名称", "需求岗位", "职位", "职位名称", "招聘岗位"),
    "majors": ("需求专业", "专业要求", "专业"),
    "headcount": ("需求人数", "招聘人数", "人数", "招聘数量"),
    "degree": ("学历",),
    "salary": ("薪资", "待遇", "薪酬", "工资"),
}


def _pick(header, keys):
    for i, h in enumerate(header):
        for k in keys:
            if k in h:
                return i
    return -1


def _count(cols, cs):
    """这一行里有多少个"有用"字段有值（用来判断表是不是岗位表、哪张表更完整）。"""
    n = 0
    for f in ("majors", "degree", "headcount", "city", "company"):
        i = cols[f]
        if 0 <= i < len(cs) and cs[i].strip():
            n += 1
    return n


def hust_table_jobs(body_html):
    """把正文里的岗位表抽成 jobs。

    公告里的表格有好几种：岗位介绍（招聘单位/工作地点/岗位/需求专业）、
    需求岗位表（需求岗位/人数/学历/专业）、薪酬表（岗位类别/本科月薪/…）、
    福利表。只收"岗位 + 至少一个招聘条件"的表，同一岗位多表命中时留字段更全的那条。
    """
    found = {}
    for tm in re.finditer(r"<table[^>]*>([\s\S]*?)</table>", body_html):
        rows = re.findall(r"<tr[^>]*>([\s\S]*?)</tr>", tm.group(1))
        if len(rows) < 2:
            continue

        def cells(row):
            return [plain(c) for c in re.findall(r"<t[dh][^>]*>([\s\S]*?)</t[dh]>", row)]

        header = cells(rows[0])
        cols = {f: _pick(header, keys) for f, keys in FIELD_KEYS.items()}
        if cols["title"] < 0:
            continue
        data = []
        for row in rows[1:]:
            cs = cells(row)
            if len(cs) < 2:
                continue
            ti = cols["title"]
            title = cs[ti].strip() if 0 <= ti < len(cs) else ""
            if not title:
                continue
            job = {
                "title": title,
                "salary": "", "city": "", "degree": "", "majors": [], "headcount": "",
                "descript": "", "require": "", "keywords": "", "welfare": "",
                "publish_id": "", "job_url": "",
                "_company": "", "_full": _count(cols, cs),
            }
            for f in ("salary", "city", "degree", "majors", "headcount", "_company"):
                key = "company" if f == "_company" else f
                i = cols[key]
                if 0 <= i < len(cs):
                    val = cs[i].strip()
                    job[f] = split_majors(val) if f == "majors" else val
            data.append(job)
        if data and any(j["_full"] >= 1 for j in data):
            for j in data:
                old = found.get(j["title"])
                if old is None or j["_full"] > old["_full"]:
                    found[j["title"]] = j
    return list(found.values())


def parse_hust_detail(html, url):
    title = ""
    m = re.search(r'<h4 class="tit">([\s\S]*?)</h4>', html)
    if m:
        title = plain(m.group(1)).strip()
    publish = re.search(r"发布时间：([\d\-]+)", html)

    body_html = ""
    m = re.search(r'<div id="vsb_content[^"]*">', html)
    article = div_slice(html, m.start()) if m else ""
    if article:
        t = re.search(r'<div class="txt">', article)
        body_html = div_slice(article, t.start()) if t else article
    if not body_html:
        t = re.search(r'<div class="txt">', html)
        body_html = div_slice(html, t.start()) if t else ""
    body = plain(body_html).strip()

    jobs = hust_table_jobs(body_html)
    if not jobs and article:
        # 有的公告把岗位表放在 div.txt 外面、正文容器里面
        jobs = hust_table_jobs(article)
    company = ""
    if jobs:
        names = [j.pop("_company", "") for j in jobs]
        for j in jobs:
            j.pop("_full", 0)
        company = "、".join([n for n in dict.fromkeys(names) if n])
    if not jobs:
        # 没有岗位表：整篇公告当一个"岗位"，正文进 descript，至少能检索、能投
        jobs = [{
            "title": title or "招聘公告",
            "salary": "", "city": "", "degree": "",
            "majors": [], "headcount": "",
            "descript": body[:4000], "require": "",
            "keywords": "公告", "welfare": "",
            "publish_id": "", "job_url": "",
        }]
    d = {
        "company": company,
        "title": title,
        "date": publish.group(1) if publish else "",
        "time": "",
        "expired": "",
        "views": "",
        "url": url,
        "body": body,
        "jobs": jobs,
    }
    d, stats, errs = enrich_doc_detail(
        d, html, url, content_html=body_html or article,
        fetch_bytes=fetch_bytes, cache_dir=DOC_CACHE_DIR)
    d["_doc"] = stats
    if errs:
        d["_doc_errors"] = errs
    return d


def crawl_hust(src, cutoff, max_pages, failed=None):
    failed = failed if failed is not None else []
    base = src["base"].rstrip("/")
    out = []
    for spec in src["lists"]:
        print(f"    [{spec['name']}]")
        page, url = 1, base + spec["url"]
        while url and page <= max_pages:
            try:
                html = fetch(url, retry_404=True)
            except Exception as exc:  # noqa: BLE001
                failed.append(_failure(src["school"], "列表", url, exc))
                if page == 1:
                    print(f"    × 第1页失败 {type(exc).__name__}: {exc}")
                    break
                print(f"    [WARNING] 「{spec['name']}」第{page}页失败 "
                      f"{type(exc).__name__}: {exc}；保留已抓 {len(out)} 条，按末页处理")
                break
            items = parse_hust_list(html, base)
            if not items:
                if page == 1:
                    hint = _page_hint(html)
                    print(f"      ! 解不出条目：{url}（{hint}）")
                    failed.append(_failure(src["school"], "列表", url,
                                           ValueError(f"列表解析为空（{hint}）")))
                break
            keep = [it for it in items if it["date"] >= cutoff]
            out.extend(keep)
            oldest = min((x["date"] for x in items if x["date"]), default="")
            print(f"      第{page}页 {len(items)} 条，保留 {len(keep)}")
            if oldest and oldest < cutoff:
                break
            if "{n}" not in spec["page"]:
                break
            page += 1
            url = base + spec["page"].format(n=page)
        if "{n}" in spec["page"] and page > max_pages:
            failed.append(_failure(
                src["school"], "列表", base + spec["page"].format(n=max_pages),
                ValueError(f"{spec['name']}达到页数上限 {max_pages}，cutoff {cutoff} 内公告可能未抓全"),
            ))
            print(f"      [WARNING] {src['school']}「{spec['name']}」翻到页数上限 {max_pages}，"
                  f"cutoff {cutoff} 可能早于平台可翻页范围")
    uniq, seen = [], set()
    for it in out:
        if it["url"] in seen:
            continue
        seen.add(it["url"])
        uniq.append(it)
    return uniq


# ---------------------------------------------------------------- 调度


# ---------------------------------------------------------------- 武汉大学

WHU_TOKEN = "111"   # 前端 init.js 里 window._config.token 的默认游客值


def whu_api(src, path, form, retry_404=False, quick_404=False):
    referer = src["base"] + "/frontpage/whu/html/recruitmentinfoList.html"
    return post_json(src["base"] + path, form, token=WHU_TOKEN, referer=referer,
                     retry_404=retry_404, quick_404=quick_404)


def crawl_whu(src, cutoff, max_pages, failed=None):
    failed = failed if failed is not None else []
    out, seen = [], set()
    for t in src["types"]:
        print(f"    [{t['name']}]")
        page = 1
        while page <= max_pages:
            try:
                obj = whu_api(src, "/f/recruitmentinfo/ajax_frontRecruitinfo", {
                    "pageNo": page, "pageSize": 20, "positionType": t["type"],
                    "city": "", "title": "", "corporationNature": "",
                    "corporationinfo.industry": "",
                }, retry_404=True).get("object") or {}
            except Exception as exc:  # noqa: BLE001
                if page == 1:
                    failed.append(_failure(src["school"], "列表", src["base"], exc))
                    print(f"    × 第1页失败 {type(exc).__name__}: {exc}")
                    break
                failed.append(_failure(
                    src["school"], "列表",
                    f'{src["base"]}/f/recruitmentinfo/ajax_frontRecruitinfo'
                    f'?pageNo={page}&positionType={t["type"]}', exc,
                ))
                print(f"    [WARNING] 「{t['name']}」第{page}页失败 "
                      f"{type(exc).__name__}: {exc}；保留已抓 {len(out)} 条，按末页处理")
                break
            rows = obj.get("list") or []
            if not rows:
                if page == 1:
                    failed.append(_failure(src["school"], "列表", src["base"], ValueError("列表解析为空（接口未返回数据）")))
                break
            fresh, newest = 0, ""
            for r in rows:
                d = (r.get("startTime") or "")[:10]
                newest = max(newest, d)
                if (d and d < cutoff) or r.get("id") in seen:
                    continue
                seen.add(r["id"])
                out.append({
                    "id": r["id"],
                    "title": r.get("title") or "",
                    "date": d,
                    "company": r.get("corporationName") or "",
                    "type": t["type"],
                    "url": f'{src["base"]}/f/recruitmentinfo/show?recruitmentId={r["id"]}',
                })
                fresh += 1
            print(f"      第{page}页 {len(rows)} 条，收 {fresh}（累计 {len(out)}），最新 {newest}")
            if newest and newest < cutoff:
                break
            if page >= (obj.get("totalPage") or 1):
                break
            page += 1
        if page > max_pages:
            failed.append(_failure(
                src["school"], "列表", src["base"],
                ValueError(f"{t['name']}达到页数上限 {max_pages}，cutoff {cutoff} 内公告可能未抓全"),
            ))
            print(f"      [WARNING] {src['school']}「{t['name']}」翻到页数上限 {max_pages}，"
                  f"cutoff {cutoff} 可能早于平台可翻页范围")
    return out


def parse_whu_detail(src, it):
    info = (whu_api(src, "/f/recruitmentinfo/ajax_show",
                    {"recruitmentId": it["id"]},
                    retry_404=True, quick_404=True).get("object") or {}).get("recruitmentinfo") or {}
    body = plain(info.get("content") or "")[:6000]
    jobs = []
    for p in info.get("recruitmentPositionList") or []:
        majors = (p.get("majorName") or "").strip()
        jobs.append({
            "title": (p.get("positionName") or "").strip() or it["title"],
            "salary": (p.get("salaryMonth") or "").strip(),
            "city": (p.get("cityName") or "").strip(),
            "degree": (p.get("studentType") or "").strip(),
            "majors": [] if majors in ("", "不限专业", "-1") else split_majors(majors),
            "headcount": (p.get("demandNumber") or "").strip(),
            "descript": plain(p.get("positionDescription") or "")[:2000],
            "require": "",
            "keywords": "实习" if it["type"] == 2 else "",
            "welfare": "",
            "publish_id": p.get("id") or "",
            "job_url": it["url"],
        })
    if not jobs:
        jobs = [{
            "title": it["title"] or "招聘公告",
            "salary": "", "city": "", "degree": "",
            "majors": [], "headcount": "",
            "descript": body[:4000], "require": "",
            "keywords": "公告", "welfare": "",
            "publish_id": "", "job_url": "",
        }]
    d = {
        "company": it["company"],
        "title": it["title"],
        "date": it["date"],
        "time": "",
        "expired": "",
        "views": "",
        "url": it["url"],
        "body": body,
        "jobs": jobs,
    }
    d, stats, errs = enrich_doc_detail(
        d, info.get("content") or "", it["url"], content_html=info.get("content") or "",
        fetch_bytes=fetch_bytes, cache_dir=DOC_CACHE_DIR)
    d["_doc"] = stats
    if errs:
        d["_doc_errors"] = errs
    return d


def _failure(school: str, stage: str, target: str, exc: Exception) -> dict:
    """失败清单条目：学校 / 阶段（列表、详情）/ 目标 URL / 错误 / 时间。"""
    return {
        "school": school,
        "stage": stage,
        "target": target,
        "error": f"{type(exc).__name__}: {exc}",
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def crawl_school(src, cutoff, max_pages, failed=None):
    failed = failed if failed is not None else []
    t0 = time.time()
    print(f"  {src['school']}（{src['kind']}）")
    try:
        if src["kind"] == "cailifang":
            listing = crawl_cailifang(src, cutoff, max_pages, failed)
        elif src["kind"] == "hust":
            listing = crawl_hust(src, cutoff, max_pages, failed)
        elif src["kind"] == "whu":
            listing = crawl_whu(src, cutoff, max_pages, failed)
        elif src["kind"] == "bysjy":
            # 列表接口每条就是一条岗位；再补公开详情页的岗位职责和要求。
            rows = crawl_bysjy(src, cutoff, max_pages, failed)
            for r in rows:
                r["school"] = src["school"]
            rows = enrich_bysjy_details(src, rows, failed)
            print(f"    岗位 {len(rows)} 条，用时 {time.time() - t0:.0f}s")
            return rows
        else:
            raise ValueError(f"未知 kind: {src['kind']}")
    except Exception as exc:  # noqa: BLE001
        failed.append(_failure(src["school"], "列表", src["base"], exc))
        print(f"    × 列表失败 {type(exc).__name__}: {exc}")
        return []

    print(f"    公告 {len(listing)} 条，抓详情…")
    results = []
    empty_details = []
    detail_failures = []
    login_walls = []
    placeholders = []
    doc_errors = []

    def one(it):
        html = ""
        try:
            if src["kind"] == "whu":
                d = parse_whu_detail(src, it)   # 详情也是 POST 接口，不走 fetch
            else:
                html = fetch(it["url"], retry_404=True, quick_404=True)
                if src["kind"] == "cailifang":
                    d = parse_cailifang_detail(html, it["url"])
                else:
                    d = parse_hust_detail(html, it["url"])
        except Exception as exc:  # noqa: BLE001
            detail_failures.append((it["url"], exc))
            print(f"      × {it['url']} {type(exc).__name__}")
            # 详情暂时失败不能连列表中已经拿到的新公告一起丢掉；保留可展示的
            # 标题/日期/原文链接，正文和岗位留空，并由 failed.json 明确标记待重试。
            return {
                "school": src["school"],
                "company": it.get("company") or "",
                "title": it.get("title") or "",
                "date": it.get("date") or "",
                "time": "",
                "expired": "",
                "views": "",
                "url": it["url"],
                "body": "",
                "jobs": [],
            }
        d["school"] = src["school"]
        d["title"] = d["title"] or it["title"]
        d["date"] = d["date"] or it["date"]
        d["jobs"] = refine_jobs(d["jobs"], d["body"])
        # 登录墙/维护页不是“解析为空”，单独记账，避免把账号问题当成爬虫缺陷。
        st = d.get("_doc") or {}
        if st.get("login"):
            login_walls.append(it["url"])
        if st.get("placeholder"):
            placeholders.append(it["url"])
        if d.get("_doc_errors"):
            doc_errors.append((it["url"], d["_doc_errors"]))
        # 空正文+空岗位可能是海报图公告（README 已说明），不算失败；
        # 只有页面明确有「职位列表 / 投递简历」却解析为空，才是解析失败。
        if (not (d.get("body") or "").strip() and not d["jobs"]
                and "职位列表" in html and "投递简历" in html):
            empty_details.append(it["url"])
        return d

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for r in pool.map(one, listing):
            if r:
                results.append(r)

    doc_total = {"pdf": 0, "pdf_jobs": 0, "pdf_chars": 0, "image": 0, "image_chars": 0}
    for r in results:
        st = r.pop("_doc", None) or {}
        r.pop("_doc_errors", None)
        for k in doc_total:
            doc_total[k] += int(st.get(k) or 0)
    if any(doc_total.values()):
        print(f"    [附件] PDF {doc_total['pdf']} 个（补正文 {doc_total['pdf_chars']} 字、"
              f"岗位 {doc_total['pdf_jobs']} 个）、图片 {doc_total['image']} 张"
              f"（补正文 {doc_total['image_chars']} 字）")

    if login_walls:
        failed.append(_failure(
            src["school"], "详情", login_walls[0],
            ValueError(f"登录墙 {len(login_walls)} 条（返回统一身份认证/学生登录页，"
                       f"需账号才能读正文；示例 {login_walls[0]}）"),
        ))
        print(f"    [警告] 登录墙 {len(login_walls)} 条（需账号，正文/岗位未解析）")

    if placeholders:
        failed.append(_failure(
            src["school"], "详情", placeholders[0],
            ValueError(f"页面维护 {len(placeholders)} 条（版块升级/请稍后，"
                       f"站点恢复后重抓；示例 {placeholders[0]}）"),
        ))
        print(f"    [警告] 页面维护 {len(placeholders)} 条（站点暂时不可用）")

    if doc_errors:
        sample_url, sample_errs = doc_errors[0]
        failed.append(_failure(
            src["school"], "附件", sample_url,
            ValueError(f"附件解析失败 {len(doc_errors)} 条；示例 {sample_url}：{sample_errs[0]}"),
        ))
        print(f"    [警告] 附件解析失败 {len(doc_errors)} 条（已聚合记入 failed.json）")

    if detail_failures:
        sample_url, sample_exc = detail_failures[0]
        kinds = "、".join(sorted({type(e).__name__ for _, e in detail_failures}))
        failed.append(_failure(
            src["school"], "详情", sample_url,
            ValueError(f"详情失败 {len(detail_failures)} 条（{kinds}；示例 {sample_url}；"
                       f"公告已保留，岗位未解析）"),
        ))
        print(f"    [警告] 详情失败 {len(detail_failures)} 条（已聚合记入 failed.json）")

    if empty_details:
        failed.append(_failure(
            src["school"], "详情", empty_details[0],
            ValueError(f"详情解析为空 {len(empty_details)} 条（无正文、无岗位，疑似页面改版；"
                       f"示例 {empty_details[0]}）"),
        ))
        print(f"    [警告] 详情解析为空 {len(empty_details)} 条（已记入 failed.json）")

    print(f"    完成：公告 {len(results)}，岗位 {sum(len(r['jobs']) for r in results)}，"
          f"{time.time() - t0:.0f}s")
    return results


# ---------------------------------------------------------------- 正文补学历/专业

DEGREE_WORDS = ("博士研究生", "博士", "硕士研究生", "硕士", "研究生", "本科", "大专", "专科")
# 城市名被表头错位写进 majors 时用来剔除
_CITY_WORDS = {
    "北京", "上海", "天津", "重庆", "广州", "深圳", "杭州", "南京", "武汉", "成都",
    "西安", "长沙", "郑州", "合肥", "济南", "青岛", "苏州", "无锡", "宁波", "厦门",
    "福州", "南昌", "昆明", "贵阳", "南宁", "海口", "太原", "石家庄", "沈阳", "大连",
    "长春", "哈尔滨", "兰州", "银川", "西宁", "乌鲁木齐", "拉萨", "呼和浩特",
    "佛山", "东莞", "珠海", "中山", "惠州", "汕头", "全国",
}
KV = {
    "name": re.compile(r"(?:职位名称|岗位名称|招聘职位|招聘岗位|岗位名称及要求)[\s】」』]*[:：]"),
    "salary": re.compile(r"(?:薪资范围|薪资待遇|薪酬待遇|薪资|月薪|年薪)[\s】」』]*[:：]\s*([^\n]{1,40})"),
    "city": re.compile(r"(?:工作地点|工作城市|办公地点|工作地址)[\s】」』]*[:：]\s*([^\n]{1,30})"),
    "degree": re.compile(r"(?:学历要求|学历|学位要求)[\s】」』]*[:：]\s*([^\n]{1,60})"),
    "major": re.compile(r"(?:专业要求|需求专业|所学专业|专业背景|相关专业)[\s】」』]*[:：]\s*([^\n]{1,120})"),
    "major2": re.compile(r"(?:招聘|需求|所学)?专业[\s】」』]*[:：]\s*([^\n]{1,120})"),
    "num": re.compile(r"(?:招聘人数|需求人数|人数)[\s】」』]*[:：]\s*(\d{1,4})"),
}


def _degrees(text):
    """只认带学历语境的词：学历要求那一行，或『XX及以上』前后 12 字。"""
    out = []
    for m in re.finditer("|".join(DEGREE_WORDS), text or ""):
        ctx = text[max(0, m.start() - 12):m.end() + 12]
        if re.search(r"学历|学位|及以上|全日制|应届", ctx):
            word = m.group(0)
            if word not in out:
                out.append(word)
    return "、".join(out[:4])


def _majors(raw):
    raw = re.sub(r"^(不限|若干)\s*", "", raw or "").strip(" ：:；;，,")
    if not raw or raw.startswith("不限"):
        return []
    out = split_majors(raw)
    return [x for x in out if x and not re.search(r"^(等|其他|以上)$", x)][:12]


def _majors_from_line(line):
    """学历要求那一行常常写的是"人力资源、心理学…统招本科及以上"：截掉学历词后的部分当专业。"""
    line = line or ""
    cut = len(line)
    for w in DEGREE_WORDS:
        i = line.find(w)
        if i > 0:
            cut = min(cut, i)
    head = re.split(r"[。；;]", line[:cut])[0]
    out = []
    for seg in re.split(r"[、,，/]", head):
        seg = re.sub(r"[（(].*?[）)]", "", seg).strip()
        if 2 <= len(seg) <= 14 and not re.search(r"院校|档|优先|不限|相关|以上|或", seg):
            if seg not in out:
                out.append(seg)
    return out[:8]


def body_jobs(body):
    """从纯文本正文里切『职位名称：…』块，抽出岗位。

    返回 [] 表示正文不是键值式岗位清单（那种只能整篇当一条记录）。
    """
    body = body or ""
    marks = list(KV["name"].finditer(body))
    if not marks:
        return []
    rows = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else min(len(body), m.end() + 1500)
        block = body[m.end():end].strip(" ：:　\n")
        name = block.split("\n")[0].strip(" ：:　")[:40]
        if not name:
            continue
        salary = KV["salary"].search(block)
        city = KV["city"].search(block)
        degree = KV["degree"].search(block)
        major = KV["major"].search(block)
        num = KV["num"].search(block)
        deg_line = degree.group(1).strip() if degree else ""
        deg = _degrees(deg_line) or _degrees(block)
        rows.append({
            "title": name,
            "salary": (salary.group(1).strip() if salary else ""),
            "city": (city.group(1).strip() if city else ""),
            "degree": deg,
            "majors": _majors(major.group(1)) if major else _majors_from_line(deg_line),
            "headcount": (num.group(1) if num else ""),
            "descript": block[:1200],
            "require": "",
            "keywords": "公告",
            "welfare": "",
            "publish_id": "",
            "job_url": "",
        })
    return rows


def _kv_score(j):
    return sum(1 for k in ("salary", "city", "degree", "headcount") if (j.get(k) or "").strip()) \
        + (1 if j.get("majors") else 0)


def refine_jobs(jobs, body):
    """给缺学历/专业的岗位补字段；正文是键值式清单的，直接拆成多个岗位。"""
    body = body or ""
    kv = body_jobs(body)
    # PDF 岗位表已经是结构化记录时，不要再用正文正则拆一遍：版面文字会把
    # 表头/公司行也当成岗位，反而多出占位条目。只有列表解析本身没给出
    # 足够字段时，才让正文键值清单接管。
    structured = (len(jobs) >= 2
                  and sum(1 for j in jobs
                          if (j.get("degree") or "").strip()
                          or (j.get("majors") or [])
                          or (j.get("headcount") or "").strip())
                  >= max(2, len(jobs) // 2))
    # 只有"至少两个块、且块里普遍带了字段"才当成岗位清单拆分；
    # 否则正文只是叙述里出现了"职位名称：…"，拆出来全是空字段，纯添噪声。
    if (kv and len(kv) >= 2 and not structured
            and sum(_kv_score(k) for k in kv) >= max(2, len(kv))):
        return kv
    if not jobs:
        return []          # 正文是图片、本来就没有岗位的，别凭空造一条空岗位
    jobs = jobs
    if kv and len(jobs) == 1:
        # 只切出一个块时不要整条替换（块可能只是正文里一句"职位名称：1、研发类"），
        # 把块里的字段补到原记录上，占位标题（keywords=公告）才换成真岗位名
        k, j = kv[0], jobs[0]
        if j.get("keywords") == "公告" and k.get("title"):
            j["title"] = k["title"]
        for f in ("salary", "city", "degree", "headcount", "descript"):
            if not (j.get(f) or "").strip() and (k.get(f) or "").strip():
                j[f] = k[f]
        if not (j.get("majors") or []) and k.get("majors"):
            j["majors"] = k["majors"]
    out = []
    for j in jobs:
        if not (j.get("degree") or "").strip():
            m = KV["degree"].search(body)
            j["degree"] = _degrees((m.group(1) if m else "") + " " + body)
        if not (j.get("majors") or []):
            m = KV["major"].search(body) or KV["major2"].search(body)
            if m:
                j["majors"] = _majors(m.group(1))
            else:
                m = KV["degree"].search(body)
                if m:
                    j["majors"] = _majors_from_line(m.group(1))
        if not (j.get("salary") or "").strip():
            m = KV["salary"].search(body)
            if m:
                j["salary"] = m.group(1).strip()
            else:
                # 叙述式公告：『薪酬』小标题下写“本科5500元/月，硕士6500元/月”
                j["salary"] = extract_salary(body)
        if not (j.get("city") or "").strip():
            m = KV["city"].search(body)
            if m:
                j["city"] = m.group(1).strip()
        # 表头错位时“工作地点/城市”列会串进专业，城市名不是专业，直接剔掉
        majors = j.get("majors") or []
        if majors:
            kept = [m for m in majors if m not in _CITY_WORDS and not re.fullmatch(r"[\u4e00-\u9fa5]{2,4}市", m)]
            if len(kept) != len(majors):
                j["majors"] = kept
        out.append(j)
    return out


# ---------------------------------------------------------------- 云就业（bysjy）

BYSJY_COMMON = {
    "type_id": -1, "k": "", "is_practice": 0, "about_major": "", "job_category": "",
    "city_name": "全部", "degree_require": "", "salary_min": "", "salary_max": "",
    "industry": "", "property": "", "scale": "",
}


def crawl_bysjy(src, cutoff, max_pages, failed=None):
    """云就业岗位列表：GET /module/getjobs，按发布日倒序，条数用 count=100 压请求数。

    接口参数取自站点自己的 /js/page_v2/jobs.js（buildParams + fetchList 两段式请求），
    匿名可读，不需要登录。返回的每条就是一个岗位，字段直接给全（学历/专业/薪资/城市/人数）。
    """
    failed = failed if failed is not None else []
    base = src["base"].rstrip("/")
    out, page = [], 1
    raw_count, last_newest = 0, ""
    while page <= max_pages:
        q = urllib.parse.urlencode({**BYSJY_COMMON, "start_page": 1, "start": page, "count": 100})
        page_url = base + "/module/getjobs?" + q
        try:
            rows = get_json(page_url, referer=base + "/module/jobs",
                            retry_404=True)
        except Exception as exc:  # noqa: BLE001
            if page == 1:
                failed.append(_failure(src["school"], "列表", base, exc))
                print(f"    × 第1页失败 {type(exc).__name__}: {exc}")
                return out
            failed.append(_failure(src["school"], "列表", page_url, exc))
            print(f"    [WARNING] 第{page}页失败 {type(exc).__name__}: {exc}；"
                  f"保留已抓 {len(out)} 条，按末页处理")
            break
        if isinstance(rows, dict):
            rows = rows.get("data") or []
        if not rows:
            # 已验证匿名接口在深分页后直接返回空，而不是错误码。只有已积累至少
            # 500 条原始记录、且最后一条仍在窗口内时才记疑似平台截断，避免把
            # 普通小站点或正常翻到 cutoff 的末页误报为失败。
            if page > 1 and raw_count >= 500 and last_newest and last_newest >= cutoff:
                failed.append(_failure(
                    src["school"], "列表", page_url,
                    ValueError(f"平台匿名分页在第 {page} 页返回空，已取得原始 {raw_count} 条；"
                               f"最后日期 {last_newest} 仍在 cutoff {cutoff} 内，岗位可能未抓全"),
                ))
                print(f"    [WARNING] 第{page}页为空但最后日期 {last_newest} 仍在窗口内；"
                      "疑似平台匿名分页截断，已记录，未当作正常抓完")
            break
        newest = max((r.get("publish_time") or "") for r in rows)
        raw_count += len(rows)
        last_newest = newest
        fresh = 0
        for r in rows:
            d = (r.get("publish_time") or "")[:10]
            if not d or d < cutoff:
                continue
            fresh += 1
            out.append(bysjy_record(base, r))
        print(f"    第{page}页 {len(rows)} 条，收 {fresh}（累计 {len(out)}），最新 {newest}")
        if newest and newest < cutoff:
            break
        page += 1
    if page > max_pages:
        failed.append(_failure(
            src["school"], "列表", base,
            ValueError(f"达到页数上限 {max_pages}，cutoff {cutoff} 内岗位可能未抓全"),
        ))
        print(f"    [WARNING] {src['school']} 翻到页数上限 {max_pages}，"
              f"cutoff {cutoff} 可能早于平台可翻页范围，窗口内早期岗位未抓全")
    return out


def bysjy_record(base, r):
    majors = (r.get("about_major") or "").strip()
    name = (r.get("job_name") or "").strip() or "岗位"
    company = (r.get("company_name") or "").strip()
    return {
        "company": company,
        "title": f"{company}｜{name}" if company else name,
        "date": (r.get("publish_time") or "")[:10],
        "time": "",
        "expired": (r.get("end_time") or "")[:10],
        "views": "",
        "url": f"{base}/detail/job?id={r.get('publish_id')}",
        "body": "",
        "jobs": [{
            "title": name,
            "salary": (r.get("salary") or "").strip(),
            "city": (r.get("city_name") or "").strip(),
            "degree": (r.get("degree_require") or "").strip(),
            "majors": [] if majors.startswith("不限") else split_majors(majors),
            "headcount": str(r.get("job_number") or "").strip(),
            "descript": "",
            "require": "",
            "keywords": "实习" if str(r.get("is_practice")) == "1" else "",
            "welfare": " ".join(x for x in ((r.get("welfare") or ""), (r.get("keywords") or "")) if x).strip(),
            "publish_id": str(r.get("publish_id") or ""),
            "job_url": f"{base}/detail/job?id={r.get('publish_id')}",
        }],
    }


def enrich_bysjy_details(src, rows, failed):
    """并发补云就业职位描述；任何单条失败都保留原列表记录。"""
    if not rows:
        return rows
    failures = []
    legacy_hosts = set()

    def one(row):
        try:
            detail = load_bysjy_job_detail(
                row["url"],
                lambda url: fetch(url, retry_404=True, quick_404=True),
                lambda url: get_json(url, referer=row["url"]),
                legacy_hosts,
            )
        except Exception as exc:  # noqa: BLE001
            failures.append((row["url"], exc))
            return row
        row["body"] = detail["body"]
        if row.get("jobs"):
            job = row["jobs"][0]
            job["descript"] = detail["descript"]
            job["require"] = detail["require"]
            if detail["about_major"] and not job.get("majors"):
                job["majors"] = split_majors(detail["about_major"])
            if detail["welfare"] or detail["keywords"]:
                job["welfare"] = " ".join(x for x in (detail["welfare"], detail["keywords"]) if x)
        return row

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        enriched = list(pool.map(one, rows))
    if failures:
        sample_url, sample_exc = failures[0]
        kinds = "、".join(sorted({type(e).__name__ for _, e in failures}))
        failed.append(_failure(
            src["school"], "详情", sample_url,
            ValueError(f"云就业详情失败 {len(failures)} 条（{kinds}；"
                       f"示例错误 {type(sample_exc).__name__}: {sample_exc}；示例 {sample_url}；"
                       "列表及岗位已保留，详情字段为空）"),
        ))
    print(f"    详情：成功 {len(rows) - len(failures)}，失败 {len(failures)}")
    return enriched


def _job_sig(ev, job):
    """合并公告时的岗位快照键：用于去掉旧/新两份里完全相同的岗位副本。

    不能用 _job_key（企业或岗位名为空时返回 None），否则同一公告的旧、新两份
    直接拼接会把没有企业名的岗位翻倍。这里按岗位自身字段做精确比较，
    字段完全一致才算同一副本；真正的岗位级去重仍由 dedupe_jobs 负责。
    """
    def norm(value):
        return re.sub(r"\s+", "", str(value or "")).lower()

    majors = job.get("majors") or []
    if isinstance(majors, str):
        majors = [majors]
    return (
        norm("" if ev.get("company_inferred") else ev.get("company")),
        norm(job.get("title")), norm(job.get("salary")),
        norm(job.get("degree")), norm(job.get("city")), norm(job.get("headcount")),
        tuple(norm(m) for m in majors), norm(job.get("descript"))[:80],
        norm(job.get("require"))[:80], norm(job.get("keywords")),
        norm(job.get("welfare")),
    )


def dedupe_rows(rows):
    """同一企业在多所学校站点重复发布的同一条公告，合并成一条。

    判据是"标题 + 发布日期"（才立方各站转载时标题和日期一致，正文/岗位表常有差异）。
    合并时保留两边岗位的并集，并先去掉字段完全相同的副本；后面的 dedupe_jobs
    再按企业+岗位+薪资+城市去重。这样新旧两份公告的岗位不会因为只挑
    「信息最全的一条」而丢掉，也不会把同一批岗位直接拼接成两份。
    被合并的学校名保留在 schools 里，index 的学校筛选按 schools 命中。
    """
    best, untitled = {}, []
    for r in rows:
        key = (re.sub(r"\s+", "", r.get("title") or ""), r.get("date") or "")
        if not key[0]:
            # 没有标题的公告原来会被直接丢掉；这里单独保留，避免刷新时消失
            r["schools"] = list(dict.fromkeys(_schools_of(r)))
            untitled.append(r)
            continue
        cur = best.get(key)
        if cur is None:
            r["schools"] = list(dict.fromkeys(_schools_of(r)))
            best[key] = r
            continue
        # 同一个 URL 的旧记录和新解析结果：本次解析成功时以新结果为准。
        # 旧版解析器可能多出占位岗位或少了 PDF 正文，不能按“岗位更多”保留旧版；
        # 只有新详情为空（详情失败占位记录）时才继续走下面的并集逻辑。
        if ((r.get("url") or "").strip()
                and (r.get("url") or "").strip() == (cur.get("url") or "").strip()
                and ((r.get("body") or "").strip() or r.get("jobs"))):
            schools = list(dict.fromkeys(_schools_of(cur)))
            for name in _schools_of(r):
                if name not in schools:
                    schools.append(name)
            r["schools"] = schools
            best[key] = r
            continue
        for name in _schools_of(r):
            if name not in cur["schools"]:
                cur["schools"].append(name)
        pairs = [(r, j) for j in (r.get("jobs") or [])] + [(cur, j) for j in (cur.get("jobs") or [])]
        merged, seen = [], set()
        for ev, job in pairs:
            sig = _job_sig(ev, job)
            if sig in seen:
                continue
            seen.add(sig)
            merged.append(job)
        if (len(r.get("jobs") or []), len(r.get("body") or "")) > (len(cur.get("jobs") or []), len(cur.get("body") or "")):
            r["schools"] = cur["schools"]
            r["jobs"] = merged
            best[key] = r
        else:
            cur["jobs"] = merged
    return list(best.values()) + untitled


def _job_key(ev, job):
    """岗位级去重键：企业 + 岗位名 + 薪资 + 城市（都做空白/大小写归一）。

    同一家企业的同一个岗位，不管是隔几天重发（湖北中基汇程连发 5 次、湖南南华科林电气连发 2 次）、
    还是被多个学校站点转载（省平台三校在线职位同 id 挂 3 次），这四项都一样，可以合并成一条。
    带上城市是为了不把「同企业同岗位名、派到不同城市」的招聘合成一条（湖北带城市的重复只比不带少 2 条，
    说明重复本身就是同城重发）。
    企业名或岗位名有一个为空时返回 None，这类记录不去重（华科的公告只解析出岗位名，没有企业名）。
    从公告标题回填的企业名带 company_inferred 标记，仍按“无企业名”处理，不改变原有去重口径。
    """
    company = "" if ev.get("company_inferred") else re.sub(r"\s+", "", ev.get("company") or "").lower()
    title = re.sub(r"\s+", "", job.get("title") or "").lower()
    if not company or not title:
        return None
    return (
        company,
        title,
        re.sub(r"\s+", "", job.get("salary") or "").lower(),
        re.sub(r"\s+", "", job.get("city") or "").lower(),
    )


def _job_rank(ev, job):
    """同一条岗位的多个副本里挑最完整的一份：信息多优先，再比日期新。"""
    return (
        len(job.get("descript") or ""),
        len(job.get("require") or ""),
        len(job.get("majors") or []),
        bool(job.get("salary")),
        bool(job.get("headcount")),
        bool(job.get("degree")),
        ev.get("date") or "",
        len(ev.get("body") or ""),
    )


def _schools_of(ev):
    names = ev.get("schools") or []
    if not names and ev.get("school"):
        names = [ev["school"]]
    return list(dict.fromkeys(names))


def dedupe_jobs(data):
    """岗位级去重：同一学校/多校站点上的同一条岗位只留一份。

    上一版只在公告层面按「标题 + 日期」合并（dedupe_rows），公告被不同日期重发时
    岗位还是会重复出现（湖北中基汇程连发 5 次、湖南南华科林电气连发 2 次、
    江西在线同一岗位挂在 3 个子站）。这里逐岗位按 `_job_key` 归组，留信息最全的一份，
    其余副本所在学校并进 `schools`；副本清空后整条公告一起丢掉。
    """
    events = []
    for ev in data:
        ev = dict(ev)
        ev["jobs"] = [dict(j) for j in (ev.get("jobs") or [])]
        ev["_had_jobs"] = bool(ev["jobs"])
        events.append(ev)

    best, groups = {}, {}
    for ei, ev in enumerate(events):
        for ji, job in enumerate(ev["jobs"]):
            key = _job_key(ev, job)
            if key is None:
                continue
            groups.setdefault(key, []).append((ei, ji))
            cur = best.get(key)
            if cur is None or _job_rank(ev, job) > _job_rank(events[cur[0]], events[cur[0]]["jobs"][cur[1]]):
                best[key] = (ei, ji)

    for key, members in groups.items():
        if len(members) < 2:
            continue
        keep_ei, keep_ji = best[key]
        keep_ev = events[keep_ei]
        schools = _schools_of(keep_ev)
        for ei, ji in members:
            if (ei, ji) == (keep_ei, keep_ji):
                continue
            ev = events[ei]
            for name in _schools_of(ev):
                if name not in schools:
                    schools.append(name)
            ev["jobs"][ji] = None
        keep_ev["schools"] = schools

    out = []
    for ev in events:
        ev["jobs"] = [j for j in ev["jobs"] if j is not None]
        if ev["jobs"] or not ev.pop("_had_jobs"):
            out.append(ev)
    return out


class CrawlError(RuntimeError):
    """不可继续的爬取错误（例如旧数据损坏）。"""


def load_payload(path):
    """读旧数据；文件不存在返回 {}，存在但读不出则抛 CrawlError。

    原来这里吞掉异常返回 {}，随后照常写文件，会把整批历史公告覆盖掉；
    现在宁可中止本次运行，也不拿“空数据”去覆盖。
    """
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            old = json.load(fh)
    except (OSError, ValueError) as exc:
        raise CrawlError(
            f"旧数据读取失败，已停止写入：{path}（{type(exc).__name__}: {exc}）；"
            f"请从最近一份 jobs.备份-*.json 恢复后重跑"
        ) from exc
    return old if isinstance(old, dict) else {}


def merge_previous(path, data, old_payload=None):
    """把磁盘上的上一版数据并入本次抓取结果：旧记录全部保留，只追加新岗位。

    --days 只决定本次抓取的地板日期（最近 N 天），不决定保留范围；重复项交给
    dedupe_rows / dedupe_jobs 合并，同一岗位只留信息最全的一份。
    """
    old = load_payload(path) if old_payload is None else old_payload
    old_data = old if isinstance(old, list) else (old.get("data") or [])
    if old_data:
        old_jobs = sum(len(r.get("jobs") or []) for r in old_data)
        print(f"  并入旧记录：公告 {len(old_data)}，岗位 {old_jobs}")
    return list(old_data) + data


def _same_content(old, new):
    """判断旧快照和新结果在数据层面是否一致（忽略 updated_at）。

    用于跳过“本次没有新增/变化”时的备份，避免每次刷新都多出一份 12MB 级快照；
    仍会写 updated_at，保持工作台按文件时间重新同步的既有行为。
    """
    old_data = old if isinstance(old, list) else (old.get("data") or [])
    new_data = new.get("data") or []
    return (old_data == new_data
            and sum(len(r.get("jobs") or []) for r in old_data)
            == sum(len(r.get("jobs") or []) for r in new_data))


def _event_key(ev):
    return (
        ev.get("school") or "",
        re.sub(r"\s+", "", ev.get("title") or ""),
        ev.get("date") or "",
        ev.get("url") or "",
    )


def annotate_recruit_cohort(rows, current=""):
    """给每条记录写招聘届别；有明确写法按写明，没有则按发布日期兜底。"""
    current = current or cohort_window(date.today())[2]
    for row in rows:
        row.update(recruit_cohort_of_record(row, current=current))
    return rows


def _apply_cohort(rows, cohort, warnings):
    """给每条记录写 cohort；日期缺失时按当前届记账并计数，不静默丢弃。"""
    for row in rows:
        published = row.get("date") or row.get("publish_date") or ""
        value = cohort_of(published)
        if value:
            row["cohort"] = value
        else:
            row["cohort"] = cohort
            warnings["missing_date"] = warnings.get("missing_date", 0) + 1
    return rows


def archive_old_cohort(folder, province, rows):
    """把非当前届的记录移进 jobs_history.json（移动，不销毁）。返回移出条数。"""
    if not rows:
        return 0
    path = os.path.join(folder, "jobs_history.json")
    old = load_payload(path)
    merged = {}
    for ev in old.get("data") or []:
        if isinstance(ev, dict) and ev.get("title"):
            merged[_event_key(ev)] = ev
    for ev in rows:
        if not ev.get("cohort"):
            ev["cohort"] = cohort_of(ev.get("date") or "")
        merged[_event_key(ev)] = ev
    payload = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "province": province,
        "kind": "非校内招聘信息（历史归档）",
        "cohorts": sorted({ev.get("cohort") or "" for ev in merged.values()} - {""}),
        "announcements": len(merged),
        "count": sum(len(ev.get("jobs") or []) for ev in merged.values()),
        "data": sorted(merged.values(),
                       key=lambda ev: (ev.get("date") or "", ev.get("school") or ""),
                       reverse=True),
    }
    atomic_write_json(path, payload)
    print(f"  → 旧届移入 jobs_history.json：{len(rows)} 条（累计 {len(merged)} 条）")
    return len(rows)


def _write_failed(folder, province, failed):
    payload = {
        "province": province,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total": len(failed),
        "data": failed,
    }
    atomic_write_json(os.path.join(folder, "failed.json"), payload)
    if failed:
        print(f"  failed.json：{len(failed)} 所学校/页面失败")


def _write_window(folder, name, info):
    atomic_write_json(os.path.join(folder, "window.json"), {
        "province": name,
        **info,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })


def crawl_province(name, cutoff, max_pages, only=None, cohort="", window_start="", window_end=""):
    srcs = SOURCES[name]
    if only:
        srcs = [s for s in srcs if only in s["school"]]
    if not srcs:
        print(f"\n==== {name}：--only「{only}」没有匹配的学校，跳过（不写任何文件）")
        return None, []
    print(f"\n==== {name}：{len(srcs)} 所学校，发布时间 >= {cutoff}")
    data, failed = [], []
    # 学校之间并行：每所一个域名，_gate 按域名各自限速，站点压力与串行时相同
    with ThreadPoolExecutor(max_workers=SCHOOL_WORKERS) as pool:
        for rows in pool.map(lambda s: crawl_school(s, cutoff, max_pages, failed), srcs):
            data.extend(rows)

    folder = os.path.join(ROOT, name)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "jobs.json")
    old_payload = load_payload(path)

    # 旧记录全部保留：本次抓到的重复项由下面的 dedupe 合并，没抓到的旧岗位继续留在文件里
    data = merge_previous(path, data, old_payload=old_payload)
    data, expired = drop_expired(data)
    if expired:
        print(f"  剔除已过截止日期 {expired} 条（未标截止日期的不动）")
    before = len(data)
    data = [row for row in data if not is_fair_notice(row)]
    if len(data) != before:
        print(f"  过滤双选会/招聘活动公告 {before - len(data)} 条")
    data = dedupe_rows(data)
    # 企业名先清洗再做岗位级去重：同一家企业的同一岗位，各站转载时企业名可能带口号/标签，
    # 不先归一会被当成两条（清洗规则见 clean_company）。
    for row in data:
        row["company"] = clean_company(row.get("company") or "", row.get("school") or "")
    data = dedupe_jobs(data)
    # 标题回填放在去重之后，且带标记，避免把原来“无企业名、不参与去重”的华科岗位
    # 因为补了名字而被合并掉；原有岗位数口径保持不变。
    for row in data:
        if not row["company"]:
            company = clean_company(infer_company_from_title(row.get("title") or ""))
            if company:
                row["company"] = company
                row["company_inferred"] = True

    warnings = {}
    data = _apply_cohort(data, cohort, warnings)
    annotate_recruit_cohort(data, cohort)
    history = [row for row in data if row.get("cohort") != cohort]
    data = [row for row in data if row.get("cohort") == cohort]
    archived = archive_old_cohort(folder, name, history)
    data.sort(key=lambda x: (x.get("date") or "", x.get("school") or ""), reverse=True)
    payload = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "province": name,
        "cohort": cohort,
        "window_start": window_start,
        "window_end": window_end,
        "cutoff": cutoff,
        "history_archived": archived,
        "warnings": warnings,
        "announcements": len(data),
        "count": sum(len(x.get("jobs") or []) for x in data),
        "scope": (f"学校就业网公告/岗位；当前届别 {cohort}，抓取窗口 {window_start} ~ {window_end}"
                  f"（cutoff {cutoff}）；旧届记录移入 jobs_history.json，不销毁"),
        "data": data,
    }

    if os.path.exists(path) and not _same_content(old_payload, payload):
        backup_json(path)
    elif os.path.exists(path):
        print("  数据无新增/变化，跳过本次备份")
    atomic_write_json(path, payload)
    _write_failed(folder, name, failed)
    _write_window(folder, name, {
        "cohort": cohort, "window_start": window_start,
        "window_end": window_end, "cutoff": cutoff,
    })

    schools = {}
    for row in data:
        schools[row["school"]] = schools.get(row["school"], 0) + len(row["jobs"])
    print(f"  → {path}  公告 {payload['announcements']}  岗位 {payload['count']}")
    if warnings.get("missing_date"):
        print(f"  [警告] {warnings['missing_date']} 条记录缺发布日期，已按当前届别 {cohort} 记账")
    for s, n in sorted(schools.items(), key=lambda x: -x[1]):
        print(f"      {s}：{n} 个岗位")
    return payload, failed


# ---------------------------------------------------------------- index.html

TEMPLATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index_template.html")
PLACEHOLDER = "/*__DATA__*/{}"


def build_index(cohort_info=None):
    provinces = {}
    for name in SOURCES:
        path = os.path.join(ROOT, name, "jobs.json")
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as fh:
            provinces[name] = json.load(fh)

    # 江西还有一份「在线职位」（省平台子站 job/search，crawl_online_jx.py 产出），
    # 单独一个文件是因为它不走公告正文；页面要和公告一起展示，所以在这里并进江西。
    extra_path = os.path.join(ROOT, "江西", "jobs-online.json")
    if "江西" in provinces and os.path.exists(extra_path):
        with open(extra_path, encoding="utf-8") as fh:
            extra = json.load(fh)
        rows = provinces["江西"].setdefault("data", [])
        rows.extend(extra.get("data") or [])
        provinces["江西"]["announcements"] = len(rows)
        provinces["江西"]["count"] = sum(len(r.get("jobs") or []) for r in rows)
        provinces["江西"]["updated_at"] = max(
            provinces["江西"].get("updated_at") or "", extra.get("updated_at") or ""
        )
        provinces["江西"]["online_jobs"] = sum(len(r.get("jobs") or []) for r in extra.get("data") or [])
    if not provinces:
        print("没有省份数据，跳过 index 生成")
        return ""

    # 截止日期过滤：写明了且早于今天的记录不进 index；没写/写错日期的保留。
    for name, v in provinces.items():
        rows, dropped = drop_expired(v.get("data", []))
        v["data"] = rows
        v["announcements"] = len(rows)
        v["count"] = sum(len(r.get("jobs") or []) for r in rows)
        if dropped:
            print(f"  {name}：剔除已过截止日期 {dropped} 条")

    # 届别信息：优先用本次运行传入的，其次取任意省份文件里的 cohort
    if not cohort_info:
        for v in provinces.values():
            if v.get("cohort"):
                cohort_info = {
                    "cohort": v.get("cohort", ""),
                    "window_start": v.get("window_start", ""),
                    "window_end": v.get("window_end", ""),
                    "cutoff": v.get("cutoff", ""),
                }
                break

    # 招聘届别：标题/正文/岗位有明确年份就按写明，没有则按发布日期兜底；
    # 发布日期届别仍留在 `cohort`，两者不混用。
    current = (cohort_info or {}).get("cohort") or cohort_window(date.today())[2]
    for v in provinces.values():
        annotate_recruit_cohort(v.get("data", []), current)

    with open(TEMPLATE_PATH, encoding="utf-8") as fh:
        html = fh.read()

    # index 是单文件、双击即开，正文截短一点，免得 HTML 十几兆
    keep = {"title", "salary", "degree", "majors", "city", "headcount", "keywords"}
    for v in provinces.values():
        for row in v.get("data", []):
            b = row.get("body") or ""
            if len(b) > 900:
                row["body"] = b[:900] + "\n……（全文见原文链接）"
            row["jobs"] = [{k: j[k] for k in keep if k in j} for j in row.get("jobs", [])]
            row.pop("time", None)
    payload = json.dumps({
        "provinces": [{"name": k, "updated_at": v["updated_at"],
                       "announcements": v.get("announcements", 0),
                       "count": v.get("count", 0)} for k, v in provinces.items()],
        "data": {k: v.get("data", []) for k, v in provinces.items()},
        "cohort": cohort_info or {},
        "pending": PENDING,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }, ensure_ascii=False, separators=(",", ":"))

    out = os.path.join(ROOT, "index.html")
    atomic_write_text(out, html.replace(PLACEHOLDER, payload))
    print(f"\nindex → {out}")
    return out


class _Tee:
    """同时写控制台和 run.log；任何一侧写失败都不影响另一侧。"""

    def __init__(self, *streams):
        self.streams = streams

    def write(self, text):
        for stream in self.streams:
            try:
                stream.write(text)
            except Exception:  # noqa: BLE001
                pass

    def flush(self):
        for stream in self.streams:
            try:
                stream.flush()
            except Exception:  # noqa: BLE001
                pass

    def isatty(self):
        return False


def _start_log():
    """run.log 记本次运行，上一份保留为 run.log.1；返回日志句柄。"""
    try:
        if os.path.exists(LOG_PATH):
            try:
                os.replace(LOG_PATH, LOG_PATH + ".1")
            except OSError:
                try:
                    os.remove(LOG_PATH + ".1")
                except OSError:
                    pass
                os.replace(LOG_PATH, LOG_PATH + ".1")
        handle = open(LOG_PATH, "a", encoding="utf-8", newline="\n")
    except OSError:
        return None
    sys.stdout = _Tee(sys.__stdout__, handle)
    sys.stderr = _Tee(sys.__stderr__, handle)
    return handle


def update_jobkit_index() -> bool:
    """跑完更新 <仓库根目录>\\岗位库\\companies.json（工作台公司画像/国企分类依赖它）。"""
    cmd = [sys.executable, "-m", "jobkit.build", "--no-page"]
    print("\n更新岗位库索引：" + " ".join(cmd))
    try:
        proc = subprocess.run(
            cmd, cwd=JOBKIT_ROOT, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=900,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"  [警告] 岗位库索引更新失败：{type(exc).__name__}: {exc}")
        print("  数据已写入；可稍后手动执行：python -m jobkit.build --no-page")
        return False
    if proc.stdout:
        print(proc.stdout.rstrip())
    if proc.returncode != 0:
        if proc.stderr:
            print(proc.stderr.rstrip())
        print(f"  [警告] 岗位库索引更新失败（退出码 {proc.returncode}）；数据已写入")
        return False
    return True


def main():
    ap = argparse.ArgumentParser(description="非校内招聘信息抓取（按省份）")
    ap.add_argument("--province", choices=list(SOURCES), help="只刷某个省")
    ap.add_argument("--only", metavar="关键词", help="只刷名称含该词的学校（不重建 index / 岗位库索引）")
    ap.add_argument("--days", type=int, default=DEFAULT_DAYS,
                    help=f"抓取最近 N 天，默认 {DEFAULT_DAYS} 天；不影响届别归档")
    ap.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES,
                    help=f"每校列表最多翻多少页，默认 {DEFAULT_MAX_PAGES}；正常按日期提前停止")
    ap.add_argument("--no-index", action="store_true", help="不重建 index.html，也不更新岗位库索引")
    args = ap.parse_args()

    _, _, cohort = cohort_window(date.today())
    days = max(1, args.days or DEFAULT_DAYS)
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    window_start = cutoff
    window_end = date.today().isoformat()
    window_note = f"抓取近 {days} 天（{window_start} ~ {window_end}）；届别 {cohort}"

    lock = FileLock(LOCK_PATH)
    if not lock.acquire():
        print(f"[跳过] 已有实例在跑：{LOCK_PATH}；本次未做任何写入")
        return EXIT_LOCKED

    log_handle = None
    try:
        log_handle = _start_log()
        print(f"{datetime.now():%Y-%m-%d %H:%M:%S} 非校内招聘信息爬取")
        print(f"当前届别 {cohort}；{window_note}")

        names = [args.province] if args.province else list(SOURCES)
        failed_total = 0
        for name in names:
            _, failed = crawl_province(
                name, cutoff, args.max_pages, args.only,
                cohort=cohort, window_start=window_start, window_end=window_end,
            )
            failed_total += len(failed)

        index_ok = True
        if args.only:
            print("\n--only：跳过 index.html 与岗位库索引重建")
        elif args.no_index:
            print("\n--no-index：跳过 index.html 与岗位库索引重建")
        else:
            build_index({
                "cohort": cohort, "window_start": window_start,
                "window_end": window_end, "cutoff": cutoff,
            })
            index_ok = update_jobkit_index()

        if failed_total:
            print(f"\n[完成] 有 {failed_total} 处失败（详见各省 failed.json），数据已写入")
            return EXIT_PARTIAL
        if not index_ok:
            return EXIT_PARTIAL
        print("\n[完成] 全部成功")
        return EXIT_OK
    except CrawlError as exc:
        print(f"\n[中止] {exc}")
        return EXIT_OLD_DATA
    finally:
        if log_handle is not None:
            try:
                sys.stdout.flush()
                sys.stderr.flush()
                log_handle.close()
            except Exception:  # noqa: BLE001
                pass
            sys.stdout = sys.__stdout__
            sys.stderr = sys.__stderr__
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
