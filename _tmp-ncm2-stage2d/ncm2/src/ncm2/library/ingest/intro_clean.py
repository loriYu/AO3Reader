"""简介重抽判定纯函数（对齐 NCM1 ``modules/intro_clean.py`` 的判定部分）。

NCM1 把「回到文件开头重新抽简介、书头广告先剥再取文字」放在带数据库 / 归档读取的
服务层；本模块只承载可独立验证的判定口径：
- :func:`has_ad`：简介是否还带广告句 / 站点统计 / 谐音群号 / 裸编号；
- :func:`judge`：重抽结果能否覆盖旧简介（changed / same / empty / still_ad）。

重抽取文、勾选回填、全量清洗等编排复用既有 writer / 准入 / 审计链路，不在本纯函数内执行。
不清洗旧文本本身：旧简介是「广告 + 正文」粘在一起的，按句子删容易误删正文，重抽比删干净。
"""

from __future__ import annotations

from ...rules import ad_diagnosis

#: 可覆盖判定的四种结果（对齐 NCM1 ``IntroCleaner._judge``）。
JUDGE_CHANGED = "changed"
JUDGE_SAME = "same"
JUDGE_EMPTY = "empty"
JUDGE_STILL_AD = "still_ad"


def has_ad(text: str) -> bool:
    """简介是否还带广告句 / 站点统计 / 谐音群号 / 裸编号。"""
    text = text or ""
    return bool(
        ad_diagnosis.AD_SENTENCE.search(text)
        or ad_diagnosis.SITE_META.search(text)
        or ad_diagnosis.HOMOPHONE_AD.search(ad_diagnosis.normalize_digits(text))
        or ad_diagnosis.CODE_SPAN.search(text)
    )


def judge(old: str, new: str) -> str:
    """重抽结果能否覆盖旧简介。

    - ``changed``：可覆盖；
    - ``same``：无变化；
    - ``empty``：取不到新简介；
    - ``still_ad``：新简介仍带广告，不能覆盖。
    """
    old = (old or "").strip()
    new = (new or "").strip()
    if not new:
        return JUDGE_EMPTY
    if new == old:
        return JUDGE_SAME
    if has_ad(new):
        return JUDGE_STILL_AD
    return JUDGE_CHANGED
