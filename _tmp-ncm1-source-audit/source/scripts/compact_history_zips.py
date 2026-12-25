# -*- coding: utf-8 -*-
"""清掉 2,643 个历史版中仍留在 ZIP 里的 2,621 个物理条目。

数据库和 archive_index 已先清；本脚本只动压缩包。
每个 ZIP 写临时包 -> testzip() -> 条目数/待删条目校验 -> os.replace。
任一包失败只记录，原包保留。
"""
from __future__ import annotations

import csv
import os
import time
import zipfile
from pathlib import Path

CSV_PATH = Path(r"F:\NCM\data\历史版本清单_2643个不同SHA.csv")
LOG_PATH = Path(r"F:\NCM\data\Temp\clean_history_zip.log")
LOG_PATH.parent.mkdir(parents=True, exist_ok=True)


def log(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def main() -> int:
    plan: dict[str, set[str]] = {}
    with CSV_PATH.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("归档条目实际存在") != "是":
                continue
            zp = row.get("归档ZIP", "").strip()
            name = row.get("归档包内名", "").strip()
            if zp and name:
                plan.setdefault(zp, set()).add(name)

    total_zips = len(plan)
    total_entries = sum(len(v) for v in plan.values())
    log(f"计划：{total_zips} 个 ZIP，{total_entries} 个历史条目")
    ok_zips = fail_zips = 0
    saved = 0
    for idx, (zp, drop) in enumerate(sorted(plan.items()), 1):
        src = Path(zp)
        log(f"[{idx}/{total_zips}] {src.name} 待删 {len(drop)}")
        if not src.exists():
            log(f"  跳过：ZIP 不存在 {src}")
            fail_zips += 1
            continue
        tmp = src.with_name(src.name + ".compact.tmp")
        try:
            with zipfile.ZipFile(src) as zin:
                names = set(zin.namelist())
                missing = drop - names
                if missing:
                    raise RuntimeError(f"待删条目不在包里：{sorted(missing)[:3]}")
                before = len(zin.infolist())
                drop_bytes = sum(
                    i.compress_size for i in zin.infolist() if i.filename in drop
                )
                with zipfile.ZipFile(tmp, "w", allowZip64=True) as zout:
                    for info in zin.infolist():
                        if info.filename in drop:
                            continue
                        data = zin.read(info.filename)
                        zout.writestr(info, data)
            with zipfile.ZipFile(tmp) as z:
                bad = z.testzip()
                if bad:
                    raise RuntimeError(f"临时包 CRC 校验失败：{bad}")
                after_names = set(z.namelist())
                if after_names & drop:
                    raise RuntimeError("临时包里仍存在待删条目")
                if len(after_names) != before - len(drop):
                    raise RuntimeError(
                        f"条目数不符：before={before} after={len(after_names)} drop={len(drop)}"
                    )
            os.replace(tmp, src)
            saved += drop_bytes
            ok_zips += 1
            log(f"  完成：{before} -> {before - len(drop)}，释放约 {drop_bytes/1048576:.1f} MB")
        except Exception as exc:  # noqa: BLE001
            fail_zips += 1
            log(f"  失败：{exc}（原包未动）")
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
    log(
        f"结束：成功 {ok_zips}/{total_zips}，失败 {fail_zips}，"
        f"共释放约 {saved/1048576:.1f} MB"
    )
    return 0 if fail_zips == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
