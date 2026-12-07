# -*- coding: utf-8 -*-
"""要点体检：只读，列出「疑似被换行切断」的要点，不修改任何数据。

为什么只读：
- 正确做法是「重新解析源文件」（`POST /api/resumes/{id}/reparse`）：解析时原文里的项目符号
  （● • ·）还在，能准确区分「换行续写」和「新的一条」。
- 落到库里的文本已经没有符号了，纯文本规则分不开这两种。实测反例：
  张涛「…分析传力杆直径/长度、」+「、排列方式…」是换行；
  张伟「…提升单帧处理效率」（44 字，正好等于该条目栏宽）+「配合算法与测试团队…」是两条。
  两者长度特征完全一样，任何长度/标点阈值都会误伤其中一个。

用法：
    .venv\\Scripts\\python.exe scripts\\check_bullets.py
    .venv\\Scripts\\python.exe scripts\\check_bullets.py --resume 7ac9b6962f20
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import db  # noqa: E402

SEAM_START = "、，,；;：:。）」』"
TERMINAL = "。！？；;!?…"


def suspects(bullets: list[str]) -> list[tuple[int, str, str]]:
    """返回（序号，原因，文本）。"""
    out: list[tuple[int, str, str]] = []
    if not bullets:
        return out
    width = max(len(b) for b in bullets)
    for i, raw in enumerate(bullets):
        text = str(raw or "").strip()
        if not text:
            continue
        if text[0] in SEAM_START:
            out.append((i, "以标点开头", text))
            continue
        if not text.endswith(tuple(TERMINAL)) and width >= 45 and len(text) >= width - 5:
            out.append((i, "顶到栏宽却没句末标点", text))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--resume", default="", help="只看某一份简历")
    args = ap.parse_args()

    items = db.list_resumes()
    if args.resume:
        items = [x for x in items if x["id"] == args.resume]

    total = 0
    for brief in items:
        item = db.get_resume(brief["id"])
        if not item:
            continue
        hits = []
        for sec in item["data"].get("sections") or []:
            if sec.get("type") != "entries":
                continue
            for entry in sec.get("entries") or []:
                for i, why, text in suspects(entry.get("bullets") or []):
                    hits.append((sec.get("title", ""), entry.get("header", "")[:18], why, text))
        if not hits:
            continue
        total += len(hits)
        print(f"\n[{item['name'][:16]}] {item['id']}  疑似 {len(hits)} 条")
        for title, header, why, text in hits:
            print(f"  · {title} / {header}  ← {why}")
            print(f"    {text[:72]}")

    if not total:
        print("没有发现疑似被切断的要点。")
    else:
        print(f"\n共 {total} 条。修法：POST /api/resumes/<id>/reparse（会先备份），不要在文本上猜着合并。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
