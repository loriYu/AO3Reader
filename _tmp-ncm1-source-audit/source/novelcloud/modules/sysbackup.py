"""软件数据备份：数据库 + 规则 + 配置（不含小说正文）。

使用 SQLite 在线备份接口，保证备份出的库是一致快照；默认保留最近 10 份。
"""
from __future__ import annotations

import shutil
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path

from ..core.logs import audit

KEEP_DEFAULT = 10


def backup_software_data(ctx, keep: int = KEEP_DEFAULT) -> tuple[bool, str]:
    config = ctx.config
    backup_dir = config.dir("backup")
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    staging = backup_dir / f"_staging_{stamp}"
    staging.mkdir(parents=True, exist_ok=True)
    try:
        db_path = Path(ctx.db.db_path)
        if db_path.exists():
            target = staging / "library.db"
            src = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
            dst = sqlite3.connect(str(target))
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
        for name in ("rules.json", "imported.json"):
            path = config.dir("database") / name
            if path.exists():
                shutil.copy2(path, staging / name)
        if config.path.exists():
            shutil.copy2(config.path, staging / "config.json")

        archive = backup_dir / f"software_backup_{stamp}.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            for file in staging.iterdir():
                zf.write(file, arcname=file.name)
    except Exception as exc:  # noqa: BLE001
        shutil.rmtree(staging, ignore_errors=True)
        audit(ctx.db, "backup", "software_failed", f"软件数据备份失败：{exc}", level="ERROR")
        return False, f"备份失败：{exc}"
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    _prune(backup_dir, keep)
    size = archive.stat().st_size
    audit(ctx.db, "backup", "software", f"软件数据备份完成：{archive.name}（{size} 字节）")
    return True, f"已备份到 {archive}\n（保留最近 {keep} 份）"


def _prune(backup_dir: Path, keep: int) -> None:
    archives = sorted(backup_dir.glob("software_backup_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in archives[keep:]:
        try:
            path.unlink()
        except OSError:
            continue


def list_backups(config) -> list[dict]:
    backup_dir = config.dir("backup")
    if not backup_dir.exists():
        return []
    rows = []
    for path in sorted(backup_dir.glob("software_backup_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True):
        rows.append({"name": path.name, "size": path.stat().st_size,
                     "mtime": datetime.fromtimestamp(path.stat().st_mtime)})
    return rows
