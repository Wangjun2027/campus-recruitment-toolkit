# -*- coding: utf-8 -*-
"""用本机 Chrome / Edge 的无头模式把 /print.html 打成 A4 PDF。

为什么不自己排 PDF：
- 屏幕预览、PDF、Word 必须共用同一套几何，否则「预览好看、导出变形」永远修不完；
- 浏览器已经是本机最可靠的排版引擎（字体回退、连字、避头尾都成熟），
  Chrome 的 print-to-pdf 输出的就是预览那一份 DOM + CSS，不需要第二套实现。
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class PdfError(RuntimeError):
    """PDF 生成失败（找不到浏览器、超时、Chrome 没写出文件）。"""


def _candidates() -> list[Path]:
    env = os.environ
    roots = [
        env.get("PROGRAMFILES", r"C:\Program Files"),
        env.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
        env.get("LOCALAPPDATA", ""),
    ]
    rel = [
        r"Google\Chrome\Application\chrome.exe",
        r"Microsoft\Edge\Application\msedge.exe",
    ]
    out: list[Path] = []
    for root in roots:
        if not root:
            continue
        for r in rel:
            out.append(Path(root) / r)
    return out


def find_browser() -> str:
    for path in _candidates():
        if path.exists():
            return str(path)
    raise PdfError("没找到 Chrome 或 Edge。装一个，或直接把 /print.html 用浏览器「打印成 PDF」。")


def render(url: str, timeout: int = 90) -> bytes:
    exe = find_browser()
    with tempfile.TemporaryDirectory(prefix="wb-pdf-") as tmp:
        out = Path(tmp) / "resume.pdf"
        profile = Path(tmp) / "profile"
        cmd = [
            exe,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-sync",
            "--hide-scrollbars",
            "--no-pdf-header-footer",
            "--print-to-pdf-no-header",
            "--run-all-compositor-stages-before-draw",
            f"--user-data-dir={profile}",
            "--virtual-time-budget=8000",
            f"--print-to-pdf={out}",
            url,
        ]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW,
            )
        except subprocess.TimeoutExpired as exc:
            raise PdfError(f"打印超时（{timeout}s），简历可能过长或浏览器被占用") from exc
        if not out.exists() or out.stat().st_size < 1024:
            detail = (proc.stderr or b"").decode("utf-8", "replace").strip()[-600:]
            raise PdfError("浏览器没有输出 PDF" + (f"：{detail}" if detail else ""))
        return out.read_bytes()
