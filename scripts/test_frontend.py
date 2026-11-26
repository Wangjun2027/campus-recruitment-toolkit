"""运行前端关键回归；Node 只用于开发测试，页面运行不需要 Node。"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def main() -> int:
    node = shutil.which("node")
    if not node:
        print("SKIP：未安装 Node，未执行前端函数回归")
        return 0
    script = BASE / "scripts" / "test_frontend_regressions.js"
    return subprocess.run([node, str(script)], cwd=BASE).returncode


if __name__ == "__main__":
    raise SystemExit(main())
