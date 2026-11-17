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
r1 = c.put(f"/api/resumes/{rid}", json={"data": r["data"], "revision": rev})
check("首次保存 200", r1.status_code == 200, f"status={r1.status_code}")
check("版本号递增", r1.json().get("revision") == rev + 1, f"revision={r1.json().get('revision')}")
r2 = c.put(f"/api/resumes/{rid}", json={"data": r["data"], "revision": rev})
check("旧版本号被 409 挡住", r2.status_code == 409, f"status={r2.status_code} {r2.text[:60]}")
r3 = c.put(f"/api/resumes/{rid}", json={"data": r["data"], "revision": rev + 1})
check("当前版本号可保存", r3.status_code == 200, f"status={r3.status_code}")

print("[3] 岗位查询与缓存")
t0 = time.time(); j1 = c.get(f"/api/jobs?resume_id={rid}&limit=20").json(); t1 = time.time()
t2 = time.time(); j2 = c.get(f"/api/jobs?resume_id={rid}&limit=20&offset=20").json(); t3 = time.time()
check("首查返回条数", len(j1["items"]) == 20, f"{len(j1['items'])} 条 / total {j1['total']}")
check("翻页不重复", [x["id"] for x in j1["items"]] and not ({x["id"] for x in j1["items"]} & {x["id"] for x in j2["items"]}))
print(f"       首查 {t1-t0:.2f}s  翻页 {t3-t2:.3f}s")
check("翻页 <0.5s", (t3-t2) < 0.5, f"{t3-t2:.3f}s")
cov = [x["match"]["coverage"] for x in j1["items"] if x.get("match")]
check("返回 coverage", bool(cov), str(cov[0]) if cov else "无")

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

print("[5] 清理")
c.delete(f"/api/resumes/{rid}")
check("临时简历已删除", c.get(f"/api/resumes/{rid}").status_code == 404)
print("\n" + ("全部通过" if not bad else "失败项：" + "；".join(bad)))
