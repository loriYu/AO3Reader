"""后台监控 Cloudreve 手工批量上传进度。

只读 Cloudreve 的 meta.db，不扫描挂载盘、不下载文件。
每 60 秒追加一行到 上传监控.csv，并更新 上传监控状态.txt。
用法：
    python monitor_cloudreve_upload.py --once
    python monitor_cloudreve_upload.py
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import os
import sqlite3
import subprocess
import time
from pathlib import Path

MANIFEST = Path(r"F:\NCM\data\UploadReady\上传清单.csv")
META_DB = Path(r"C:\Users\123\.cloudreve\meta.db")
OUT_DIR = Path(r"F:\NCM\data\UploadReady")
OUT_CSV = OUT_DIR / "上传监控.csv"
STATUS_TXT = OUT_DIR / "上传监控状态.txt"
EVENT_TXT = OUT_DIR / "上传监控事件.txt"
MOUNT_PREFIX = "F:/NCM/_cloud_mount/小蓝云盘/"
FIELDS = [
    "时间", "已完成", "运行中", "待传", "已取消", "失败",
    "已传GB", "总GB", "数量完成率", "字节完成率",
    "每分钟", "剩余小时", "客户端进程", "备注",
]


def load_manifest() -> tuple[dict[str, int], dict[str, str]]:
    sizes: dict[str, int] = {}
    cats: dict[str, str] = {}
    with MANIFEST.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            rel = (row.get("云端相对路径") or "").replace("\\", "/")
            if rel:
                sizes[rel] = int(row.get("大小") or 0)
                cats[rel] = row.get("分类目录") or "未知"
    return sizes, cats


def process_alive() -> bool:
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq cloudreve-desktop.exe", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=8,
            creationflags=0x08000000,
        )
        return "cloudreve-desktop.exe" in (out.stdout or "").lower()
    except Exception:
        return False


def snapshot(sizes: dict[str, int], cats: dict[str, str]) -> dict:
    conn = sqlite3.connect(
        "file:" + META_DB.as_posix() + "?mode=ro&immutable=1",
        uri=True, timeout=10,
    )
    try:
        rows = conn.execute("select status, local_path from task_queue").fetchall()
    finally:
        conn.close()

    counters: collections.Counter = collections.Counter()
    done: set[str] = set()
    for status, path in rows:
        path = (path or "").replace("\\", "/")
        if not path.startswith(MOUNT_PREFIX):
            continue
        rel = path[len(MOUNT_PREFIX):]
        if rel not in sizes:
            continue
        counters[status] += 1
        if status == "completed":
            done.add(rel)

    total_files = len(sizes)
    total_bytes = sum(sizes.values())
    done_bytes = sum(sizes[r] for r in done)
    active = counters["pending"] + counters["running"]
    return {
        "completed": len(done),
        "running": counters["running"],
        "pending": counters["pending"],
        "cancelled": counters["cancelled"],
        "failed": counters["failed"],
        "done_gb": done_bytes / 1e9,
        "total_gb": total_bytes / 1e9,
        "pct_count": len(done) / total_files * 100 if total_files else 0,
        "pct_bytes": done_bytes / total_bytes * 100 if total_bytes else 0,
        "active": active,
    }


def append_csv(row: list) -> None:
    new = not OUT_CSV.exists()
    with OUT_CSV.open("a", encoding="utf-8-sig" if new else "utf-8", newline="") as handle:
        writer = csv.writer(handle)
        if new:
            writer.writerow(FIELDS)
        writer.writerow(row)


def append_event(text: str) -> None:
    with EVENT_TXT.open("a", encoding="utf-8") as handle:
        handle.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}\t{text}\n")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=60)
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sizes, cats = load_manifest()
    last_completed = None
    last_time = None
    last_change_at = dt.datetime.now()
    last_stall_event = None
    last_failed = None
    last_cancelled = None

    while True:
        now = dt.datetime.now()
        proc = process_alive()
        try:
            snap = snapshot(sizes, cats)
            note = ""
            rate = ""
            eta = ""
            if last_completed is not None and last_time is not None:
                minutes = max((now - last_time).total_seconds() / 60, 1e-9)
                delta = snap["completed"] - last_completed
                rate = delta / minutes
                if rate > 0:
                    eta = snap["active"] / rate / 60
            if last_completed is not None and snap["completed"] != last_completed:
                last_change_at = now
            if last_completed is not None and snap["completed"] == last_completed and snap["active"] > 0:
                stalled_min = (now - last_change_at).total_seconds() / 60
                if stalled_min >= 10 and (
                    last_stall_event is None or (now - last_stall_event).total_seconds() >= 600
                ):
                    append_event(f"警告：已完成数 {snap['completed']} 连续 {stalled_min:.0f} 分钟未增加，运行中={snap['running']}，待传={snap['pending']}")
                    last_stall_event = now
                    note = "可能卡住"
            if last_failed is not None and snap["failed"] > last_failed:
                append_event(f"失败数增加：{last_failed} → {snap['failed']}")
                note = "失败增加"
            if last_cancelled is not None and snap["cancelled"] > last_cancelled:
                append_event(f"取消数增加：{last_cancelled} → {snap['cancelled']}")
                note = "取消增加"
            if not proc:
                append_event("Cloudreve 客户端进程不存在")
                note = "客户端未运行"

            row = [
                f"{now:%Y-%m-%d %H:%M:%S}", snap["completed"], snap["running"], snap["pending"],
                snap["cancelled"], snap["failed"], f"{snap['done_gb']:.2f}", f"{snap['total_gb']:.2f}",
                f"{snap['pct_count']:.2f}%", f"{snap['pct_bytes']:.2f}%",
                "" if rate == "" else f"{rate:.1f}",
                "" if eta == "" else f"{eta:.1f}",
                "运行" if proc else "未运行", note,
            ]
            append_csv(row)
            status = (
                f"{now:%Y-%m-%d %H:%M:%S} 已完成 {snap['completed']}，"
                f"运行中 {snap['running']}，待传 {snap['pending']}，"
                f"取消 {snap['cancelled']}，失败 {snap['failed']}，"
                f"体积 {snap['done_gb']:.2f}/{snap['total_gb']:.2f}GB（{snap['pct_bytes']:.2f}%），"
                f"速度 {rate if rate != '' else '-'} 本/分钟，预计剩余 {eta if eta != '' else '-'} 小时"
            )
            STATUS_TXT.write_text(status + "\n", encoding="utf-8")
            print(status, flush=True)
            last_completed = snap["completed"]
            last_time = now
            last_failed = snap["failed"]
            last_cancelled = snap["cancelled"]
            if snap["active"] == 0:
                append_event("上传队列已无待传/运行任务，监控结束")
                break
        except Exception as exc:
            append_event(f"监控异常：{type(exc).__name__}: {exc}")
            print(f"monitor error: {exc}", flush=True)

        if args.once:
            break
        time.sleep(max(10, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
