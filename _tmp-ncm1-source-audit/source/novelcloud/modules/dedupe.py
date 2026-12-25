"""查重与版本比较：输出差异报告和建议，不自动覆盖、不自动删除。"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CompareReport:
    same_book: bool = False
    exact_duplicate: bool = False
    verdict: str = "人工检查"          # 建议采用 / 建议保留当前版本 / 人工检查
    summary: str = ""
    diffs: dict = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)

    def as_text(self) -> str:
        lines = [f"结论：{self.verdict}"]
        if self.summary:
            lines.append(self.summary)
        for reason in self.reasons:
            lines.append(f"- {reason}")
        return "\n".join(lines)


def compare_files(new: dict, old: dict) -> CompareReport:
    """new/old 均为 {format, size, sha256, chars, chapter_count, first_chapter, last_chapter}。"""
    report = CompareReport()
    if not old:
        report.same_book = True
        report.verdict = "建议采用"
        report.summary = "书库中无同名同作者记录，作为新书入库"
        return report

    new_sha = (new.get("sha256") or "").lower()
    old_sha = (old.get("sha256") or "").lower()
    if new_sha and old_sha and new_sha == old_sha:
        report.same_book = True
        report.exact_duplicate = True
        report.verdict = "建议保留当前版本"
        report.summary = "文件哈希完全相同，属于同一文件的重复导入"
        return report

    if new.get("format") != old.get("format"):
        report.same_book = True
        report.verdict = "建议采用"
        report.summary = f"同一本书的不同格式（{old.get('format')} / {new.get('format')}），可以并存"
        return report

    new_chars = int(new.get("chars") or 0)
    old_chars = int(old.get("chars") or 0)
    new_ch = int(new.get("chapter_count") or 0)
    old_ch = int(old.get("chapter_count") or 0)
    report.diffs = {
        "chars": new_chars - old_chars,
        "chapter_count": new_ch - old_ch,
        "old_chars": old_chars,
        "new_chars": new_chars,
        "old_chapter_count": old_ch,
        "new_chapter_count": new_ch,
        "old_last_chapter": old.get("last_chapter", ""),
        "new_last_chapter": new.get("last_chapter", ""),
    }

    if new_chars and old_chars:
        ratio = new_chars / old_chars
        report.reasons.append(f"字数：{old_chars} → {new_chars}（{ratio:.0%}）")
    if new_ch != old_ch:
        report.reasons.append(f"章节数：{old_ch} → {new_ch}")
    if new.get("last_chapter") and old.get("last_chapter") and new["last_chapter"] != old["last_chapter"]:
        report.reasons.append(f"末章不同：{old['last_chapter']} / {new['last_chapter']}")

    if new_ch and old_ch and new_ch < old_ch - 5:
        report.same_book = True
        report.verdict = "建议保留当前版本"
        report.summary = "新文件章节明显少于现有版本，疑似缺失"
        report.reasons.append("完整性风险：新文件疑似缺章")
        return report

    if new_chars and old_chars and new_chars < old_chars * 0.9:
        report.same_book = True
        report.verdict = "建议保留当前版本"
        report.summary = "新文件字数明显少于现有版本"
        report.reasons.append("完整性风险：新文件字数偏少")
        return report

    if new_ch > old_ch or (new_chars > old_chars * 1.02):
        report.same_book = True
        report.verdict = "建议采用"
        report.summary = "新文件更完整（章节或字数更多）"
        return report

    report.same_book = True
    report.verdict = "人工检查"
    report.summary = "两者差异不大，无法自动判断，建议人工确认"
    if not report.reasons:
        report.reasons.append("字数与章节数基本一致")
    return report


def guard_cleanup(locations: list[dict]) -> tuple[bool, str]:
    """清理前再次确认：至少有一个已校验的云端位置。"""
    for loc in locations:
        if loc.get("kind") == "cloud" and loc.get("state") == "verified":
            return True, ""
    return False, "缺少已校验的云端副本"
