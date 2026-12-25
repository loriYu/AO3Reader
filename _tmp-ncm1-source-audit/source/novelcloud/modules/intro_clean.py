"""把书库里已有的简介按「去广告」重取一遍。

导入时抽简介用的是文件开头，老数据里混进了大量站点广告、Q 群、整理署名，
这些字会污染后面的相似度判定，所以要清：回到文件开头重新抽，
书头广告先剥掉再取文字（归档书从 ZIP 包内流式读，不落盘）。

不清洗旧文本本身：旧简介是「广告+正文」粘在一起的，按句子删容易把正文也删掉，
重抽比删更干净。
"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import text

from ..constants import LocationKind
from .adclean import (  # noqa: F401
    AD_SENTENCE,
    CODE_SPAN,
    HOMOPHONE_AD,
    SITE_META,
    clean_head,
    clean_summary,
    normalize_digits,
)
from .preview import read_head
from .tagging import summary_of


def _has_ad(text: str) -> bool:
    """简介是否还带广告句/站点统计/谐音群号/裸编号。"""
    return bool(
        AD_SENTENCE.search(text)
        or SITE_META.search(text)
        or HOMOPHONE_AD.search(normalize_digits(text))
        or CODE_SPAN.search(text)
    )


class IntroCleaner:
    def __init__(self, ctx):
        self.ctx = ctx

    def candidates(self) -> list[dict]:
        with self.ctx.db.session() as s:
            rows = s.execute(text("""
                SELECT book_id, title, summary FROM books
                WHERE deleted_at IS NULL AND COALESCE(summary,'') <> ''
            """)).all()
        return [
            {"book_id": r[0], "title": r[1], "summary": r[2] or ""}
            for r in rows
            if _has_ad(r[2] or "")
        ]

    def _source(self, book_id: str) -> tuple[str, str, str] | None:
        """找这本书当前版本的本地文件：(路径, 格式, 包内成员)。"""
        with self.ctx.db.session() as s:
            rows = s.execute(text("""
                SELECT f.format, l.kind, l.path, l.note
                FROM book_files f
                JOIN book_contents c ON c.content_id = f.content_id
                LEFT JOIN file_locations l ON l.file_id = f.file_id
                WHERE c.book_id = :book_id AND f.is_current = 1
            """), {"book_id": book_id}).all()
        fmt = (rows[0][0] if rows else "") or "txt"
        for _fmt, kind, path, _note in rows:
            if kind == LocationKind.LOCAL and path and Path(path).is_file():
                return path, fmt, ""
        for _fmt, kind, path, note in rows:
            if kind == LocationKind.ARCHIVE and path and Path(path).is_file():
                return path, fmt, note or ""
        return None

    def re_extract(self, book_id: str) -> str:
        source = self._source(book_id)
        if not source:
            return ""
        path, fmt, inner = source
        try:
            result = read_head(path, fmt, archive_inner=inner)
        except Exception:  # noqa: BLE001
            return ""
        if not result.get("ok"):
            return ""
        return summary_of(clean_head(result.get("text") or ""), limit=300)

    @staticmethod
    def _judge(old: str, new: str) -> str:
        """重抽结果能否覆盖旧简介：changed=可覆盖，same=无变化，empty=取不到，still_ad=仍带广告。"""
        old = (old or "").strip()
        new = (new or "").strip()
        if not new:
            return "empty"
        if new == old:
            return "same"
        if _has_ad(new):
            return "still_ad"
        return "changed"

    def preview(self, limit: int | None = None) -> dict:
        """出候选对照样本，不回填：返回候选总数与每本的旧/新简介、可否覆盖。"""
        rows = self.candidates()
        picked = rows if limit is None else rows[:limit]
        out = []
        for row in picked:
            new = self.re_extract(row["book_id"])
            cleaned, _ = clean_summary(new)
            new = cleaned or new
            out.append({
                "book_id": row["book_id"], "title": row["title"],
                "old": row["summary"], "new": new,
                "status": self._judge(row["summary"], new),
            })
        return {"total": len(rows), "samples": out}

    def apply_selected(self, book_ids: list[str], progress=None) -> dict:
        """按界面勾选的书回填；后端重新判定，不符合条件（空/相同/仍带广告）一律跳过。"""
        wanted = {bid for bid in (book_ids or []) if bid}
        rows = [r for r in self.candidates() if r["book_id"] in wanted]
        stats = {"applied": 0, "skipped": 0, "rows": []}
        updates: list[tuple[str, str]] = []
        for index, row in enumerate(rows, 1):
            old = row["summary"]
            new = self.re_extract(row["book_id"])
            cleaned, _ = clean_summary(new)
            new = (cleaned or new or "").strip()
            status = self._judge(old, new)
            if status == "changed":
                updates.append((row["book_id"], new))
            else:
                stats["skipped"] += 1
            stats["rows"].append({
                "book_id": row["book_id"], "title": row["title"],
                "old": old, "new": new, "status": status,
            })
            if progress is not None:
                progress(index, len(rows), f"已可覆盖 {len(updates)}，跳过 {stats['skipped']}")
        if updates:
            with self.ctx.db.session() as s:
                for book_id, summary in updates:
                    s.execute(text("UPDATE books SET summary = :summary WHERE book_id = :book_id"),
                              {"summary": summary, "book_id": book_id})
            stats["applied"] = len(updates)
        return stats

    def clean_all(self, apply: bool = False, progress=None) -> dict:
        rows = self.candidates()
        stats = {"scanned": len(rows), "changed": 0, "kept": 0, "failed": 0, "applied": 0}
        updates: list[tuple[str, str]] = []
        for index, row in enumerate(rows, 1):
            old = (row["summary"] or "").strip()
            new = self.re_extract(row["book_id"])
            new, _ = clean_summary(new)
            new = (new or "").strip()
            if not new:
                stats["failed"] += 1
            elif new == old:
                stats["kept"] += 1
            elif _has_ad(new):
                stats["kept"] += 1  # 重抽还带广告/站点统计，就别覆盖原来的
            else:
                stats["changed"] += 1
                updates.append((row["book_id"], new))
            if progress is not None and (index % 100 == 0 or index == len(rows)):
                progress(index, len(rows), f"已重取 {stats['changed']}，保留 {stats['kept']}")
        if apply and updates:
            with self.ctx.db.session() as s:
                for book_id, summary in updates:
                    s.execute(text("UPDATE books SET summary = :summary WHERE book_id = :book_id"),
                              {"summary": summary, "book_id": book_id})
            stats["applied"] = len(updates)
        return stats
