"""手工上传后的云端回填：把挂载盘里已经存在的文件登记回书库。

场景：两万多本不走应用逐本上传，而是用 robocopy/Cloudreve 挂载盘批量传。
传完后数据库并不知道这些文件已在云端；如果直接点应用的上传，会重新逐本
查云端、甚至重传。本脚本用「上传清单.csv」的云端相对路径 + 文件大小，
和挂载盘里的实际文件做一次批量比对，然后把匹配上的文件写成
FileLocation(kind=cloud, state=verified)。

默认只做 dry-run，不写数据库；加 --apply 才更新。
用法：
    python scripts/reconcile_cloud_upload.py
    python scripts/reconcile_cloud_upload.py --apply
"""
from __future__ import annotations

import argparse
import csv
import shutil
import sqlite3
import uuid
from datetime import datetime, timedelta
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = APP_ROOT.parent / "data" / "Database" / "library.db"
DEFAULT_MOUNT = Path(r"F:\NCM\_cloud_mount\小蓝云盘")
DEFAULT_MANIFEST = APP_ROOT.parent / "data" / "UploadReady" / "上传清单.csv"
DEFAULT_OUT = APP_ROOT.parent / "data" / "Database"


def load_manifest(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    return [
        row for row in rows
        if (row.get("处理结果") or "") in ("hardlink", "copy")
        and row.get("云端相对路径")
    ]


def scan_remote(mount_root: Path) -> dict[str, int]:
    base = mount_root / "小说书库"
    if not base.is_dir():
        raise SystemExit(f"挂载盘目录不存在：{base}")
    result: dict[str, int] = {}
    for path in base.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(mount_root).as_posix()
        try:
            result[rel] = path.stat().st_size
        except OSError:
            result[rel] = -1
    return result


def backup_db(db_path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = db_path.with_name(f"library-before-cloud-reconcile-{stamp}.db")
    shutil.copy2(db_path, target)
    return target


def apply_matches(db_path: Path, matched: list[dict], retain_days: int) -> tuple[int, int]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    now = datetime.now().replace(microsecond=0)
    retain_until = (now + timedelta(days=max(0, retain_days))).strftime("%Y-%m-%d %H:%M:%S")
    verified_at = now.strftime("%Y-%m-%d %H:%M:%S")
    cloud_rows = 0
    local_rows = 0
    try:
        account = conn.execute(
            "SELECT id FROM accounts WHERE role='primary' AND enabled=1 ORDER BY id LIMIT 1"
        ).fetchone()
        account_id = int(account["id"]) if account else None
        with conn:
            for row in matched:
                file_id = row["file_id"]
                rel = row["cloud_rel"]
                size = int(row["remote_size"])
                old_cloud = conn.execute(
                    "SELECT location_id, path FROM file_locations "
                    "WHERE file_id=? AND kind='cloud' AND path=?",
                    (file_id, rel),
                ).fetchone()
                if old_cloud:
                    conn.execute(
                        "UPDATE file_locations SET state='verified', size=?, account_id=?, "
                        "verified_at=?, note=? WHERE location_id=?",
                        (size, account_id, verified_at, "手工批量上传后回填", old_cloud["location_id"]),
                    )
                else:
                    conn.execute(
                        "INSERT INTO file_locations "
                        "(location_id, file_id, kind, account_id, path, state, size, verified_at, note, created_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (
                            uuid.uuid4().hex, file_id, "cloud", account_id, rel,
                            "verified", size, verified_at,
                            "手工批量上传后回填", verified_at,
                        ),
                    )
                cloud_rows += 1
                # 同一文件以前指向别的名字/别的目录的云端记录，不能继续算“已上传”
                conn.execute(
                    "UPDATE file_locations SET state='stale' "
                    "WHERE file_id=? AND kind='cloud' AND path<>? AND state!='stale'",
                    (file_id, rel),
                )
                for loc in conn.execute(
                    "SELECT location_id, state FROM file_locations "
                    "WHERE file_id=? AND kind='local'",
                    (file_id,),
                ).fetchall():
                    if loc["state"] == "archive_pending_delete":
                        continue
                    conn.execute(
                        "UPDATE file_locations SET state='verified', retain_until=?, verified_at=?, "
                        "note=? WHERE location_id=?",
                        (retain_until, verified_at, "云端已手工上传，等待本地保留期", loc["location_id"]),
                    )
                    local_rows += 1
    finally:
        conn.close()
    return cloud_rows, local_rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--mount", type=Path, default=DEFAULT_MOUNT)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--retain-days", type=int, default=3)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    db_path = args.db.resolve()
    mount = args.mount.resolve()
    manifest = args.manifest.resolve()
    if not db_path.is_file():
        raise SystemExit(f"数据库不存在：{db_path}")
    if not manifest.is_file():
        raise SystemExit(f"上传清单不存在：{manifest}")

    rows = load_manifest(manifest)
    print(f"清单待核对：{len(rows)} 条")
    print("扫描挂载盘……")
    remote = scan_remote(mount)
    print(f"挂载盘发现文件：{len(remote)} 个")

    matched: list[dict] = []
    missing: list[dict] = []
    mismatched: list[dict] = []
    for row in rows:
        rel = row["云端相对路径"].replace("\\", "/")
        expected_size = int(row.get("大小") or 0)
        remote_size = remote.get(rel)
        if remote_size is None:
            missing.append(row)
        elif remote_size != expected_size:
            mismatched.append(row | {"remote_size": remote_size})
        else:
            matched.append(row | {"cloud_rel": rel, "remote_size": remote_size})

    print(f"匹配：{len(matched)}；云端缺失：{len(missing)}；大小不一致：{len(mismatched)}")
    if not args.apply:
        print("dry-run：未写数据库。确认无误后加 --apply。")
        return 0

    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    report_path = args.out / f"云端回填结果-{stamp}.csv"
    with report_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["book_id", "file_id", "书名", "云端相对路径", "本地源路径", "大小", "状态", "远端大小"],
        )
        writer.writeheader()
        for row in matched:
            writer.writerow({**{k: row.get(k, "") for k in writer.fieldnames if k != "状态" and k != "远端大小"},
                             "状态": "matched", "远端大小": row["remote_size"]})
        for row in missing:
            writer.writerow({**{k: row.get(k, "") for k in writer.fieldnames if k != "状态" and k != "远端大小"},
                             "状态": "missing", "远端大小": ""})
        for row in mismatched:
            writer.writerow({**{k: row.get(k, "") for k in writer.fieldnames if k != "状态" and k != "远端大小"},
                             "状态": "size_mismatch", "远端大小": row["remote_size"]})

    backup = backup_db(db_path)
    cloud_count, local_count = apply_matches(db_path, matched, args.retain_days)
    print(f"数据库已回填：cloud 记录 {cloud_count}，local 记录 {local_count}")
    print(f"数据库备份：{backup}")
    print(f"核对报告：{report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
