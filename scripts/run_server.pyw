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
import time
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
DATA_DIR = BASE / "data"
PORT_FILE = DATA_DIR / "port.txt"
LOG = DATA_DIR / "server.log"
DEFAULT_PORT = 8765


def _healthy(port: int, timeout: float = 1.5) -> bool:
    """端口上是不是本工作台：/api/health 返回 app 标记才算，避免误认别的服务。

    先做 TCP 探测：没人监听的端口连接会被立刻拒绝，不必等 HTTP 超时。
    旧版超时 0.8s 只试一次：服务端在做全池打分时会短暂抢不到 GIL，health 可能
    几百毫秒到几秒才返回，这里判成「没在运行」就会再起一个实例，实际有两个服务
    分别占着 8765/8766。改成多试几次，宁可多等两秒也不重复起进程。
    """
    if not _port_busy(port):
        return False
    for _ in range(2):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health",
                                        timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            if payload.get("app") == "resume-workbench":
                return True
        except Exception:
            pass
        time.sleep(0.2)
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
    t0 = time.perf_counter()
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

    os.chdir(BASE)
    sys.path.insert(0, str(BASE))
    log = open(LOG, "a", encoding="utf-8", buffering=1)
    sys.stdout = log
    sys.stderr = log
    print(f"\n===== 启动 {BASE} : http://127.0.0.1:{port} =====")
    print(f"[boot] 端口检测完成 {time.perf_counter() - t0:.2f}s")

    import uvicorn

    # 先把 app.main 的导入（实测约 1.8s）做完再写 port.txt。
    # 旧顺序是「写端口 → 导入 → 监听」，run.bat 看到文件就开浏览器，
    # 中间这两三秒浏览器只能拿到连接被拒，表现为「有时候打不开 / 不允许访问」。
    from app.main import app as fastapi_app

    print(f"[boot] 应用导入完成 {time.perf_counter() - t0:.2f}s")
    PORT_FILE.write_text(str(port), "utf-8")
    uvicorn.run(fastapi_app, host="127.0.0.1", port=port, log_level="info")


if __name__ == "__main__":
    main()
