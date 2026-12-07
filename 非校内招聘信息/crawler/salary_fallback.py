# -*- coding: utf-8 -*-
"""从公告正文里兜底提取薪资。

很多公告不写“薪资：xxx”，而是「薪酬」小标题下面一段叙述，例如：
    3个月试用期，期间本科生5500元/月，硕士研究生6500元/月。
    试用期满后，应届生第一年保底月薪研究生8000元/月，本科生7000元/月。
键值正则匹配不到这类写法，这里按行扫描金额，再结合上下文判断是不是薪资。
"""
from __future__ import annotations

import re

# 金额写法：5000元/月、5000-8000元/月、10~30万/年、8k-12k、年薪10-30万
MONEY = re.compile(
    r"\d{3,6}\s*元?\s*[-~—–－至]\s*\d{3,6}\s*元\s*/\s*月"
    r"|\d{3,6}\s*元\s*/\s*月"
    r"|年薪[^。；\n]{0,24}?\d+(?:\.\d+)?\s*[-~—–－至]\s*\d+(?:\.\d+)?\s*万"
    r"|\d+(?:\.\d+)?\s*[-~—–－至]\s*\d+(?:\.\d+)?\s*万\s*/\s*年"
    r"|(?<![A-Za-z0-9])\d{1,3}(?:\.\d+)?\s*[kK]\s*(?:[-~—–－至]\s*\d{1,3}(?:\.\d+)?\s*[kK])?(?![A-Za-z0-9])"
)

SALARY_CTX = re.compile(r"薪|工资|待遇|收入|报酬")
HEAD = re.compile(r"^(薪酬|薪资|工资|待遇|福利待遇|薪酬待遇|薪资待遇|薪酬福利)")
PREFER = re.compile(r"转正|试用期满|期满后|保底|首年|第一年|应届")
# 金额附近出现这些词，说明不是工资，是注册资本 / 补贴 / 住房之类
SOFT_EXCLUDE = re.compile(
    r"注册资本|注册资金|营业额|销售额|产值|总资产|净资产|营收|经费"
    r"|租金|免租|公寓|住房|购房|安家费|补贴|津贴|奖学金|助学金|学费|借款"
)
HARD_EXCLUDE = re.compile(r"http|https|微信|公众号|详见|点击|链接")
# 整行都在讲福利/住房/补贴，且没有薪资词，基本不是工资
BENEFIT = re.compile(r"补贴|津贴|租金|免租|公寓|住房|购房|安家费|借款|奖学金|助学金")

BULLET = re.compile(r"^[\s\-－—•·●○*※>》」』】\)）、.．]*")
URL = re.compile(r"https?://\S+")


def _clean(line: str) -> str:
    line = URL.sub("", line or "")
    line = BULLET.sub("", line)
    line = re.sub(r"\s+", " ", line).strip(" ：:；;，,。")
    return line


def _has_money(line: str) -> bool:
    """行内有金额，且该金额不是注册资本/补贴/住房之类的数字。"""
    if HARD_EXCLUDE.search(line):
        return False
    if BENEFIT.search(line) and not SALARY_CTX.search(line):
        return False
    for m in MONEY.finditer(line):
        ctx = line[max(0, m.start() - 12):m.end() + 12]
        if SOFT_EXCLUDE.search(ctx):
            continue
        return True
    return False


def _score(line: str, in_section: bool) -> int:
    score = 0
    if SALARY_CTX.search(line):
        score += 3
    elif in_section:
        score += 2
    if PREFER.search(line):
        score += 1
    if re.search(r"元\s*/\s*月|万\s*/\s*年|年薪", line):
        score += 1
    return score


def extract_salary(body: str, limit: int = 60) -> str:
    """返回一句最像薪资的原文摘要；判断不了就返回空串。"""
    lines = [_clean(ln) for ln in (body or "").splitlines()]
    lines = [ln for ln in lines if ln]
    if not lines:
        return ""

    best = None  # (score, index, line)
    # 一、「薪酬 / 薪资待遇 / 工资」小标题后 9 行内的金额
    for i, line in enumerate(lines):
        if not HEAD.search(line):
            continue
        for j in range(i, min(i + 9, len(lines))):
            cand = lines[j]
            if not _has_money(cand):
                continue
            score = _score(cand, True)
            if best is None or score > best[0]:
                best = (score, j, cand)

    # 二、同一行既写金额又写薪资关键词
    for i, line in enumerate(lines):
        if not _has_money(line):
            continue
        if SALARY_CTX.search(line):
            score = _score(line, False) + 1
            if best is None or score > best[0]:
                best = (score, i, line)
        elif best is None and re.search(r"元\s*/\s*月|万\s*/\s*年", line):
            # 三、兜底：明确带“元/月”或“万/年”的金额行
            prev = " ".join(lines[max(0, i - 2):i])
            if SALARY_CTX.search(prev):
                best = (1, i, line)

    if not best:
        return ""
    text = best[2]
    if len(text) > limit:
        text = text[:limit].rstrip("，,、；; ") + "…"
    return text
