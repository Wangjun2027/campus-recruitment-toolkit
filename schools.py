# -*- coding: utf-8 -*-
"""三省校内岗位学校清单（单一来源）。

新增/下线学校只改这里；三份 ``config.py`` 通过 ``schools_for(PROVINCE)`` 读取，
不再各自维护一份 SCHOOLS。字段与原配置保持一致：

- ``name``：写入 jobs.json 的 ``school`` 字段
- ``base``：站点根地址（不带结尾斜杠）
- ``provider``：``bysjy``（云就业 getjobs）/ ``csu``（中南大学 job/search）/
  ``hust``（华科公告正文，未启用）/ ``whu``（武汉大学招聘信息接口）

未纳入的学校写在对应省份的注释里，保留原因，避免下次重复调研。
"""
from __future__ import annotations

PROVINCES: dict[str, list[dict]] = {
    "湖南": [
        # ---------- 云就业平台（/module/getjobs 匿名 JSON） ----------
        {"name": "长沙理工大学", "base": "https://csust.bysjy.com.cn", "provider": "bysjy"},
        {"name": "湘潭大学", "base": "https://xtdxjy.bysjy.com.cn", "provider": "bysjy"},
        {"name": "湖南农业大学", "base": "https://jy.hunau.edu.cn", "provider": "bysjy"},
        {"name": "中南林业科技大学", "base": "https://jy.csuft.edu.cn", "provider": "bysjy"},
        {"name": "湖南大学", "base": "https://scc.hnu.edu.cn", "provider": "bysjy"},
        {"name": "湖南科技大学", "base": "https://jy.hnust.edu.cn", "provider": "bysjy"},
        {"name": "湖南师范大学", "base": "https://hnsf.bysjy.com.cn", "provider": "bysjy"},
        {"name": "湖南工业大学", "base": "https://hngydx.bysjy.com.cn", "provider": "bysjy"},
        {"name": "湖南第一师范学院", "base": "https://hndysf.bibibi.net", "provider": "bysjy"},
        {"name": "湖南中医药大学", "base": "https://jiuye.hnucm.edu.cn", "provider": "bysjy"},

        # ---------- 中南大学独立站 /job/search ----------
        {"name": "中南大学", "base": "https://career.csu.edu.cn", "provider": "csu"},

        # 未纳入：南华大学 jiuye.usc.edu.cn/job/search 的岗位列表是动态结构，
        # 暂未找到稳定详情链接；需要时按 csu/bysjy 增加 provider 后再接入。
    ],
    "湖北": [
        {"name": "武汉大学", "base": "https://xsjy.whu.edu.cn", "provider": "whu"},

        # 云就业岗位模块当前返回空；保留配置，接口有岗位后即可自动接入
        {"name": "中国地质大学(武汉)", "base": "https://cug.bysjy.com.cn", "provider": "bysjy"},

        # 未纳入：
        # - 华中科技大学 job.hust.edu.cn/zpxx 是招聘公告正文，没有结构化职位表，
        #   强行把公告当岗位会重演“岗位粒度错误”，默认不接（hust provider 仅留档）。
        # - 湖北多数 *.91wllm.cn 子站的 /job/search 跳学生登录页，匿名 HTTP 取不到列表。
        # - 武汉理工、中南财经政法等需要登录或私有接口，未接入。
    ],
    "江西": [
        {"name": "南昌大学", "base": "https://ncdx.bysjy.com.cn", "provider": "bysjy"},
        {"name": "江西农业大学", "base": "https://jxau.bysjy.com.cn", "provider": "bysjy"},
        {"name": "江西中医药大学", "base": "http://zsjyc.jxutcm.edu.cn", "provider": "bysjy"},
        {"name": "江西师范大学", "base": "https://jxsf.bysjy.com.cn", "provider": "bysjy"},
        {"name": "江西财经大学", "base": "http://career.jxufe.edu.cn", "provider": "bysjy"},
        {"name": "东华理工大学", "base": "https://ecut.bysjy.com.cn", "provider": "bysjy"},

        # 未纳入：
        # - 江西理工大学 jy.jxust.edu.cn 自建站的岗位列表接口尚未定位
        #   （已知 lectureList 是宣讲会、zpList 是双选会）。
        # - 华东交通、南昌航空、景德镇陶瓷走 jxdxsjy.jx.edu.cn 才立方子站，
        #   /job/search 目前要求统一身份认证，匿名抓取不可用。
    ],
}


def schools_for(province: str) -> list[dict]:
    """返回该省学校清单的副本，调用方改动不会污染全局配置。"""
    try:
        items = PROVINCES[province]
    except KeyError as exc:
        raise KeyError(f"未知省份：{province}；可选 {', '.join(PROVINCES)}") from exc
    return [dict(item) for item in items]
