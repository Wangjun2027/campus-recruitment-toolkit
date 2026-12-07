# -*- coding: utf-8 -*-
"""原子文件写入与小 JSON 读取。

直接 open(path, "w") 时若进程被杀（关机、任务管理器、断电），data.json / index.html
会留下半截内容，页面直接白屏。先写 .tmp 再 os.replace，保证读到的永远是完整文件。
"""

import json
import os
import time


def _write_text(path, text):
    tmp = path + ".tmp"
    for attempt in range(3):
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            os.replace(tmp, path)
            return
        except OSError:
            if attempt < 2:
                time.sleep(0.2)
    # 目标文件被其它程序占用（Windows 不允许替换）时退回直接覆盖，至少有内容
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    try:
        os.remove(tmp)
    except OSError:
        pass


def _write_json(path, obj):
    _write_text(path, json.dumps(obj, ensure_ascii=False, indent=2))


def _load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            value = json.load(f)
        return value if isinstance(value, type(default)) else default
    except (OSError, ValueError, TypeError):
        return default
