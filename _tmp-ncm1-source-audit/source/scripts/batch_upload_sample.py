"""首批批量上传验证：从待传队列选 10 本已完结(→S3) + 10 本未完结/未知(→v4)，小文件优先。

默认 dry-run（只列清单，不上传）；加 --apply 经 UploadPipeline 直传，线程池并发可控。
不写 TaskRecord（避免与运行中的客户端队列抢任务）；台账登记由 pipeline 内部完成。

用法：
    & '<venv-python>' '<app>/scripts/batch_upload_sample.py'
    & '<venv-python>' '<app>/scripts/batch_upload_sample.py' --apply --workers 2
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DB_PATH = Path(r"F:\NCM\data\Database\library.db")

BATCH_SQL = """
SELECT f.file_id, f.size, b.completion, b.title, l.path AS local_path
FROM book_files f
JOIN book_contents c ON c.content_id = f.content_id
JOIN books b ON b.book_id = c.book_id AND b.deleted_at IS NULL
JOIN file_locations l ON l.file_id = f.file_id AND l.kind = 'local'
WHERE f.is_current = 1
  AND NOT EXISTS (SELECT 1 FROM file_locations cl
                  WHERE cl.file_id = f.file_id AND cl.kind = 'cloud' AND cl.state = 'verified')
"""


def pick(db: sqlite3.Connection, n_per: int) -> list[dict]:
    rows = [dict(r) for r in db.execute(BATCH_SQL).fetchall()]
    s3 = sorted([r for r in rows if r["completion"] == "已完结"], key=lambda r: r["size"] or 0)
    v4 = sorted([r for r in rows if r["completion"] != "已完结"], key=lambda r: r["size"] or 0)
    return s3[:n_per] + v4[:n_per]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--per", type=int, default=10, help="每盘首批数量")
    args = ap.parse_args()

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    picks = pick(con, args.per)
    con.close()

    print(f"首批 {len(picks)} 本（S3 {sum(p['completion']=='已完结' for p in picks)} / "
          f"v4 {sum(p['completion']!='已完结' for p in picks)}）")
    for p in picks:
        print(f"  {p['file_id'][:8]} | {p['completion']} | {p['size']} | {p['title'][:26]}")

    if not args.apply:
        print("\n[dry-run] 未上传、未写台账。加 --apply 执行。")
        return 0

    from novelcloud.app import AppContext
    from novelcloud.core.tasks import TaskContext

    ctx = AppContext()
    results: list[dict] = []

    def run_one(p: dict) -> dict:
        fid = p["file_id"]
        info = ctx.upload_pipeline._file_info(fid)
        if info is None or not os.path.isfile(info["local_path"]):
            return {"file_id": fid, "title": p["title"], "result": "skipped",
                    "error": "本地缺失", "account": None}
        aid = ctx.upload._account_for(info["completion"])
        payload = {"file_id": fid, "account_id": aid, "batch_count": len(picks),
                   "overwrite": False}
        task = TaskContext(task_id=f"batch-{fid[:8]}", task_type="upload",
                           payload=payload, center=ctx.task_center)
        try:
            ctx.upload_pipeline(task)
            return {"file_id": fid, "title": info["title"], "result": "ok",
                    "account": aid, "error": ""}
        except Exception as exc:  # noqa: BLE001
            return {"file_id": fid, "title": info["title"], "result": "failed",
                    "account": aid, "error": f"{type(exc).__name__}: {exc}"}

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(run_one, p) for p in picks]
        for fut in as_completed(futs):
            r = fut.result()
            results.append(r)
            print(f"[{r['result']}] {r['file_id'][:8]} {r['title'][:24]} "
                  f"acc={r['account']} {r['error'][:80]}")

    ok = sum(r["result"] == "ok" for r in results)
    pending = sum(r["result"] != "ok" for r in results)
    print("=" * 64)
    print(f"完成：ok={ok} 未成功={pending} / 共 {len(results)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
