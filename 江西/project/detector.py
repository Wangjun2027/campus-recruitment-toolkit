# -*- coding: utf-8 -*-
"""
新学校探测脚本：给一个就业网地址，判断平台并打印能取到多少场次。
用法：python detector.py https://ncdx.bysjy.com.cn/module/careers

不启动浏览器：云就业站点的列表/双选会/岗位都是匿名 JSON 接口，
所以“能不能爬”直接看接口有没有数据，比看页面 HTML 更准。
"""

import json
import sys
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


def _get(url, referer=None, timeout=25):
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def _count(base, path, params, referer):
    q = dict(params)
    q.update({"start_page": 1, "start": 1, "count": 20, "with_counts": 1})
    body = json.loads(_get(base + path + "?" + urllib.parse.urlencode(q), referer))
    data = body.get("data") if isinstance(body, dict) else None
    if isinstance(data, dict):
        rows = data.get("list") or data.get("data") or []
        total = data.get("total")
    else:
        rows, total = data or [], None
    return len(rows), total, rows


def detect(url):
    parsed = urllib.parse.urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    print(f"目标: {url}\nbase: {base}\n")

    try:
        html = _get(url)
    except Exception as e:  # noqa: BLE001
        print(f"打不开页面: {type(e).__name__}: {e}")
        return

    marks = [k for k in ("bysjy", "云就业", "91wllm", "才立方") if k in html.lower()]
    print(f"页面特征: {', '.join(marks) if marks else '（没识别到已知平台）'}")

    if "bysjy" in html.lower() or "云就业" in html:
        for label, path, params, ref in (
                ("宣讲会(type=inner)", "/module/getcareers",
                 {"type": "inner", "k": "", "day": "", "status": "", "order": ""}, "/module/careers"),
                ("双选会(type=1)", "/module/getjobfairs",
                 {"type": "1", "keyword": "", "status": ""}, "/module/jobfairs")):
            try:
                n, total, rows = _count(base, path, params, base + ref)
                sample = ""
                if rows:
                    sample = (rows[0].get("meet_name") or rows[0].get("title") or "")
                print(f"  [{label}] 本页 {n} 条 / total={total}  样例: {str(sample)[:30]}")
            except Exception as e:  # noqa: BLE001
                print(f"  [{label}] 失败: {type(e).__name__}: {e}")
        print("\n在 config.py 的 SCHOOLS 里加一行：")
        print(f'    {{"name": "你的大学", "base": "{base}",')
        print('     "list_path": "/module/careers", "engine": "bysjy"},')
        return

    print("没识别到云就业接口。可查：")
    print("  1. 站点是否在系统维护（页面正文只有一句“系统维护中，请稍后……”）")
    print("  2. 是否是自建 SPA（打开 DevTools Network，看列表请求走的哪个接口）")
    print("  3. 才立方站点用 /campus 与 /campus/view/id/<id>，需要另写引擎")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python detector.py <就业网列表页URL>")
        print("示例: python detector.py https://ncdx.bysjy.com.cn/module/careers")
        sys.exit(1)
    detect(sys.argv[1])
