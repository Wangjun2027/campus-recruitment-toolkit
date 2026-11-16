# -*- coding: utf-8 -*-
"""字段归一化：企业名、薪资、文本清洗、有效性判定。

设计原则：
- 只做可验证的清洗，拿不准就保留原文。宁可少合并，不可错合并——
  错误合并会把两家不同公司的岗位挂到一起，比不合并更难排查。
- 所有函数都是纯函数，不读文件、不联网，方便单测。
"""
from __future__ import annotations

import re
import unicodedata

# 招聘话术标签，出现在企业名里属于噪声（如「【国企】XX有限公司」）
NOISE_TAGS = {
    "国企", "央企", "上市", "上市公司", "500强", "世界500强", "中国500强", "名企",
    "校招", "秋招", "春招", "社招", "急招", "急聘", "诚聘", "直招", "内推",
    "双休", "五险一金", "包吃住", "高薪", "远程", "实习", "全职", "兼职",
    "宣讲会", "双选会", "招聘会", "空中宣讲", "线上", "线下", "专场",
}

# 法定主体后缀，用于生成企业简称（从长到短匹配，避免「集团」先于「集团有限公司」命中）
LEGAL_SUFFIXES = (
    "股份有限责任公司", "股份有限公司", "有限责任公司", "有限公司", "集团有限责任公司",
    "集团有限公司", "集团公司", "集团", "控股有限公司", "控股集团",
    "分公司", "分公司（", "子公司", "公司", "厂", "总厂",
    "银行", "分行", "支行", "信用社", "农商行",
    "医院", "附属医院", "卫生院", "疾病预防控制中心",
    "大学", "学院", "学校", "中学", "小学", "幼儿园", "职业学院", "技师学院",
    "研究院", "研究所", "设计院", "勘察院", "科学院",
    "事务所", "律师事务所", "会计师事务所", "税务师事务所",
    "中心", "事业部", "办事处", "管理局", "委员会", "协会", "基金会",
)

# 括号统一为全角，便于同形不同码的括号名互相匹配
_PAREN_MAP = str.maketrans({"(": "（", ")": "）", "[": "（", "]": "）", "【": "（", "】": "）"})
_PUNCT_TAIL = re.compile(r"[\s\-—–_·|｜:：，,、;；。.!！?？\"“”'‘’「」『』]+$")
_WS = re.compile(r"[\s\u00a0\u3000]+")


def to_half(s: str) -> str:
    """全角字母数字 → 半角，其他字符不动。"""
    if not s:
        return ""
    return unicodedata.normalize("NFKC", s)


def clean_text(value) -> str:
    """统一的空白与不可见字符清洗。列表/None 一律转成空串，避免下游 .strip() 崩。"""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = " ".join(str(v) for v in value if v)
    text = str(value).replace("\u200b", "").replace("\ufeff", "")
    text = _WS.sub(" ", text)
    return text.strip()


def clean_company(raw) -> str:
    """企业名清洗：去招聘话术标签、去尾部标点、统一括号。不做截断、不做简称化。"""
    name = clean_text(raw)
    if not name:
        return ""
    name = to_half(name)

    # 反复剥离「【国企】」「(上市)」这类标签，只剥已知话术词，未知标签保留
    for _ in range(3):
        changed = False
        for m in re.finditer(r"[（(【\[]([^）)】\]]{1,12})[）)】\]]", name):
            inner = m.group(1).strip()
            if inner in NOISE_TAGS or inner.replace(" ", "") in NOISE_TAGS:
                name = (name[: m.start()] + name[m.end():]).strip()
                changed = True
                break
        if not changed:
            break

    name = name.translate(_PAREN_MAP)
    name = _PUNCT_TAIL.sub("", name)
    return _WS.sub(" ", name).strip()


def short_name(name: str) -> str:
    """生成企业简称用于展示：剥掉法定后缀与地域括号。剥完不足 2 字则返回原名。"""
    base = clean_company(name)
    if not base:
        return ""
    cut = base
    changed = True
    while changed:
        changed = False
        for suffix in LEGAL_SUFFIXES:
            if cut.endswith(suffix) and len(cut) - len(suffix) >= 2:
                cut = cut[: -len(suffix)].strip()
                cut = _PUNCT_TAIL.sub("", cut)
                changed = True
                break
    # 「XX（中国）」这类括号去掉后仍可读时才去
    stripped = re.sub(r"（[^）]{0,10}）", "", cut).strip()
    if len(stripped) >= 2:
        cut = stripped
    return cut if len(cut) >= 2 else base


def match_key(name: str) -> str:
    """企业名匹配键：用于把「同一家公司的两种写法」对齐。

    只做确定性归一：全角转半角、去所有空白、去尾部标点、括号统一。
    故意不做同义词/别名推断——那需要外部工商库，凭规则猜会造成错误合并。
    """
    text = clean_company(name)
    if not text:
        return ""
    text = text.translate(_PAREN_MAP)
    text = _WS.sub("", text)
    text = _PUNCT_TAIL.sub("", text)
    return text.lower()


def split_list(raw) -> list[str]:
    """专业/院校等列表字段：接受数组或分隔符字符串，去空去重保序。"""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        items = [clean_text(v) for v in raw]
    else:
        text = clean_text(raw)
        if text in ("", "不限", "不限专业", "专业不限"):
            return ["不限专业"] if text else []
        items = [clean_text(seg) for seg in re.split(r"[、,，;；/|]", text)]
    out: list[str] = []
    for item in items:
        if item and item not in out:
            out.append(item)
    return out


def job_signature(company_key: str, title: str, city: str, salary: str) -> str:
    """无 publish_id 时的岗位指纹。"""
    parts = [company_key, clean_text(title).lower(), clean_text(city), clean_text(salary)]
    return "|".join(parts)


_SALARY_K = re.compile(r"(\d+(?:\.\d+)?)\s*[kK千]")
_SALARY_W = re.compile(r"(\d+(?:\.\d+)?)\s*[wW万]")
_SALARY_RANGE = re.compile(r"(\d+(?:\.\d+)?)\s*[-~—–至]\s*(\d+(?:\.\d+)?)")


def parse_salary(raw) -> tuple[float | None, float | None]:
    """薪资 → 月薪区间（单位：千元）。无法解析返回 (None, None)。

    支持：5K-5K/月、12K-18K/月、5000-7000、8-10K、20万/年、面议。
    年薪统一除以 12 折算成月薪，保证同一字段可比。
    """
    text = clean_text(raw)
    if not text or any(k in text for k in ("面议", "议", "待定", "保密")):
        return None, None

    text = to_half(text).replace(" ", "")
    annual = bool(re.search(r"[/每]年|年薪|年包", text))

    def _to_k(value: float, unit: str) -> float:
        if unit in ("w", "W", "万"):
            return value * 10.0
        if unit in ("k", "K", "千"):
            return value
        # 纯数字：>=1000 视为元，否则视为千
        return value / 1000.0 if value >= 1000 else value

    values: list[float] = []
    for m in _SALARY_W.finditer(text):
        values.append(_to_k(float(m.group(1)), "万"))
    if not values:
        for m in _SALARY_K.finditer(text):
            values.append(_to_k(float(m.group(1)), "k"))

    if not values:
        m = _SALARY_RANGE.search(text)
        if m:
            values = [_to_k(float(m.group(1)), ""), _to_k(float(m.group(2)), "")]
        else:
            m = re.search(r"(\d+(?:\.\d+)?)", text)
            if m:
                values = [_to_k(float(m.group(1)), "")]

    if not values:
        return None, None

    low, high = min(values), max(values)
    if annual:
        low, high = low / 12.0, high / 12.0
    if high <= 0 or high > 200:  # 月薪超过 20 万明显是解析错误
        return None, None
    return round(low, 1), round(high, 1)


_JUNK_TITLES = {
    "招聘", "校园招聘", "宣讲会", "双选会", "招聘会", "详情", "更多", "查看", "点击查看",
    "职位", "岗位", "首页", "登录", "注册", "暂无", "无", "-", "—", "null", "None",
}


def is_valid_job(job: dict) -> tuple[bool, str]:
    """岗位有效性判定。返回 (是否保留, 剔除原因)。"""
    title = clean_text(job.get("title"))
    if not title:
        return False, "缺岗位名"
    if len(title) < 2:
        return False, "岗位名过短"
    if title in _JUNK_TITLES or title.lower() in _JUNK_TITLES:
        return False, "岗位名为页面通用词"
    if not re.search(r"[\u4e00-\u9fa5A-Za-z0-9]", title):
        return False, "岗位名无有效字符"
    if len(title) > 80:
        return False, "岗位名为整段公告"
    return True, ""
