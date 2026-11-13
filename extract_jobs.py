# -*- coding: utf-8 -*-
"""从可静态访问的详情页抽取职位与专业要求。

覆盖：career.csu.edu.cn（中南大学）、jiuye.usc.edu.cn（南华大学）
输出：jobs.json —— 每条记录带上该场次的所有职位及需求专业。
"""
import json
import re
import time
import urllib.request
from urllib.parse import urlparse

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

SUPPORTED = {"career.csu.edu.cn", "jiuye.usc.edu.cn"}

DEGREE_RE = re.compile(r"【(本科|硕士|博士|大专|专科)】")
DEGREE_PAT = r"(本科|硕士|博士|大专|专科|不限)"


def plain(x):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x)).strip()


def split_majors(raw, degree=""):
    """把「【本科】A、B、C」拆成 [(学历, 专业)]。"""
    out = []
    for seg in re.split(r"[、,，;；]", raw):
        seg = seg.strip()
        if not seg:
            continue
        m = DEGREE_RE.search(seg)
        deg = m.group(1) if m else degree
        name = DEGREE_RE.sub("", seg).strip()
        if name:
            out.append((deg, name))
    return out


def tables(html):
    return re.findall(r"<table[\s\S]*?</table>", html)


def rows_of(tbl):
    out = []
    for tr in re.findall(r"<tr[\s\S]*?</tr>", tbl):
        cells = [plain(c) for c in re.findall(r"<t[dh][\s\S]*?</t[dh]>", tr)]
        cells = [c for c in cells if c]
        if cells:
            out.append(cells)
    return out


def parse_csu(html):
    """中南：职位编号 | 职位名称 | 薪资 | 工作性质 | 需求专业 | 需求人数"""
    jobs = []
    for tbl in tables(html):
        rs = rows_of(tbl)
        if not rs or "职位名称" not in " ".join(rs[0]):
            continue
        head = rs[0]
        idx = {name: head.index(name) for name in head}
        for r in rs[1:]:
            if len(r) < len(head):
                continue
            raw_major = r[idx["需求专业"]] if "需求专业" in idx else ""
            jobs.append({
                "title": r[idx["职位名称"]] if "职位名称" in idx else "",
                "salary": r[idx["薪资"]] if "薪资" in idx else "",
                "kind": r[idx["工作性质"]] if "工作性质" in idx else "",
                "count": r[idx["需求人数"]] if "需求人数" in idx else "",
                "majors": split_majors(raw_major),
            })
    return jobs


def parse_usc(html):
    """南华：序号 | 职位信息(名称 薪资 地点 性质 学历) | 需求专业 | 操作"""
    jobs = []
    for tbl in tables(html):
        rs = rows_of(tbl)
        if not rs or "需求专业" not in " ".join(rs[0]):
            continue
        for r in rs[1:]:
            if len(r) < 3:
                continue
            info = r[1]
            title = re.split(r"\s{2,}|\d{4}-\d{4}|面议", info)[0].strip()
            salary = (re.search(r"(\d{4,5}-\d{4,5}|面议)", info) or [""])[0] \
                if re.search(r"(\d{4,5}-\d{4,5}|面议)", info) else ""
            deg = re.search(DEGREE_PAT, info)
            jobs.append({
                "title": title,
                "salary": salary,
                "kind": "全职" if "全职" in info else ("实习" if "实习" in info else ""),
                "count": "",
                "majors": split_majors(r[2], deg.group(1) if deg else ""),
            })
    return jobs


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode("utf-8", "ignore")


def main():
    rows = json.load(open("data.json", encoding="utf-8"))["data"]
    targets = [r for r in rows if urlparse(r["url"]).netloc in SUPPORTED]
    print(f"待抓 {len(targets)} 条（中南 + 南华）")

    out, fail, empty = [], 0, 0
    for n, r in enumerate(targets, 1):
        host = urlparse(r["url"]).netloc
        try:
            html = fetch(r["url"])
            jobs = parse_csu(html) if host == "career.csu.edu.cn" else parse_usc(html)
        except Exception as e:
            fail += 1
            print(f"  [{n}/{len(targets)}] 失败 {type(e).__name__} {r['name'][:16]}")
            continue
        if not jobs:
            empty += 1
        out.append({
            "school": r["source"], "company": r["name"], "date": r["date"],
            "url": r["url"], "jobs": jobs,
        })
        print(f"  [{n}/{len(targets)}] {r['source'][:8]:8s} 职位 {len(jobs):2d}  {r['name'][:22]}")
        time.sleep(1.0)

    json.dump(out, open("jobs.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    total_jobs = sum(len(x["jobs"]) for x in out)
    all_majors = {m for x in out for j in x["jobs"] for _, m in j["majors"]}
    with_major = sum(1 for x in out if any(j["majors"] for j in x["jobs"]))
    print("\n" + "=" * 46)
    print(f"成功 {len(out)}/{len(targets)}  失败 {fail}  无职位 {empty}")
    print(f"累计职位 {total_jobs} 条，去重专业 {len(all_majors)} 个")
    print(f"含专业信息的场次 {with_major}/{len(out)}")
    print("样例:", sorted(all_majors)[:8])


if __name__ == "__main__":
    main()
