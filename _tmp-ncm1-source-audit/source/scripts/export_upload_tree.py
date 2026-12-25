"""把书库整理成可交给网盘客户端整批上传的 A-Z 目录树。

背景：两万多本逐本走 WebDAV/挂载盘时，每本都要查云端、建目录、回读校验，
网络往返和 Python 任务开销会非常慢。这个脚本只做本地整理：
    每个文件用 NTFS 硬链接放进 UploadReady\\小说书库\\<完结状态>\\<字母>\\
目录结构和云端一致，上传时可以直接把三个完结分类或整个「小说书库」
交给 Cloudreve 客户端按文件夹上传。硬链接不复制 22GB 正文，只增加目录项。

脚本**不修改数据库**，不删除本地书库，也不上传云端。
用法：
    F:\\NCM\\rt\\venv\\Scripts\\python.exe scripts\\export_upload_tree.py
    ... --root F:\\NCM\\data\\UploadReady --include-cloud
"""
from __future__ import annotations

import argparse
import csv
import os
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = APP_ROOT.parent / "data" / "Database" / "library.db"
DEFAULT_ROOT = APP_ROOT.parent / "data" / "UploadReady"

CATEGORY_DIRS = {"已完结": "已完结", "未完结": "未完结", "未知": "完结未知"}


def cloud_letter(title: str) -> str:
    import re
    # 先剥掉书名号、引号、数字序号等前导非文字字符，避免 "“书名”" 被判成 # 或错字母
    text = re.sub(r"^[^\w\u4e00-\u9fff]+", "", (title or "").strip())
    if not text:
        return "#"
    first = text[0]
    if first.isdigit():
        return "#"
    if first.isascii() and first.isalpha():
        return first.upper()
    try:
        from pypinyin import lazy_pinyin

        # 必须整词取拼音，不能只取首字：长/重/调/阿 多音字在词里才能定音
        py = (lazy_pinyin(text)[0] or "")[:1].upper()
        if "A" <= py <= "Z":
            return py
    except Exception:  # noqa: BLE001
        pass
    return "#"


def safe_filename(name: str, fallback: str = "未命名.txt") -> str:
    text = "".join(ch for ch in (name or "") if ch not in '<>:"/\\|?*').strip()
    return text or fallback


def unique_target(directory: Path, filename: str) -> Path:
    target = directory / safe_filename(filename)
    if not target.exists():
        return target
    stem, suffix = target.stem, target.suffix
    index = 1
    while True:
        candidate = directory / f"{stem} ({index}){suffix}"
        if not candidate.exists():
            return candidate
        index += 1


def build_rows(db_path: Path, include_cloud: bool) -> list[dict]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    cloud_filter = "" if include_cloud else """
        AND NOT EXISTS (
            SELECT 1 FROM file_locations c
            WHERE c.file_id = bf.file_id AND c.kind = 'cloud' AND c.state = 'verified'
        )
    """
    rows = conn.execute(
        f"""
        SELECT b.book_id, b.title, b.author, b.completion,
               bf.file_id, bf.current_name, bf.format, bf.size, bf.sha256,
               (
                   SELECT fl.path FROM file_locations fl
                   WHERE fl.file_id = bf.file_id AND fl.kind = 'local'
                   ORDER BY CASE fl.state WHEN 'verified' THEN 0 ELSE 1 END,
                            fl.created_at DESC
                   LIMIT 1
               ) AS local_path
        FROM book_files bf
        JOIN book_contents bc ON bc.content_id = bf.content_id
        JOIN books b ON b.book_id = bc.book_id
        WHERE b.deleted_at IS NULL
          AND bf.is_current = 1
          {cloud_filter}
        """
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--include-cloud", action="store_true", help="连云端已校验的文件也整理")
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 条，调试用")
    args = parser.parse_args()

    db_path = args.db.resolve()
    root = args.root.resolve()
    if not db_path.is_file():
        raise SystemExit(f"数据库不存在：{db_path}")

    rows = build_rows(db_path, include_cloud=args.include_cloud)
    if args.limit:
        rows = rows[: args.limit]

    tree_root = root / "小说书库"
    manifest_path = root / "上传清单.csv"
    root.mkdir(parents=True, exist_ok=True)
    manifest_rows: list[dict] = []
    linked = copied = missing = skipped = 0
    linked_bytes = 0
    started = datetime.now()

    with manifest_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "book_id", "file_id", "书名", "作者", "完结状态", "分类目录",
            "字母", "云端相对路径", "本地源路径", "大小", "格式", "处理结果",
        ])

        for index, row in enumerate(rows, 1):
            src = Path(row["local_path"] or "")
            title = (row["title"] or "").strip()
            name = (row["current_name"] or src.name or "").strip()
            if not name:
                name = f"{title or '未命名'}.{row['format'] or 'txt'}"

            category = CATEGORY_DIRS.get((row["completion"] or "").strip(), "完结未知")
            letter = cloud_letter(title or name)
            result = "missing"
            dst = None

            if src.is_file():
                directory = tree_root / category / letter
                directory.mkdir(parents=True, exist_ok=True)
                dst = unique_target(directory, name)
                try:
                    os.link(src, dst)
                    result = "hardlink"
                    linked += 1
                    linked_bytes += src.stat().st_size
                except OSError:
                    try:
                        shutil.copy2(src, dst)
                        result = "copy"
                        copied += 1
                    except OSError as exc:  # noqa: BLE001
                        result = f"copy_failed:{exc}"
                else:
                    pass
            else:
                missing += 1

            if result in ("missing",) or result.startswith("copy_failed"):
                skipped += 1

            writer.writerow([
                row["book_id"], row["file_id"], title, row["author"] or "",
                row["completion"] or "未知", category, letter,
                f"小说书库/{category}/{letter}/{dst.name if dst else name}",
                str(src), row["size"] or (src.stat().st_size if src.is_file() else 0),
                row["format"] or "", result,
            ])

            if index % 1000 == 0 or index == len(rows):
                print(
                    f"[{index}/{len(rows)}] 硬链接 {linked}，复制 {copied}，"
                    f"缺失 {missing}，用时 {(datetime.now() - started).seconds}s",
                    flush=True,
                )

    readme = root / "上传说明.txt"
    readme.write_text(
        "1. 打开 Cloudreve 客户端并登录。\n"
        "2. 把本目录里的「小说书库」作为整个文件夹上传，或在远端「小说书库」下分别上传"
        "「已完结」「未完结」「完结未知」三个目录。\n"
        "3. 目录已经是云端需要的 A-Z/# 结构，不需要再改名或分组。\n"
        "4. 上传清单.csv 记录每个文件对应的云端路径，失败时可据此补传。\n"
        "5. 本目录使用硬链接，不额外占用一份 22GB 正文空间；不要删除源书库，"
        "否则硬链接仍可读但源文件会被删。\n",
        encoding="utf-8",
    )
    print(f"\n完成：{len(rows)} 条，硬链接 {linked}，复制 {copied}，缺失 {missing}，"
          f"硬链接正文 {linked_bytes / 1024 / 1024 / 1024:.1f}GB")
    print(f"目录：{tree_root}")
    print(f"清单：{manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
