"""分批放量上传：从待传队列取未 verified 的 current 文件，按大小升序，分批并发直传。

口径与待传队列一致：is_current=1、书未删、无 cloud verified；分仓按完结状态自动选盘。
失败落 unknown/兜底副本，不中断整批；不覆盖已有同名（冲突记 conflict，不自动覆盖）。

用法：
    # 预览（不传）
    & '<venv-python>' '<app>/scripts/batch_upload_release.py'
    # 先跑第一批 100 本
    & '<venv-python>' '<app>/scripts/batch_upload_release.py' --apply --batch 100 --workers 3 --max 100
    # 全量分批
    & '<venv-python>' '<app>/scripts/batch_upload_release.py' --apply --batch 100 --workers 3
"""
from __future__ import annotations

import argparse
import csv
import os
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DB_PATH = Path(r"F:\NCM\data\Database\library.db")
LOG_CSV = Path(r"F:\NCM\dev\batch_upload_log.csv")

PENDING_SQL = """
SELECT f.file_id, f.size, b.completion, b.title
FROM book_files f
JOIN book_contents c ON c.content_id = f.content_id
JOIN books b ON b.book_id = c.book_id AND b.deleted_at IS NULL
JOIN file_locations l ON l.file_id = f.file_id AND l.kind = 'local'
WHERE f.is_current = 1
  AND NOT EXISTS (SELECT 1 FROM file_locations cl
                  WHERE cl.file_id = f.file_id AND cl.kind = 'cloud' AND cl.state = 'verified')
"""


def pending_list(con: sqlite3.Connection, *, skip_finished: bool = False) -> list[dict]:
    rows = [dict(r) for r in con.execute(PENDING_SQL).fetchall()]
    # --skip-finished：已完结路由缤纷云（备份盘），备份盘暂停时跳过，只传主盘小蓝。
    if skip_finished:
        rows = [r for r in rows if r["completion"] != "已完结"]
    rows.sort(key=lambda r: (r["size"] or 0))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--batch", type=int, default=100)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--max", type=int, default=0, help="本进程最多上传多少本；0=不限制")
    ap.add_argument("--skip-finished", action="store_true",
                    help="跳过已完结（缤纷云备份盘暂停），只传未完结/未知到主盘小蓝")
    args = ap.parse_args()

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    pending = pending_list(con, skip_finished=args.skip_finished)
    con.close()
    print(f"待传队列：{len(pending)} 本（小文件优先）")
    if not args.apply:
        print("[dry-run] 未上传、未写台账。加 --apply 执行。")
        return 0

    from novelcloud.app import AppContext
    from novelcloud.core.tasks import TaskContext

    ctx = AppContext()
    log_new = not LOG_CSV.exists()
    log_fh = LOG_CSV.open("a", newline="", encoding="utf-8-sig")
    writer = csv.writer(log_fh)
    if log_new:
        writer.writerow(["time", "file_id", "title", "completion", "account", "result", "error"])

    def run_one(p: dict) -> dict:
        fid = p["file_id"]
        info = ctx.upload_pipeline._file_info(fid)
        if info is None or not os.path.isfile(info["local_path"]):
            return {"file_id": fid, "title": p["title"], "completion": p["completion"],
                    "account": None, "result": "skipped", "error": "本地缺失"}
        if args.skip_finished and info["completion"] == "已完结":
            return {"file_id": fid, "title": info["title"], "completion": info["completion"],
                    "account": None, "result": "skipped", "error": "缤纷云暂停，已完结留队"}
        aid = ctx.upload._account_for(info["completion"])
        payload = {"file_id": fid, "account_id": aid, "batch_count": args.batch,
                   "overwrite": False}
        task = TaskContext(task_id=f"rel-{fid[:8]}", task_type="upload",
                           payload=payload, center=ctx.task_center)
        try:
            ctx.upload_pipeline(task)
            return {"file_id": fid, "title": info["title"], "completion": info["completion"],
                    "account": aid, "result": "ok", "error": ""}
        except Exception as exc:  # noqa: BLE001
            return {"file_id": fid, "title": info["title"], "completion": info["completion"],
                    "account": aid, "result": "failed",
                    "error": f"{type(exc).__name__}: {exc}"}

    total_ok = total_fail = total_skip = 0
    start = time.time()
    idx = 0
    while idx < len(pending):
        if args.max and total_ok + total_fail + total_skip >= args.max:
            break
        batch = pending[idx:idx + args.batch]
        idx += len(batch)
        print("=" * 60)
        print(f"批次 {idx // args.batch}：{len(batch)} 本（累计 {idx}/{len(pending)}）")
        results: list[dict] = []
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = [ex.submit(run_one, p) for p in batch]
            for fut in as_completed(futs):
                results.append(fut.result())

        for r in results:
            writer.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), r["file_id"], r["title"],
                             r["completion"], r["account"], r["result"], r["error"][:300]])
        log_fh.flush()

        ok = sum(r["result"] == "ok" for r in results)
        fail = sum(r["result"] == "failed" for r in results)
        skip = sum(r["result"] == "skipped" for r in results)
        total_ok += ok; total_fail += fail; total_skip += skip
        print(f"本批 ok={ok} failed={fail} skipped={skip} | 累计 ok={total_ok} fail={total_fail} skip={total_skip}")
        for r in results:
            if r["result"] != "ok":
                print(f"  [{r['result']}] {r['file_id'][:8]} {r['title'][:22]} {r['error'][:70]}")

        # 一批全失败：中止，避免对后端持续报错
        if results and ok == 0 and fail + skip == len(results):
            print("!! 本批全部失败，中止放量，请先排查。")
            break

    log_fh.close()
    print("=" * 60)
    print(f"结束：ok={total_ok} failed={total_fail} skipped={total_skip}，用时 {time.time()-start:.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
