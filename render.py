# -*- coding: utf-8 -*-
"""把公司—岗位索引渲染成静态页面。

页面结构与数据同源：模板只有一份（jobkit/templates/jobs.html），
三个省和合并库都用它，避免再出现「三份模板各自改」的漂移。
"""
from __future__ import annotations

import json
import os

TEMPLATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates", "jobs.html")

# 页面只需要展示用的字段。descript/require 在现有数据里 98% 是空的，
# 内联进 HTML 只会把页面撑大；search 与 job_titles 改由前端现算，省掉一份重复拷贝。
_JOB_KEYS = (
    "title", "salary", "degree", "majors", "city", "headcount",
    "keywords", "welfare", "url", "publish_date", "schools", "kinds",
)
_COMPANY_KEYS = (
    "id", "name", "short", "property", "industry", "scale", "logo", "cities",
    "schools", "kinds", "job_count", "first_publish", "last_publish",
)


def _compact(index: dict, *, max_jobs: int = 0) -> dict:
    """给页面用的精简投影。max_jobs > 0 时每家公司最多保留这么多岗位（预览用）。"""
    companies = []
    for company in index.get("companies", []):
        jobs = company.get("jobs") or []
        if max_jobs:
            jobs = jobs[:max_jobs]
        item = {key: company.get(key) for key in _COMPANY_KEYS}
        item["job_count"] = company.get("job_count", len(jobs))
        item["jobs"] = [
            {key: job.get(key) for key in _JOB_KEYS if job.get(key) not in ("", None, [])}
            for job in jobs
        ]
        companies.append(item)
    return {
        "schema_version": index.get("schema_version"),
        "generated_at": index.get("generated_at"),
        "stats": index.get("stats", {}),
        "companies": companies,
    }


def _json_for_script(payload: dict) -> str:
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    # 企业名/岗位名里若出现 </script>，会提前闭合脚本块
    text = text.replace("</", "<\\/")
    return text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def render(index: dict, *, title: str, subtitle: str, updated_at: str = "",
           max_jobs: int = 0) -> str:
    with open(TEMPLATE_PATH, encoding="utf-8") as fh:
        template = fh.read()
    payload = _compact(index, max_jobs=max_jobs)
    stats = index.get("stats", {})
    stamp = updated_at or index.get("generated_at", "")
    return (template
            .replace("__TITLE__", title)
            .replace("__SUBTITLE__", subtitle)
            .replace("__UPDATED__", stamp)
            .replace("__CO_META__", f"{stats.get('companies', 0)} 家公司 / {stats.get('unique_jobs', 0)} 个岗位")
            .replace("__DATA__", _json_for_script(payload)))


def write_page(index: dict, path: str, *, title: str, subtitle: str,
               updated_at: str = "", max_jobs: int = 0) -> int:
    html = render(index, title=title, subtitle=subtitle, updated_at=updated_at, max_jobs=max_jobs)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(html)
    os.replace(tmp, path)
    return len(html.encode("utf-8"))


def write_province_index(rows: list[dict], *, province: str, title: str, subtitle: str,
                         base_dir: str, updated_at: str = "", kind: str = "校内",
                         max_jobs: int = 0) -> tuple[dict, int, int]:
    """爬虫收尾调用：把刚跑完的扁平记录写成 companies.json + 公司视角页面。

    返回 (索引, html 字节数, json 字节数)。三个省的爬虫共用这一个入口。
    """
    from .company_index import build
    from .sources import adapt_rows

    index = build(adapt_rows(rows, province, kind))
    html_size = write_page(
        index, os.path.join(base_dir, "index.html"),
        title=title, subtitle=subtitle, updated_at=updated_at, max_jobs=max_jobs,
    )
    json_path = os.path.join(base_dir, "companies.json")
    tmp = json_path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(index, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, json_path)
    return index, html_size, os.path.getsize(json_path)
