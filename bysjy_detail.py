# -*- coding: utf-8 -*-
"""云就业岗位详情解析与新旧页面兼容。

新版详情页把公开岗位数据内联在 ``window.PAGE_DATA.job``；旧版 SeaJS 模板
则通过 ``/detail/getjobdetail`` 获取同一份数据。本模块不直接执行网络 IO，
由校内扁平岗位和非校内公告两条链路注入各自的请求函数，共用解析与回退逻辑。
"""
import json
import re
import urllib.parse
from html import unescape

_PAGE_DATA = re.compile(r"window\.PAGE_DATA\s*=\s*")


def _plain(value) -> str:
    text = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", str(value or ""))
    text = re.sub(r"<br[^>]*>|</p>|</div>|</li>|</tr>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = unescape(text).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _normalize_job(job: dict) -> dict:
    descript = _plain(job.get("job_descript"))
    require = _plain(job.get("job_require"))
    intro_apply = _plain(job.get("intro_apply"))
    other = _plain(job.get("job_other"))
    sections = []
    for label, value in (("岗位职责", descript), ("岗位要求", require),
                         ("投递说明", intro_apply), ("其他描述", other)):
        if value:
            sections.append(f"{label}：\n{value}")
    return {
        "descript": descript[:4000],
        "require": require[:4000],
        "body": "\n".join(sections)[:8000],
        "intro_apply": intro_apply[:2000],
        "other": other[:3000],
        "about_major": str(job.get("about_major") or "").strip(),
        "category": str(job.get("category") or "").strip(),
        "welfare": str(job.get("welfare") or "").strip(),
        "keywords": str(job.get("keywords") or "").strip(),
    }


def parse_job_detail(html: str) -> dict:
    """从新版详情 HTML 提取正文及补充字段；页面结构缺失时明确报错。"""
    if "网站出错啦" in (html or "") and "停机维护中" in (html or ""):
        raise ValueError("云就业站点停机维护")
    match = _PAGE_DATA.search(html or "")
    if not match:
        raise ValueError("云就业详情缺少 window.PAGE_DATA")
    try:
        payload, _ = json.JSONDecoder().raw_decode(html[match.end():].lstrip())
    except ValueError as exc:
        raise ValueError(f"云就业详情 PAGE_DATA 不是有效 JSON：{exc}") from exc
    job = payload.get("job") if isinstance(payload, dict) else None
    if not isinstance(job, dict):
        raise ValueError("云就业详情缺少 PAGE_DATA.job")
    return _normalize_job(job)


def is_legacy_job_template(html: str) -> bool:
    """只接受页面中明确声明的旧版 job 模块，避免对普通错误页多打接口。"""
    return ('id="tmpl_details"' in (html or "") and
            re.search(r"\[\s*['\"]jsDir/detail['\"]\s*,\s*['\"]job['\"]\s*\]",
                      html or "") is not None)


def parse_legacy_job_payload(payload: dict) -> dict:
    """解析旧版 ``/detail/getjobdetail`` 的 JSON 响应。"""
    if not isinstance(payload, dict) or payload.get("code") != 1:
        code = payload.get("code") if isinstance(payload, dict) else "非对象"
        raise ValueError(f"云就业旧版详情接口无数据（code={code}）")
    job = payload.get("data")
    if not isinstance(job, dict):
        raise ValueError("云就业旧版详情接口缺少 data")
    return _normalize_job(job)


def load_job_detail(url: str, fetch_html, fetch_json, legacy_hosts: set) -> dict:
    """加载新版或旧版详情；确认旧站后，同站后续请求直接走 JSON 接口。"""
    parts = urllib.parse.urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    publish_id = urllib.parse.parse_qs(parts.query).get("id", [""])[0]
    if not publish_id:
        raise ValueError("云就业详情 URL 缺少 id")

    def load_legacy():
        api = base + "/detail/getjobdetail?" + urllib.parse.urlencode(
            {"publish_id": publish_id})
        return parse_legacy_job_payload(fetch_json(api))

    if base in legacy_hosts:
        return load_legacy()
    html = fetch_html(url)
    try:
        return parse_job_detail(html)
    except ValueError as exc:
        if "缺少 window.PAGE_DATA" not in str(exc) or not is_legacy_job_template(html):
            raise
        detail = load_legacy()
        legacy_hosts.add(base)
        return detail
