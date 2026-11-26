"""匹配回归测试：教育经历抽专业 + 岗位池打分口径。

用法：
    .venv\\Scripts\\python.exe scripts\\test_matching.py

复现 2026-11-17 的误判：教育栏写「长沙理工大学 / 本科」，真正的专业「交通运输」
写在首条要点「交通学院 / 交通运输」。旧逻辑把学校名当专业，岗位要求里的「理工类」
归一成「理工」后正好落在「长沙理工大学」，跨专业的软件工程师岗被打成 76 分强匹配。
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import jobs  # noqa: E402


def resume(header: str, bullets: list[str], city: str = "") -> dict:
    return {
        "basics": {"name": "测试", "city": city},
        "sections": [{
            "title": "教育经历",
            "entries": [{"header": header, "meta": "2023/10 - 至今", "bullets": bullets}],
        }],
    }


# 岗位要求取自截图里那条「软件工程师」，没填简历前是 76 分强匹配
SOFTWARE_JOB = {
    "title": "软件工程师",
    "company": "广东申菱环境系统股份有限公司",
    "majors": "信息工程、人工智能、软件工程、理工类、供应链等相关专业",
    "degree": "硕士/本科",
    "city": "", "require": "", "descript": "", "keywords": "",
}


def main() -> int:
    wrong = []

    def check(name: str, got, want):
        if got != want:
            wrong.append(f"{name}: 期望 {want!r}，实际 {got!r}")

    check("学校 / 学历 + 要点里的专业",
          jobs.resume_major(resume("长沙理工大学 / 本科", ["交通学院 / 交通运输", "GPA：3.28/4"])),
          "交通运输")
    check("竖线后的专业 + 学历",
          jobs.resume_major(resume("福州大学（双一流 211） 土木工程学院 | 土木工程硕士", [])),
          "土木工程")
    check("学校和专业挤在同一段",
          jobs.resume_major(resume("对外经济贸易大学（211） 应用数学 | 硕士", [])),
          "应用数学")
    check("要点里没有专业时留空", jobs.resume_major(resume("长沙理工大学 / 本科", ["担任班长 / 团支书"])), "")

    check("学校名不参与命中", jobs.major_match_items("长沙理工大学", ["理工类"]), ([], []))
    check("交通运输 vs 软件工程 + 理工类",
          jobs.major_match_items("交通运输", ["信息工程", "软件工程", "理工类"]),
          ([], ["理工类"]))
    check("不限专业归一成空列表", jobs.job_major_items("不限专业"), [])

    # ---- 硕士岗优先：学历门槛与简历一致时加分排序，本科岗不再和硕士岗同分 ----
    master = resume("长沙理工大学 | 土木工程硕士", [], city="长沙")
    check("简历识别硕士", jobs.resume_degree(master)[1], "硕士")
    base_master_job = {
        "title": "结构工程师", "company": "测试公司", "majors": "土木工程",
        "city": "长沙", "require": "", "descript": "", "keywords": "",
    }
    exact = jobs.match_one(master, {**base_master_job, "degree": "硕士及以上"})
    preferred = jobs.match_one(master, {**base_master_job, "degree": "本科,硕士"})
    over = jobs.match_one(master, {**base_master_job, "degree": "本科及以上"})
    check("硕士岗 fit", exact["degree_fit"], "exact")
    check("硕士岗加分", exact["degree_bonus"], 10)
    check("本科可投岗 fit", over["degree_fit"], "over")
    check("本科可投岗不加分", over["degree_bonus"], 0)
    check("本科/硕士岗 fit", preferred["degree_fit"], "preferred")
    check("本科/硕士岗加分", preferred["degree_bonus"], 4)
    if not (exact["score"] > preferred["score"] > over["score"]):
        wrong.append(f"硕士岗排序不对：exact={exact['score']} preferred={preferred['score']} over={over['score']}")
    check("同分时硕士岗优先",
          jobs.rank_one({**base_master_job, "degree": "硕士及以上"}, jobs.resume_context(master))["degree_priority"], 2)

    soft = jobs.match_one(master, {**base_master_job, "degree": "硕士优先"})
    check("硕士优先不抬门槛", next(g for g in soft["gates"] if g["name"] == "学历")["status"], "unknown")
    check("硕士优先仍加排序分", soft["degree_bonus"], 4)
    check("硕士优先不算门槛不通过", soft["verdict"]["key"], "strong")

    too_high = jobs.match_one(master, {**base_master_job, "degree": "博士"})
    check("博士岗硕士不能投", too_high["verdict"]["key"], "blocked")
    check("博士岗不加分", too_high["degree_bonus"], 0)

    check("本科简历不触发硕士加分",
          jobs._degree_fit("本科,硕士", "required", 2, 2), ("exact", 0))

    data = resume("长沙理工大学 / 本科", ["交通学院 / 交通运输", "GPA：3.28/4"])
    result = jobs.match_one(data, SOFTWARE_JOB)
    gate = next(g for g in result["gates"] if g["name"] == "专业")
    check("软件工程师岗位的专业门槛状态", gate["status"], "unknown")
    check("门槛行只显示待确认的大类", gate["requirement"], "理工类")
    if result["score"] >= 60 or result["verdict"]["key"] == "strong":
        wrong.append(f"软件工程师岗位仍被抬成 {result['score']} 分 {result['verdict']['label']}")

    unlimited = jobs.match_one(data, {**SOFTWARE_JOB, "majors": "不限专业"})
    gate = next(g for g in unlimited["gates"] if g["name"] == "专业")
    check("不限专业按通过处理", gate["status"], "pass")

    # 缺失值语义：库内 24.5% 岗位没填专业、3.1% 没填学历、8.7% 没填城市，
    # 这些是「没有数据」，不是「不限」，不能再给正分。
    blank = {**SOFTWARE_JOB, "majors": "", "degree": "", "city": "",
             "keywords": "", "require": "", "descript": ""}
    blank_result = jobs.match_one(data, blank)
    blank_gates = {g["name"]: g for g in blank_result["gates"]}
    check("专业缺失不判通过", blank_gates["专业"]["status"], "unknown")
    check("专业缺失写明未提供", blank_gates["专业"]["requirement"], "未提供")
    check("学历缺失不判通过", blank_gates["学历"]["status"], "unknown")
    check("工作地缺失不判通过", blank_gates["工作地"]["status"], "unknown")
    if blank_result["score"] >= 60:
        wrong.append(f"全缺失岗位仍给出 {blank_result['score']} 分，缺失被当成了加分")
    check("覆盖度统计", blank_result["coverage"]["total"], 4)
    if blank_result["coverage"]["percent"] >= 100:
        wrong.append("全缺失岗位的覆盖度仍报 100%")

    # 城市归一：库内「长沙」2 条、「长沙市」1671 条、「全国」1665 条
    check("城市归一 长沙市", jobs.normalize_city("长沙市")["cities"], ["长沙"])
    check("城市归一 多城市", jobs.normalize_city("长沙、武汉")["cities"], ["长沙", "武汉"])
    check("全国识别", jobs.normalize_city("全国")["nationwide"], True)
    check("区级地址保留可匹配", jobs.city_match("长沙", "长沙市岳麓区")[0], "pass")

    job_cs = {**SOFTWARE_JOB, "majors": "不限专业", "degree": "不限学历", "city": "长沙市"}
    cs_data = resume("长沙理工大学 / 本科", ["交通学院 / 交通运输"], city="长沙")
    cs_gate = next(g for g in jobs.match_one(cs_data, job_cs)["gates"] if g["name"] == "工作地")
    check("长沙 vs 长沙市", cs_gate["status"], "pass")
    check("简历写长沙市、岗位写长沙",
          jobs.city_match("长沙市", "长沙")[0], "pass")

    nationwide = jobs.match_one(cs_data, {**job_cs, "city": "全国"})
    gate = next(g for g in nationwide["gates"] if g["name"] == "工作地")
    check("全国岗位不再判异地", gate["status"], "pass")
    other = jobs.match_one(cs_data, {**job_cs, "city": "武汉市"})
    gate = next(g for g in other["gates"] if g["name"] == "工作地")
    check("异地仍判待确认", gate["status"], "unknown")

    # ---- 门槛顺序：学历 → 专业 → 英语四六级 → 其他（工作地） ----
    def with_english(text: str) -> dict:
        data = resume("长沙理工大学 / 本科", ["交通学院 / 交通运输"])
        data["sections"].append({"title": "技能证书", "type": "text", "text": text})
        return data

    en_job = {**SOFTWARE_JOB, "majors": "交通运输、交通工程", "degree": "本科",
              "city": "长沙市", "require": "英语六级，能读写英文技术文档"}
    six_data = with_english("英语六级 512；CET-6")
    four_data = with_english("英语四级 486；CET-4")

    six = jobs.match_one(six_data, en_job)
    four = jobs.match_one(four_data, en_job)
    check("六级过六级门槛",
          next(g for g in six["gates"] if g["name"] == "英语")["status"], "pass")
    check("四级卡在六级门槛",
          next(g for g in four["gates"] if g["name"] == "英语")["status"], "fail")
    check("英语门槛失败即不通过", four["verdict"]["key"], "blocked")
    check("门槛顺序固定",
          [g["name"] for g in six["gates"]][:3], ["学历", "专业", "英语"])

    soft = jobs.match_one(four_data, {**en_job, "require": "英语六级优先"})
    check("「优先」不算门槛", [g["name"] for g in soft["gates"]].count("英语"), 0)
    blank_en = jobs.match_one(resume("长沙理工大学 / 本科", ["交通学院 / 交通运输"]), en_job)
    check("简历未写四六级只标待确认",
          next(g for g in blank_en["gates"] if g["name"] == "英语")["status"], "unknown")

    # 专业明确限了而简历不在其中 → 硬门槛不通过；大类对不上仍只标待确认
    mismatch_job = {**en_job, "majors": "软件工程、计算机科学与技术", "require": ""}
    mismatch = jobs.match_one(six_data, mismatch_job)
    check("专业不符按不通过处理",
          next(g for g in mismatch["gates"] if g["name"] == "专业")["status"], "fail")
    check("专业不符不通过判定", mismatch["verdict"]["key"], "blocked")

    # ---- 岗位页排序：默认最新优先，门槛不过/已散场沉底 ----
    today = date(2026, 11, 26)
    check("日期距离：今天", jobs._day_distance("2026-11-26", today), 0)
    check("日期距离：两个月前", jobs._day_distance("2026-09-26", today), 61)
    check("日期距离：未来场次", jobs._day_distance("2026-12-18", today), 22)
    check("日期距离：缺失", jobs._day_distance("", today), jobs._DATE_FAR)
    # (id, 分数, 学历优先, 日期距离, 门槛不过, 已散场)
    rows = [
        (1, 90, 2, 70, False, False),   # 高分但两个月前
        (2, 55, 0, 1, False, False),    # 低分但很近
        (3, 80, 2, 3, True, False),     # 门槛不过
        (4, 55, 0, 1, False, True),     # 已散场
    ]
    check("最新优先把近的岗位放前面", jobs._ranked_ids(list(rows), "fresh"), [2, 1, 4, 3])
    check("匹配分优先仍按分数", jobs._ranked_ids(list(rows), "score"), [1, 2, 4, 3])

    if wrong:
        print("匹配回归测试失败：")
        for item in wrong:
            print("  -", item)
        return 1
    print("匹配回归测试通过：专业抽取、学校名隔离、大类待确认、不限语义、缺失语义、城市归一、门槛顺序（学历→专业→四六级）、硕士岗优先、岗位页最新优先排序")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
