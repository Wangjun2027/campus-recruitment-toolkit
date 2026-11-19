"""一条命令跑完全部脚本测试。

用法：
    .venv\\Scripts\\python.exe scripts\\run_tests.py            # 全部
    .venv\\Scripts\\python.exe scripts\\run_tests.py matching   # 只跑名字含 matching 的
    .venv\\Scripts\\python.exe scripts\\run_tests.py --list     # 列出会跑哪些

退出码：0 全过；1 有失败（失败脚本的完整输出会打出来）。
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
PY = sys.executable
TIMEOUT = 900  # 单脚本上限，防止某个抓取类用例把整轮拖死


def discover() -> list[Path]:
    return sorted(p for p in (BASE / "scripts").glob("test_*.py") if p.is_file())


def main(argv: list[str]) -> int:
    if "--list" in argv:
        for path in discover():
            print(path.name)
        return 0
    targets = discover()
    filters = [a for a in argv if not a.startswith("-")]
    if filters:
        targets = [p for p in targets if any(f in p.stem for f in filters)]
    if not targets:
        print("没有匹配的测试脚本")
        return 1

    results: list[tuple[str, str, float, str]] = []
    for path in targets:
        print(f"\n=== {path.name} ===", flush=True)
        started = time.perf_counter()
        try:
            proc = subprocess.run(
                [PY, str(path)], cwd=str(BASE), capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=TIMEOUT,
            )
            spent = time.perf_counter() - started
            output = (proc.stdout or "") + (proc.stderr or "")
            ok = proc.returncode == 0
            print(output.rstrip()[-4000:] if output else "(无输出)")
            print(f"--- {'PASS' if ok else 'FAIL'} {path.name} {spent:.1f}s ---")
            results.append((path.name, "PASS" if ok else f"FAIL({proc.returncode})", spent, output))
        except subprocess.TimeoutExpired:
            spent = time.perf_counter() - started
            print(f"--- TIMEOUT {path.name} {spent:.1f}s ---")
            results.append((path.name, "TIMEOUT", spent, ""))

    passed = sum(1 for _, status, _, _ in results if status == "PASS")
    print("\n===== 汇总 =====")
    for name, status, spent, _ in results:
        print(f"  {status:10s} {name:28s} {spent:6.1f}s")
    print(f"共 {len(results)} 个脚本：通过 {passed}，失败 {len(results) - passed}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
