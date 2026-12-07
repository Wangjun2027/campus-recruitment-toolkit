"""国企招聘入口回归：分类、集团归并、缺链接语义、配置写回与 URL 校验。

用法：
    .venv\\Scripts\\python.exe scripts\\test_portals.py

测试会复制一份配置到 data/backup 下的临时文件（通过 SOE_PORTALS 指向），
写完即删，不改动 config/soe-portals.json。
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import portals  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def main() -> int:
    real = portals.config_path()
    cfg = portals.load_config()
    entries = cfg["entries"]
    check("配置可读且有条目", bool(entries), f"path={real}")
    check("配置里的链接都是 http(s)",
          all(e["url"].startswith(("http://", "https://")) for e in entries if e["url"]))

    # 集团归并：分公司要落到集团条目，不能各占一行
    cases = {
        "国网湖南省电力有限公司": "国家电网有限公司",
        "中国人寿保险股份有限公司湖南省分公司": "中国人寿保险（集团）公司",
        "中建三局第一建设工程有限责任公司": "中国建筑集团有限公司",
        "中国石油化工集团有限公司": "中国石油化工集团有限公司",
        "中国石油天然气集团有限公司": "中国石油天然气集团有限公司",
        "中国铁路广州局集团有限公司": "中国国家铁路集团有限公司",
    }
    for company, expect in cases.items():
        hit = portals.match_entry(company, entries)
        check(f"归并 {company}", bool(hit) and hit["name"] == expect,
              f"实际={hit['name'] if hit else None}，期望={expect}")

    # 误伤：名字里带「中建」但不是中建系 / 带「国家能源」但是事业单位
    for company in ("基准方中建筑设计股份有限公司武汉分公司",
                    "中国建筑科学研究院有限公司",
                    "水利部交通运输部国家能源局南京水利科学研究院"):
        check(f"不误挂 {company}", portals.match_entry(company, entries) is None,
              str(portals.match_entry(company, entries)))

    # 缺链接语义：未配置的企业 has_url=False，且不会被塞一个学校链接冒充
    listing = portals.listing(limit=500)
    check("列表非空", listing["total"] > 0, str(listing["total"]))
    missing = [row for row in listing["items"] if not row["has_url"]]
    check("存在未配置条目", bool(missing))
    check("未配置条目 url 为空", all(row["url"] == "" for row in missing))
    check("已配置条目 url 非空", all(row["url"] for row in listing["items"] if row["has_url"]))
    check("configured + missing = total",
          listing["configured"] + listing["missing"] == listing["total"])
    only_missing = portals.listing(status="missing", limit=500)
    check("missing 筛选只含未配置", all(not row["has_url"] for row in only_missing["items"]))
    only_linked = portals.listing(status="linked", limit=500)
    check("linked 筛选只含已配置", all(row["has_url"] for row in only_linked["items"]))

    # 「校招岗位 N」要能落到集团下属公司：集团名本身在岗位库里往往没有岗位
    from app import jobs  # noqa: E402

    group = next((row for row in listing["items"] if len(row["pool_keys"]) > 1), None)
    check("存在多单位集团", group is not None)
    if group:
        # 一次取全该集团的公司，别用分页上限把尾部公司截掉再比总数
        scoped = jobs.company_rows(keys=group["pool_keys"], limit=len(group["pool_keys"]))
        check("keys 限定公司范围", scoped["total"] == len(group["pool_keys"]),
              f"{scoped['total']} != {len(group['pool_keys'])}")
        check("keys 岗位合计与入口一致",
              sum(item["job_count"] for item in scoped["items"]) == group["job_count"],
              f"{sum(item['job_count'] for item in scoped['items'])} != {group['job_count']}")
        plain = jobs.company_rows(keyword="不存在的企业名XYZ", limit=5)
        check("无关键词时不串组", plain["total"] == 0)

    # 打分：带简历时每行挂最高匹配岗位，排序按分数降序；不带简历时不能残留分数
    from app import db  # noqa: E402

    resumes = db.list_resumes()
    if resumes:
        data = db.get_resume(resumes[0]["id"])["data"]
        plain = portals.listing(limit=500)
        scored = portals.listing(limit=500, data=data)
        check("带简历时 scored=True", scored["scored"] is True)
        check("不带简历时 scored=False", plain["scored"] is False)
        check("不带简历不带分数", all(row.get("match") is None for row in plain["items"]))
        with_jobs = [row for row in scored["items"] if row["job_count"]]
        check("有岗位的国企都有匹配分", all(row.get("match") for row in with_jobs))
        no_jobs = [row for row in scored["items"] if not row["job_count"]]
        check("无岗位的国企不带分数", all(row.get("match") is None for row in no_jobs))
        scores = [(row.get("match") or {}).get("score") for row in scored["items"]]
        ranked = [s for s in scores if s is not None]
        check("按匹配分降序", ranked == sorted(ranked, reverse=True), str(ranked[:8]))
        # 分数不能写回缓存：先带简历查一次，再不带简历查，必须干净
        again = portals.listing(limit=500)
        check("评分不污染缓存", all(row.get("match") is None for row in again["items"]))
        # 与「按公司」视图同口径：入口分数等于该集团下属公司的最高分
        group = next((row for row in scored["items"] if len(row["pool_keys"]) > 1), None)
        if group:
            scoped = jobs.company_rows(keys=group["pool_keys"], data=data, limit=60)
            best = max((item["best"] for item in scoped["items"] if item.get("best")),
                       key=lambda item: item["score"], default=None)
            check("入口分数与公司视图一致",
                  bool(best) and best["score"] == (group.get("match") or {}).get("score"),
                  f"{best} vs {group.get('match')}")
    else:
        print("跳过打分用例：简历库为空")

    # 写回：用临时配置，避免测试把真配置改了
    tmp = Path(tempfile.mkdtemp(prefix="soe-portals-"))
    clone = tmp / "soe-portals.json"
    shutil.copyfile(real, clone)
    original = portals.CONFIG_PATH
    portals.CONFIG_PATH = clone
    portals._CACHE.update(key="", rows=None)
    try:
        portals.set_link("测试企业（回归用）", "https://example.com/campus")
        reloaded = portals.load_config()
        saved = next((e for e in reloaded["entries"] if e["name"] == "测试企业（回归用）"), None)
        check("新增链接写入配置", bool(saved) and saved["url"] == "https://example.com/campus")
        check("新增条目带 match 词", bool(saved) and saved["match"] == ["测试企业（回归用）"])
        listing2 = portals.listing(limit=500)
        check("新增条目进入列表", any(row["name"] == "测试企业（回归用）" and row["has_url"]
                                for row in listing2["items"]))

        for bad in ("javascript:alert(1)", "ftp://example.com", "example.com", "https://"):
            try:
                portals.set_link("测试企业（回归用）", bad)
            except ValueError:
                ok = True
            else:
                ok = False
            check(f"拒绝非法网址 {bad}", ok)

        portals.clear_link(saved["id"])
        cleared = portals.listing(limit=500)
        row = next((item for item in cleared["items"] if item["name"] == "测试企业（回归用）"), None)
        check("清除后回到未配置", bool(row) and not row["has_url"])
        check("清除不删条目", row is not None)
    finally:
        portals.CONFIG_PATH = original
        portals._CACHE.update(key="", rows=None)
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项：" + "、".join(FAILS))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
