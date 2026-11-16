import os
import sys
from pathlib import Path

BASE = Path(r"<仓库根目录>\简历工作台")
LOG = BASE / "data" / "server.log"

os.chdir(BASE)
sys.path.insert(0, str(BASE))
log = open(LOG, "a", encoding="utf-8", buffering=1)
sys.stdout = log
sys.stderr = log

import uvicorn

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8765, log_level="info")
