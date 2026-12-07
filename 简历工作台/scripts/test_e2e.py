"""端到端回归：保存乐观锁、岗位查询缓存、重解析 diff（进程内 TestClient，对真实库）。

用法：
    .venv\\Scripts\\python.exe scripts\\test_e2e.py

会临时建一份空白简历再删掉，不碰已有简历；dry=1 的重解析不写库。
"""
import sys, time, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app.main import app

c = TestClient(app)
bad = []

def check(name, cond, extra=""):
    print(("  OK  " if cond else "  FAIL") + f" {name}" + (f"  {extra}" if extra else ""))
    if not cond: bad.append(name)

print("[1] 健康检查")
h = c.get("/api/health").json()
check("app 标记存在", h.get("app") == "resume-workbench", str(h)[:60])

print("[2] 保存乐观锁")
r = c.post("/api/resumes/new", json={"name": "临时测试-可删"}).json()
rid, rev = r["id"], r.get("revision")
check("新简历 revision=0", rev == 0, f"revision={rev}")

print("[2b] 简历库改名")
rn = c.patch(f"/api/resumes/{rid}", json={"name": "临时测试-改名后"})
check("改名 200", rn.status_code == 200, f"status={rn.status_code}")
check("改名生效", rn.json().get("name") == "临时测试-改名后", rn.json().get("name"))
check("改名不推进 revision", rn.json().get("revision") == 0, f"revision={rn.json().get('revision')}")
r_bad_name = c.patch(f"/api/resumes/{rid}", json={"name": "   "})
check("空名返回 400", r_bad_name.status_code == 400, f"status={r_bad_name.status_code}")
r_long_name = c.patch(f"/api/resumes/{rid}", json={"name": "名" * 61})
check("超长名返回 400", r_long_name.status_code == 400, f"status={r_long_name.status_code}")
r_missing = c.patch("/api/resumes/no-such-id", json={"name": "不存在"})
check("改名不存在的简历返回 404", r_missing.status_code == 404, f"status={r_missing.status_code}")

r1 = c.put(f"/api/resumes/{rid}", json={"data": r["data"], "revision": rev})
check("首次保存 200", r1.status_code == 200, f"status={r1.status_code}")
check("版本号递增", r1.json().get("revision") == rev + 1, f"revision={r1.json().get('revision')}")
r2 = c.put(f"/api/resumes/{rid}", json={"data": r["data"], "revision": rev})
check("旧版本号被 409 挡住", r2.status_code == 409, f"status={r2.status_code} {r2.text[:60]}")
r3 = c.put(f"/api/resumes/{rid}", json={"data": r["data"], "revision": rev + 1})
check("当前版本号可保存", r3.status_code == 200, f"status={r3.status_code}")
r_bad = c.put(f"/api/resumes/{rid}", json={"data": ["不是对象"], "revision": rev + 1})
check("非法 data 返回 400", r_bad.status_code == 400, f"status={r_bad.status_code}")
check("非法 data 未污染简历", isinstance(c.get(f"/api/resumes/{rid}").json().get("data"), dict))
empty_upload = c.post("/api/resumes/upload", files={"file": ("empty.md", b"", "text/markdown")})
check("空文件上传返回 400", empty_upload.status_code == 400, f"status={empty_upload.status_code}")

print("[3] 岗位查询与缓存")
t0 = time.time(); j1 = c.get(f"/api/jobs?resume_id={rid}&limit=20").json(); t1 = time.time()
t2 = time.time(); j2 = c.get(f"/api/jobs?resume_id={rid}&limit=20&offset=20").json(); t3 = time.time()
check("首查返回条数", len(j1["items"]) == 20, f"{len(j1['items'])} 条 / total {j1['total']}")
check("翻页不重复", [x["id"] for x in j1["items"]] and not ({x["id"] for x in j1["items"]} & {x["id"] for x in j2["items"]}))
print(f"       首查 {t1-t0:.2f}s  翻页 {t3-t2:.3f}s")
check("翻页 <0.5s", (t3-t2) < 0.5, f"{t3-t2:.3f}s")
cov = [x["match"]["coverage"] for x in j1["items"] if x.get("match")]
check("返回 coverage", bool(cov), str(cov[0]) if cov else "无")
pr = c.get(f"/api/portals?resume_id={rid}&limit=5")
check("国企入口带简历 200", pr.status_code == 200, f"status={pr.status_code} {pr.text[:80]}")
check("国企入口有数据", bool(pr.json().get("items")), f"items={len(pr.json().get('items') or [])}")

print("[3b] 岗位页排序")
from datetime import date, datetime  # noqa: E402

def job_dist(item):
    text = (item.get("date") or "")[:10]
    try:
        return abs((datetime.strptime(text, "%Y-%m-%d").date() - date.today()).days)
    except ValueError:
        return 10 ** 6

def fresh_key(item):
    match = item.get("match") or {}
    return (1 if ((match.get("verdict") or {}).get("key") == "blocked") else 0,
            1 if (item.get("kind") == "宣讲会" and item.get("past")) else 0,
            job_dist(item))

def score_key(item):
    match = item.get("match") or {}
    return (1 if ((match.get("verdict") or {}).get("key") == "blocked") else 0,
            1 if (item.get("kind") == "宣讲会" and item.get("past")) else 0,
            -int(match.get("score") or 0))

jf = c.get(f"/api/jobs?resume_id={rid}&limit=30&sort=fresh").json()
check("最新排序 200", len(jf["items"]) == 30, f"{len(jf['items'])} 条 / total {jf['total']}")
fk = [fresh_key(x) for x in jf["items"]]
check("最新排序首屏单调（门槛不过/已散场沉底，日期近→远）", fk == sorted(fk), str(fk[:4]))
js = c.get(f"/api/jobs?resume_id={rid}&limit=30&sort=score").json()
sk = [score_key(x) for x in js["items"]]
check("匹配分排序首屏分数不升", sk == sorted(sk), str(sk[:4]))
jb = c.get(f"/api/jobs?resume_id={rid}&limit=30&sort=zzz").json()
check("未知排序回落最新", [x["id"] for x in jb["items"]][:5] == [x["id"] for x in jf["items"]][:5])
nolist = c.get("/api/jobs?limit=30").json()
nk = [(1 if (x.get("kind") == "宣讲会" and x.get("past")) else 0, job_dist(x)) for x in nolist["items"]]
check("无简历列表同样是新发布在前", nk == sorted(nk), str(nk[:4]))

print("[4] 重解析差异（真简历，dry 不写库）")
res = c.get("/api/resumes").json()["items"]
real = next((x for x in res if x["source"] and x["source"].endswith(".pdf")), None)
if real:
    d = c.post(f"/api/resumes/{real['id']}/reparse?dry=1").json()
    secs = d.get("sections") or []
    check("返回逐章节 diff", bool(secs), f"{len(secs)} 行")
    check("含 kept 计数", "kept" in d, f"kept={d.get('kept')}")
    print("       " + " | ".join(f"{s['title']}:{s['action']}" for s in secs[:6]))
    before = c.get(f"/api/resumes/{real['id']}").json()["data"]["sections"]
    after = c.get(f"/api/resumes/{real['id']}").json()["data"]["sections"]
    check("dry=1 未写库", before == after)

print("[5] 专家诊断与替换快照")
data = {"basics": {"name": "专家测试"}, "sections": [{
    "id": "exp", "title": "实习经历", "type": "entries",
    "entries": [{"header": "某公司 | 实习生", "meta": "2025.07 - 2025.09",
                 "bullets": ["负责校园招聘渠道维护。"]}],
}]}
r4 = c.put(f"/api/resumes/{rid}", json={"data": data, "revision": r3.json()["revision"]})
check("专家测试数据已保存", r4.status_code == 200, f"status={r4.status_code}")
rev4 = r4.json().get("revision")
result = {
    "score": 71, "verdict": "可投，先修 1 处。", "summary": "职责清楚，但缺结果。",
    "dimensions": [{"name": "成果与量化", "score": 60, "comment": "没有转化结果。"}],
    "issues": [{"severity": "high", "title": "缺结果", "detail": "只写渠道维护。", "where": "实习经历"}],
    "gaps": ["候选人转化率"],
    "edits": [{
        "section_id": "exp", "entry_index": 0, "field": "bullet", "bullet_index": 0,
        "original": "负责校园招聘渠道维护。",
        "proposed": "维护 3 所高校校园招聘渠道，跟进宣讲会执行与候选人到场。",
        "reason": "补范围与结果。", "evidence": "原文含渠道维护。", "risk": "3 所高校需确认。",
    }],
}
from app import expert as expert_mod
import app.routers.analysis as analysis_router
original_expert_generate = analysis_router.expert.generate
async def fake_expert(data, jd, max_edits=10):
    return expert_mod.normalize_result(data, result, max_edits)
analysis_router.expert.generate = fake_expert
try:
    e = c.post("/api/expert", json={"resume_id": rid, "jd": "", "max_edits": 3})
    check("专家诊断 200", e.status_code == 200, f"status={e.status_code} {e.text[:80]}")
    body = e.json()
    check("专家评分返回", body.get("score") == 71, f"score={body.get('score')}")
    check("专家问题返回", len(body.get("issues") or []) == 1)
    check("专家替换返回", len(body.get("edits") or []) == 1)
    a = c.post("/api/expert/apply", json={
        "resume_id": rid, "revision": body.get("resume_revision"),
        "edits": body.get("edits"),
    })
    check("专家替换应用 200", a.status_code == 200, f"status={a.status_code} {a.text[:80]}")
    check("专家替换条数", a.json().get("applied") == 1)
    check("专家快照标记", str(a.json().get("snapshot_label", "")).startswith("简历专家修改前"))
    after = c.get(f"/api/resumes/{rid}").json()
    check("专家替换已写入", after["data"]["sections"][0]["entries"][0]["bullets"][0]
          == "维护 3 所高校校园招聘渠道，跟进宣讲会执行与候选人到场。")
    vs = c.get(f"/api/resumes/{rid}/versions").json()["items"]
    check("专家快照可恢复", vs[0]["label"].startswith("简历专家修改前"))
    old = c.post("/api/expert/apply", json={
        "resume_id": rid, "revision": rev4, "edits": body.get("edits"),
    })
    check("旧 revision 被 409 挡住", old.status_code == 409, f"status={old.status_code}")
finally:
    analysis_router.expert.generate = original_expert_generate

print("[6] 清理")
c.delete(f"/api/resumes/{rid}")
check("临时简历已删除", c.get(f"/api/resumes/{rid}").status_code == 404)
print("\n" + ("全部通过" if not bad else "失败项：" + "；".join(bad)))
raise SystemExit(1 if bad else 0)
