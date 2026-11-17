"""启动简历工作台。

- 路径不再写死：项目根目录由本文件位置推出，换盘符/换机器不用改代码；
- 端口不再写死 8765：被别的程序占用时自动换到 8766 起的空闲端口，并把实际端口
  写入 data/port.txt，run.bat 按这个文件打开浏览器；
- 本工作台已经在跑时不重复起进程（旧版会直接崩在 WinError 10048，浏览器还连到旧进程）。
"""
import json
import os
import socket
import sys
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
DATA_DIR = BASE / "data"
PORT_FILE = DATA_DIR / "port.txt"
LOG = DATA_DIR / "server.log"
DEFAULT_PORT = 8765


def _healthy(port: int) -> bool:
    """端口上是不是本工作台：/api/health 返回 app 标记才算，避免误认别的服务。"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return payload.get("app") == "resume-workbench"
    except Exception:
        return False


def _port_busy(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _running_port() -> int:
    """先看上次写的端口，再看默认端口；在跑就复用。"""
    candidates: list[int] = []
    if PORT_FILE.exists():
        try:
            candidates.append(int(PORT_FILE.read_text("utf-8").strip()))
        except ValueError:
            pass
    if DEFAULT_PORT not in candidates:
        candidates.append(DEFAULT_PORT)
    for port in candidates:
        if _healthy(port):
            return port
    return 0


def _free_port(start: int) -> int:
    for port in range(start, start + 21):
        if not _port_busy(port):
            return port
    raise SystemExit(f"{start}–{start + 20} 端口全被占用，无法启动")


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    running = _running_port()
    if running:
        PORT_FILE.write_text(str(running), "utf-8")
        print(f"工作台已在运行：http://127.0.0.1:{running}（要加载新代码请先跑 stop.bat）")
        return

    preferred = int(os.environ.get("PORT", DEFAULT_PORT))
    port = preferred if not _port_busy(preferred) else _free_port(preferred + 1)
    if port != preferred:
        print(f"端口 {preferred} 被占用，改用 {port}")
    PORT_FILE.write_text(str(port), "utf-8")

    os.chdir(BASE)
    sys.path.insert(0, str(BASE))
    log = open(LOG, "a", encoding="utf-8", buffering=1)
    sys.stdout = log
    sys.stderr = log
    print(f"\n===== 启动 {BASE} : http://127.0.0.1:{port} =====")

    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=port, log_level="info")


if __name__ == "__main__":
    main()
