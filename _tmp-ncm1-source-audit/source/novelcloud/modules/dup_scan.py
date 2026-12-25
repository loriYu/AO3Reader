"""查重：扫书头判「这一组是不是同一本书」。

判据（都是先剥广告再比，避免站点文案把人骗了）：
1. 首章标题：两本的第一个「第X章」标题是否一致；
2. 正文重合：剥掉站点信息（书名/作者/简介/标签/文案…）后取开头 1500 字，
   按 4 字滑窗算「包含度」= 交集 / 较短那本，短本只是少了尾巴也不会被冤枉；
3. 开篇相似：开头 300 字的 3 字滑窗 Jaccard，用于短文本兜底；
4. 简介相似 + 对话人名重合。

判同书：正文重合 ≥ 0.60，或开篇 ≥ 0.75，或首章一致且正文重合 ≥ 0.35，
或简介 ≥ 0.85 且有首章/人名佐证。
判不同书：正文重合 < 0.15 且开篇 < 0.35 且简介 < 0.35；或两本首章都有但不同且正文重合 < 0.30。
其余给「不确定」，UI 不动勾选，留人工。
"""
from __future__ import annotations

import re
import unicodedata

from ..constants import LocationKind
from .adclean import AD_SENTENCE, clean_head, clean_summary
from .identify import to_simplified
from .preview import read_head

CHAPTER_RE = re.compile(r"第\s*[0-9０-９一二三四五六七八九十百千零两]{1,6}\s*[章节回卷话]")
SPEAKER_RE = re.compile(r"^([\u4e00-\u9fff]{2,4})\s*[：:]")
PUNCT_RE = re.compile(r"[\s\u3000，。！？、；：“”‘’…—\-（）()\[\]【】《》<>\"'`~!@#$%^&*_+=|\\/,.?;:]")
META_LABEL_RE = re.compile(r"^([\u4e00-\u9fffA-Za-z ]{2,10})\s*[:：]")

# 站点信息块：这些「标签：值」不是正文，混进开篇会把真正文挤出比对窗口。
META_LABELS = {
    "本书名称", "书名", "本书作者", "作者", "本书简介", "简介", "文案", "内容简介",
    "标签", "内容标签", "分类", "立意", "字数", "状态", "收藏", "投票", "打赏数",
    "作品编号", "更新时间", "来源", "主角", "配角", "其它", "搜索关键字", "关键字",
    "series", "author", "title", "status", "words", "简介一", "书评",
}
META_MARKS = ("作者：", "作者:", "标签：", "标签:", "简介：", "简介:",
              "书名：", "书名:", "分类：", "分类:", "文案", "字数：", "字数:")
# 书站页面上的导航按钮，出现一堆说明这一版开头截的是网页导航，不是正文。
NAV_MARKS = ("投票", "收藏", "推荐", "月票", "打赏", "加入书柜", "加入书架",
             "最新章节", "返回目录", "上一章", "下一章", "目录", "书签", "手机阅读",
             "作品编号", "读者印象", "章节报错", "安装客户端")


def _norm(text: str) -> str:
    # 正文也先繁转简再比：同一本书的繁体版和简体版，逐字滑窗原本几乎对不上，
    # 会被误判成「不同书」。只影响指纹，不动文件内容。
    text = to_simplified(unicodedata.normalize("NFKC", text or ""))
    return PUNCT_RE.sub("", text)


def _shingles(text: str, size: int = 3) -> set[str]:
    if len(text) < size:
        return {text} if text else set()
    return {text[i:i + size] for i in range(len(text) - size + 1)}


def jaccard(a: str, b: str, size: int = 3) -> float:
    left, right = _shingles(_norm(a), size), _shingles(_norm(b), size)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def containment(a: str, b: str, size: int = 4) -> float:
    """包含度：短的那本有多少 4 字片段出现在长的里面。"""
    left, right = _shingles(_norm(a), size), _shingles(_norm(b), size)
    if not left or not right:
        return 0.0
    return len(left & right) / min(len(left), len(right))


def _is_meta_line(line: str) -> bool:
    match = META_LABEL_RE.match(line)
    if match and match.group(1).strip().lower() in META_LABELS:
        return True
    return sum(1 for mark in META_MARKS if mark in line) >= 2


def _looks_like_nav(text: str) -> bool:
    head = (text or "")[:400]
    return sum(1 for mark in NAV_MARKS if mark in head) >= 3


def fingerprint_text(text: str) -> dict:
    """从文件头算指纹：首章标题、正文片段、开篇、对话人名。"""
    head = clean_head(text or "")
    lines = [ln.strip() for ln in head.replace("\r", "").split("\n") if ln.strip()]
    chapter = ""
    body: list[str] = []
    speakers: set[str] = set()
    for line in lines:
        if not chapter:
            match = CHAPTER_RE.search(line)
            if match and len(line) <= 40:
                chapter = re.sub(r"\s+", "", match.group(0))
                continue
        if _is_meta_line(line):
            continue
        speaker = SPEAKER_RE.match(line)
        if speaker and speaker.group(1) not in META_LABELS:
            speakers.add(speaker.group(1))
        body.append(line)
    joined = "".join(body)
    return {
        "chapter": chapter,
        "opening": joined[:300],
        "content": joined[:1500],
        "speakers": speakers,
        "ok": True,
    }


class DupScanner:
    """对「疑似重复」的候选逐本算指纹，再两两判同。"""

    def __init__(self, ctx):
        self.ctx = ctx

    # ---------- 取文件 ----------
    def _book_source(self, book_id: str) -> tuple[str, str, str] | None:
        from pathlib import Path

        from sqlalchemy import text

        with self.ctx.db.session() as s:
            rows = s.execute(text("""
                SELECT f.format, l.kind, l.path, l.note, f.chars, f.is_current
                FROM book_files f
                JOIN book_contents c ON c.content_id = f.content_id
                LEFT JOIN file_locations l ON l.file_id = f.file_id
                WHERE c.book_id = :book_id
                ORDER BY f.is_current DESC, f.chars DESC
            """), {"book_id": book_id}).all()
        if not rows:
            return None
        fmt = rows[0][0] or "txt"
        for sort_kind in (LocationKind.LOCAL, LocationKind.ARCHIVE):
            for _fmt, kind, path, note, _chars, _cur in rows:
                if kind == sort_kind and path and Path(path).is_file():
                    inner = note or "" if kind == LocationKind.ARCHIVE else ""
                    return path, _fmt or fmt, inner
        return None

    def _summary(self, book_id: str) -> str:
        from sqlalchemy import text

        with self.ctx.db.session() as s:
            value = s.execute(text("SELECT summary FROM books WHERE book_id = :b"),
                              {"b": book_id}).scalar()
        cleaned, _ = clean_summary(value or "")
        return cleaned or (value or "")

    def fingerprint_book(self, book_id: str) -> dict:
        source = self._book_source(book_id)
        if not source:
            return {"book_id": book_id, "ok": False, "reason": "读不到文件"}
        path, fmt, inner = source
        try:
            result = read_head(path, fmt, archive_inner=inner)
        except Exception as exc:  # noqa: BLE001
            return {"book_id": book_id, "ok": False, "reason": f"读取失败 {type(exc).__name__}"}
        if not result.get("ok"):
            return {"book_id": book_id, "ok": False, "reason": "读取失败"}
        fp = fingerprint_text(result.get("text") or "")
        fp["book_id"] = book_id
        fp["summary"] = self._summary(book_id)
        return fp

    # ---------- 判同 ----------
    @staticmethod
    def compare(left: dict, right: dict) -> dict:
        """返回 {verdict: same|diff|unsure, score, reason}。"""
        if not left.get("ok") or not right.get("ok"):
            return {"verdict": "unsure", "score": 0.0, "reason": "有一本读不到文件"}
        opening = jaccard(left.get("opening"), right.get("opening"))
        body = containment(left.get("content"), right.get("content"))
        summary = jaccard(left.get("summary"), right.get("summary"))
        names = len(set(left.get("speakers") or ()) & set(right.get("speakers") or ()))
        chapter_equal = bool(left.get("chapter")) and left.get("chapter") == right.get("chapter")
        chapter_both = bool(left.get("chapter")) and bool(right.get("chapter"))
        chapter_diff = chapter_both and not chapter_equal

        score = round(max(body, opening, summary), 3)
        note = f"正文重合 {body:.2f}／开篇 {opening:.2f}／简介 {summary:.2f}／人名 {names}"
        if chapter_equal:
            note += f"／首章都是「{left.get('chapter')}」"
        elif chapter_diff:
            note += f"／首章 {left.get('chapter')} vs {right.get('chapter')}"

        if body >= 0.60 or opening >= 0.75:
            return {"verdict": "same", "score": score, "reason": note}
        if chapter_equal and body >= 0.35:
            return {"verdict": "same", "score": score, "reason": note}
        if summary >= 0.85 and (chapter_equal or names >= 1):
            return {"verdict": "same", "score": score, "reason": note}
        # 一边的开头几乎是站点导航/空白，比对窗口没有正文，别急着判「不同书」。
        shortest = min(len(_norm(left.get("content") or "")), len(_norm(right.get("content") or "")))
        if shortest < 120 and body < 0.30:
            return {"verdict": "unsure", "score": score, "reason": note + "（有一边开头没有正文）"}
        if _looks_like_nav(left.get("opening")) or _looks_like_nav(right.get("opening")):
            return {"verdict": "unsure", "score": score, "reason": note + "（有一边开头是书站导航）"}
        if body < 0.15 and opening < 0.35 and summary < 0.35:
            return {"verdict": "diff", "score": score, "reason": note}
        if chapter_diff and body < 0.30:
            return {"verdict": "diff", "score": score, "reason": note}
        if AD_SENTENCE.search(left.get("opening") or "") and AD_SENTENCE.search(right.get("opening") or ""):
            return {"verdict": "unsure", "score": score, "reason": note + "（开头可能还是广告）"}
        return {"verdict": "unsure", "score": score, "reason": note}

    def scan_group(self, book_ids: list[str], progress=None) -> dict:
        prints = {}
        for book_id in book_ids:
            prints[book_id] = self.fingerprint_book(book_id)
            if progress is not None:
                progress(f"读《{book_id[:8]}》")
        pairs = []
        same = diff = unsure = 0
        for i, left_id in enumerate(book_ids):
            for right_id in book_ids[i + 1:]:
                verdict = self.compare(prints[left_id], prints[right_id])
                pairs.append({"left": left_id, "right": right_id, **verdict})
                if verdict["verdict"] == "same":
                    same += 1
                elif verdict["verdict"] == "diff":
                    diff += 1
                else:
                    unsure += 1
        if pairs and diff == 0 and unsure == 0:
            overall = "same"
        elif pairs and same == 0 and unsure == 0:
            overall = "diff"
        elif pairs and same == 0:
            # 每组只有一对、判不出来时别叫「混合」，就是「读不准」。
            overall = "unsure"
        else:
            overall = "mixed"
        return {"overall": overall, "pairs": pairs, "fingerprints": prints}
