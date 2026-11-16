r"""企业名清洗：去掉招聘标题里带进来的口号、标签和“2027届校园招聘”这类尾巴。

只做保守替换：
1. 开头成对的引号口号、`【...】` 标签；
2. 破折号/竖线/冒号两边，只有一边像完整企业名时才取那一边；
3. 结尾的“20XX届/秋招/校园招聘/宣讲会/冲刺专场”等招聘话术。

判定“像企业名”靠法定后缀（公司/集团/银行/医院/学校/研究院/事务所/事业部…）；
拿不准就原样保留，宁可不清也不把人家的法定名称切坏。
"""
from __future__ import annotations

import re

_SUFFIX = (
    "股份有限公司", "有限责任公司", "有限公司", "集团公司", "公司", "集团",
    "银行", "分行", "支行", "医院", "大学", "学院", "学校", "中学", "小学",
    "研究院", "研究所", "设计院", "事务所", "中心", "事业部", "委员会",
    "办公室", "管理局", "局", "厂", "店", "馆", "社", "基地", "农场", "林场",
    "牧场", "矿", "台", "站", "股份", "控股",
)
_QUOTE = re.compile(r'^[\u201c"「『][^」』\u201d"]{1,60}[\u201d"」』]\s*(?:[—–\-·|｜:：]\s*)?')
_TAG = re.compile(r"^【[^】]{1,20}】\s*")
_LABEL = re.compile(
    r"^[（(](?:国企|央企|上市|世界500强|中国500强|500强|线下|线上|宣讲会|双选会|"
    r"校招|秋招|春招|社招|内推|直招|急招|诚聘)[）)]\s*(?:[—–\-·|｜:：]\s*)?"
)
_LEAD_WORD = re.compile(
    r"^(?:宣讲会|双选会|校招|秋招|春招|社招|内推|急招|诚聘|直招|专场招聘)\s*[·:：\-—|｜]\s*"
)
_LEAD_YEAR = re.compile(r"^(?:20\d{2}|2\d)\s*届\s*(?:校园招聘|校招|秋招|春招)?\s*")
_SEP = re.compile(r"[|｜—–\-·:：]")
_TAIL = re.compile(
    r"\s*(?:[（(][^）)]{1,20}[）)])?\s*(?:20\d{2}|2\d)\s*届?\s*年?\s*"
    r"(?:春季|秋季|春|秋)?\s*"
    r"(?:校园招聘|招聘宣讲|宣讲会|专场招聘|招聘公告|招聘简章|招聘信息|双选会|空中宣讲会|校招|秋招|春招|社招)"
    r"(?:\s*[\u4e00-\u9fa5]{0,8}专场)?"
    r"(?:\s*[（(][^）)]{1,20}[）)])?"
    r"(?:\s*[-—–·:：|｜]\s*[^|｜]{0,20})?\s*[!！。.]*$"
)
_TAIL_WORD = re.compile(
    r"\s*(?:校园招聘|招聘宣讲|宣讲会|专场招聘|招聘公告|招聘简章|招聘信息|双选会|空中宣讲会|"
    r"校招|秋招|春招|社招|招聘|诚聘|急聘|急招|直招|内推)\s*[!！。.]*$"
)
_TAIL_PAREN = re.compile(
    r"\s*[（(](?:[^）)]{0,30}?(?:招聘|校招|秋招|春招|宣讲|双选|届|应届|不限专业|专业不限|"
    r"人数|薪资|待遇|福利|五险一金|包吃|包住|急招|直招|内推)[^）)]{0,30}|(?:各|共)?\d+\s*人)[）)]"
    r"\s*[!！。.]*$"
)
_NOISE = ("同行", "梦想", "未来", "青春", "启航", "远航", "筑梦", "追梦",
          "共赢", "携手", "遇见", "选择", "加入", "招聘", "宣讲", "校招",
          "秋招", "春招", "专场", "国企", "央企", "上市", "500强")


def _strip_tail(text: str) -> str:
    out = text
    while True:
        new = _TAIL.sub("", out).strip()
        if new == out:
            candidate = _TAIL_WORD.sub("", out).strip()
            # 只对一个仍然像完整企业名的结果去掉“招聘/诚聘”这类词，避免把项目名切半
            if candidate != out and _looks_like_company(candidate):
                new = candidate
        if new == out:
            candidate = _TAIL_PAREN.sub("", out).strip()
            if candidate != out and _looks_like_company(candidate):
                new = candidate
        if new == out or not new:
            return out.strip()
        out = new


def _looks_like_company(text: str) -> bool:
    return any(text.endswith(suffix) for suffix in _SUFFIX)

def _looks_like_slogan(text: str) -> bool:
    return any(word in text for word in _NOISE) or text.endswith(("！", "!"))


def clean_company(name: str, school: str = "") -> str:
    """返回去掉口号/标签/招聘尾巴的企业名；不确定时返回原文。

    `school` 用来处理 bysjy 那种“湘潭大学&恒飞电缆”“深圳星火教育&三峡大学”的
    主办方+企业拼接：把与学校完全相同的一段摘掉，保留企业那一段。
    """
    original = str(name or "").strip()
    text = _QUOTE.sub("", original)
    text = _TAG.sub("", text)
    text = _LABEL.sub("", text)
    text = _LEAD_WORD.sub("", text)
    text = _LEAD_YEAR.sub("", text)
    text = text.lstrip(" -—–·|｜:：")

    school = str(school or "").strip()
    if school and ("&" in text or "＆" in text):
        parts = [p.strip() for p in re.split(r"[&＆]", text) if p.strip()]
        kept = [p for p in parts if p != school]
        if kept and len(kept) < len(parts):
            text = kept[0] if len(kept) == 1 else "、".join(kept)

    match = _SEP.search(text)
    if match and match.start() <= 20:
        left = text[: match.start()].strip()
        right = text[match.end():].strip()
        if left and right:
            right_clean = _strip_tail(right)
            if _looks_like_company(left):
                text = left
            elif _looks_like_company(right_clean):
                text = right
            elif _looks_like_slogan(left) and len(right_clean) >= 3:
                # “与优秀同行 | 方田教育2027校园招聘”这类短口号，取后半段
                text = right

    text = _strip_tail(text).strip(" -—–·|｜:：,，;；!！。.")
    if not text:
        return original
    return text


_LEAD_BULLET = re.compile(
    r"^[\s\u3000]*(?:[•·▪◆●○◦※‣∙*]+[ \u3000]*)+"
)


def strip_bullet(text: str) -> str:
    """去掉要点开头自带的项目符号。

    解析 PDF / Word 时，原文里的「• 负责…」会被整行当成要点，渲染时再加一个项目符号
    就变成「• ● 负责…」。只删符号本身，不动编号（1. 2. 这类可能是用户有意写的）。
    """
    return _LEAD_BULLET.sub("", str(text or "")).strip()
