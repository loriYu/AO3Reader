"""标题标签清洗（批次待传范围）：把可安全识别的标签括号从标题剥离，标签并入 books.tags。

口径（用户已定）：
- 剥离出的标签先放 tags 字段，不回填简介；
- 只处理规则判定 low、且标签能映射进体系的记录；
- 高风险（括号内是句子/CP 长描述/前缀标签/原名说明）保留原样，进 review 清单，不自动改；
- 不改 book_files.current_name（云端文件名层本轮不动）。

默认 dry-run（只读预览）；加 --apply 才写库。写库前已有独立 DB 备份。

用法：
    & '<venv-python>' '<app>/scripts/title_clean_batch.py'
    & '<venv-python>' '<app>/scripts/title_clean_batch.py' --apply
"""
from __future__ import annotations

import argparse
import datetime
import sqlite3
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP_ROOT))

from novelcloud.core.util import pinyin_key
from novelcloud.modules import tagging, titleclean

DB_PATH = Path(r"F:\NCM\data\Database\library.db")

# 待传范围：本地有副本、云端无对象
BATCH_SQL = """
SELECT DISTINCT b.book_id, b.title, b.author, b.tags
FROM book_files bf
JOIN book_contents c ON c.content_id = bf.content_id
JOIN books b ON b.book_id = c.book_id
WHERE EXISTS (SELECT 1 FROM file_locations fl WHERE fl.file_id = bf.file_id AND fl.kind = 'local')
  AND NOT EXISTS (SELECT 1 FROM file_locations fl WHERE fl.file_id = bf.file_id AND fl.kind = 'cloud')
"""


def plan_row(title: str, author: str):
    """返回 (suggest, new_tag_dicts, risk)；不满足自动条件时 suggest 与原标题一致。"""
    new, _notes, risk = titleclean.clean_title(title or "", author or "")
    new_tag_dicts = tagging.extract_tags("", title or "")
    return new, new_tag_dicts, risk


def merge_tags(existing_raw: str, new_tags: list[dict]) -> list[dict]:
    existing = tagging.parse_json(existing_raw)
    seen = {t["t"] for t in existing}
    merged = list(existing)
    for tag in new_tags:
        if tag["t"] not in seen:
            merged.append(tag)
            seen.add(tag["t"])
    return merged


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真正写库；默认只读预览")
    args = ap.parse_args()

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    rows = con.execute(BATCH_SQL).fetchall()

    planned: list[dict] = []
    skipped_review = 0
    for r in rows:
        title, author, tags_raw = r["title"] or "", r["author"] or "", r["tags"] or ""
        suggest, new_tags, risk = plan_row(title, author)
        new_tag_names = [t["t"] for t in new_tags]
        safe = (
            risk == "low"
            and suggest != title.strip()
            and bool(new_tag_names)
            and bool(suggest.strip())
            and len(suggest.strip()) >= 1
        )
        if safe:
            merged = merge_tags(tags_raw, new_tags)
            planned.append({
                "book_id": r["book_id"],
                "old": title,
                "new": suggest.strip(),
                "tags": merged,
                "tag_names": new_tag_names,
            })
        elif titleclean.clean_title(title, author)[0] != title.strip() or any(
            ch in title for ch in "【[（("
        ):
            skipped_review += 1

    print(f"批次去重书: {len(rows)}  计划自动改: {len(planned)}  待人工保留: {skipped_review}")
    for p in planned:
        print(f"  - {p['old'][:42]}  ->  {p['new'][:30]}  | tags: {'、'.join(p['tag_names'])}")

    if not args.apply:
        print("\n[预览] 未写库。加 --apply 执行。")
        return 0

    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
    applied = 0
    with con:
        for p in planned:
            tags_json = tagging.as_json(p["tags"])
            con.execute(
                "UPDATE books SET title=?, tags=?, sort_title=?, updated_at=? WHERE book_id=?",
                (p["new"], tags_json, pinyin_key(p["new"]), now, p["book_id"]),
            )
            applied += 1

    print(f"\n[执行] 已更新 {applied} 本。复核：")
    for p in planned:
        row = con.execute("SELECT title, tags, sort_title FROM books WHERE book_id=?",
                          (p["book_id"],)).fetchone()
        print(f"  {row['title'][:30]} | sort={row['sort_title']} | tags={row['tags'][:50]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
