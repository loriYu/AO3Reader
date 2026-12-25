"""Cloudreve 桌面队列跑完后自动关机。

条件：
- 本地时间不早于 2026-11-30 02:00（给网页 L 队列留出完成时间）
- task_queue 中 pending=0 且 running=0，连续两次（间隔 60 秒）
- 执行 shutdown /s /t 120，留 120 秒取消窗口
- failed / cancelled 不阻塞关机，按用户口径留到明天补
"""
import datetime as dt
import sqlite3
import subprocess
import time
from pathlib import Path

DB = Path(r"C:\Users\123\.cloudreve\meta.db")
LOG = Path(r"F:\NCM\data\UploadReady\自动关机监控.txt")
EARLIEST = dt.datetime(2026, 11, 30, 2, 0, 0)


def log(msg: str) -> None:
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{stamp} {msg}\n")


def counts():
    uri = "file:" + DB.as_posix() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        rows = dict(con.execute("SELECT status, COUNT(*) FROM task_queue GROUP BY status"))
        return (
            rows.get("pending", 0),
            rows.get("running", 0),
            rows.get("failed", 0),
            rows.get("completed", 0),
        )
    finally:
        con.close()


def main() -> None:
    log("启动自动关机监控：02:00 后，pending=0 且 running=0 连续两次则关机")
    good = 0
    while True:
        now = dt.datetime.now()
        try:
            pending, running, failed, completed = counts()
            log(f"pending={pending} running={running} failed={failed} completed={completed}")
        except Exception as exc:
            log(f"读取任务库失败：{type(exc).__name__}: {exc}")
            good = 0
            time.sleep(60)
            continue

        if now < EARLIEST:
            good = 0
        elif pending == 0 and running == 0:
            good += 1
        else:
            good = 0

        if good >= 2:
            log("连续两次确认队列为空，执行关机（120 秒后）")
            subprocess.run(
                ["shutdown", "/s", "/f", "/t", "120", "/c", "Cloudreve upload finished"],
                check=False,
            )
            break

        time.sleep(60)


if __name__ == "__main__":
    main()
