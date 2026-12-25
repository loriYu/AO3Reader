"""同步体检：把「书库当前版」和「云端真实文件」逐本对一遍。

为什么单独做：版本更新自己的回读校验会读到挂载盘缓存，云端明明是 0 字节也能判过。
这里只用 WebDAV 的 stat（直接问服务器），把 0 字节、大小不符、本地缺失、云端缺失
都记成异常，写进 JSON 报告，界面只报数字。
"""
from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import text

def _report_path(ctx) -> Path:
    return Path(ctx.config.db_path).parent / "sync_audit_report.json"


def audit(ctx, *, book_ids: list[str] | None = None, days: int | None = 1,
          remote: bool = True, progress=None, limit: int = 0,
          workers: int = 6) -> dict:
    """检查当前版文件；book_ids 指定范围，否则按 days 取最近更新的书。

    云端核对走 6 个线程、每个线程自己的 WebDAV 会话：单次 stat 约 0.3 秒，
    串行跑 2000 本要十几分钟，并行后一两分钟。
    """
    params: dict = {}
    where = ["b.deleted_at IS NULL", "f.is_current = 1"]
    if book_ids:
        keys = [str(x) for x in book_ids if x]
        if not keys:
            return {"checked": 0, "ok": 0, "anomalies": [], "by_kind": {}}
        names = []
        for index, value in enumerate(keys):
            key = f"b{index}"
            names.append(f":{key}")
            params[key] = value
        where.append(f"b.book_id IN ({', '.join(names)})")
    elif days and days > 0:
        where.append("b.updated_at >= :since")
        params["since"] = datetime.now() - timedelta(days=days)

    sql = text(f"""
        SELECT b.book_id, b.title, b.author, f.file_id, f.current_name,
               f.size, f.chars,
               (SELECT l.path FROM file_locations l
                 WHERE l.file_id = f.file_id AND l.kind = 'local'
                 ORDER BY CASE l.state WHEN 'trashed' THEN 1 ELSE 0 END LIMIT 1) AS local_path,
               (SELECT l.state FROM file_locations l
                 WHERE l.file_id = f.file_id AND l.kind = 'local'
                 ORDER BY CASE l.state WHEN 'trashed' THEN 1 ELSE 0 END LIMIT 1) AS local_state,
               (SELECT l.path FROM file_locations l
                 WHERE l.file_id = f.file_id AND l.kind = 'cloud'
                 ORDER BY CASE l.state WHEN 'verified' THEN 0 ELSE 1 END LIMIT 1) AS cloud_path,
               (SELECT l.state FROM file_locations l
                 WHERE l.file_id = f.file_id AND l.kind = 'cloud'
                 ORDER BY CASE l.state WHEN 'verified' THEN 0 ELSE 1 END LIMIT 1) AS cloud_state,
               (SELECT l.state FROM file_locations l
                 WHERE l.file_id = f.file_id AND l.kind = 'archive'
                 ORDER BY CASE l.state WHEN 'verified' THEN 0 ELSE 1 END LIMIT 1) AS archive_state,
               (SELECT l.path FROM file_locations l
                 WHERE l.file_id = f.file_id AND l.kind = 'archive'
                 ORDER BY CASE l.state WHEN 'verified' THEN 0 ELSE 1 END LIMIT 1) AS archive_path,
               (SELECT l.note FROM file_locations l
                 WHERE l.file_id = f.file_id AND l.kind = 'archive'
                 ORDER BY CASE l.state WHEN 'verified' THEN 0 ELSE 1 END LIMIT 1) AS archive_note
        FROM books b
        JOIN book_contents c ON c.book_id = b.book_id
        JOIN book_files f ON f.content_id = c.content_id
        WHERE {' AND '.join(where)}
    """)
    with ctx.db.session() as session:
        rows = session.execute(sql, params).all()

    if limit:
        rows = rows[:limit]

    account_id = 0
    if remote:
        try:
            account_id = int(ctx.upload._primary_id() or 0)
        except Exception:  # noqa: BLE001 - 没网盘就只查本地
            account_id = 0

    anomalies: list[dict] = []
    by_kind: dict[str, int] = {}
    checked = 0
    total = len(rows)

    def add(kind: str, row, detail: str) -> None:
        by_kind[kind] = by_kind.get(kind, 0) + 1
        anomalies.append({
            "kind": kind,
            "book_id": row[0],
            "title": row[1],
            "author": row[2] or "",
            "file_id": row[3],
            "name": row[4] or "",
            "size": int(row[5] or 0),
            "local_path": row[7] or "",
            "cloud_path": row[9] or "",
            "archive_path": row[12] or "",
            "archive_note": row[13] or "",
            "detail": detail,
        })

    pending_remote: list = []
    for row in rows:
        size = int(row[5] or 0)
        local_path = row[7] or ""
        local_state = row[8]
        cloud_path = row[9] or ""
        cloud_state = row[10]
        archive_state = row[11]
        local_exists = bool(local_path) and Path(local_path).is_file()
        # 归档后本地被删、或云端校验通过后按保留期清理过本地，都是正常状态；
        # 这两种只看云端，不再报「本地文件不存在」。
        archived = local_state in ("archived_deleted", "cleaned") or archive_state == "verified"
        if not local_exists:
            if not archived:
                add("local_missing", row, f"本地文件不存在：{local_path or '（无本地记录）'}")
        else:
            actual_local = Path(local_path).stat().st_size
            if actual_local != size:
                add("local_size", row, f"本地 {actual_local}B / 库里 {size}B")
        # 本地优先模式下没上传过很正常；只核对“库里说已校验过”的云端记录。
        if cloud_state is None or cloud_state == "stale":
            pass
        elif cloud_state != "verified":
            add("cloud_unverified", row, f"云端记录状态：{cloud_state}")
        elif size == 0:
            add("zero_byte", row, "库里记录就是 0 字节")
        elif account_id:
            pending_remote.append(row)

    if pending_remote:
        from .upload import UploadRouter

        local_session = threading.local()

        def stat_client():
            client = getattr(local_session, "client", None)
            if client is None:
                client = UploadRouter(ctx, account_id).webdav
                local_session.client = client
            return client

        def check_remote(row):
            cloud_path = row[9] or ""
            size = int(row[5] or 0)
            try:
                item = stat_client().stat(cloud_path)
            except Exception as exc:  # noqa: BLE001
                return row, "cloud_stat_failed", f"读取云端失败：{exc}"
            if item is None:
                return row, "cloud_missing", f"云端文件不存在：{cloud_path}"
            remote_size = int(item.size or 0)
            if remote_size != size:
                return row, "cloud_size", f"云端 {remote_size}B / 库里 {size}B：{cloud_path}"
            if remote_size == 0:
                return row, "zero_byte", "云端实际 0 字节"
            return row, "", ""

        done = 0
        if progress is not None:
            progress(0, total, f"并行核对云端 {len(pending_remote)} 本")
        with ThreadPoolExecutor(max_workers=max(1, min(workers, 8))) as pool:
            futures = [pool.submit(check_remote, row) for row in pending_remote]
            for future in as_completed(futures):
                done += 1
                row, kind, detail = future.result()
                if kind:
                    add(kind, row, detail)
                if progress is not None and (done % 20 == 0 or done == len(futures)):
                    progress(done, len(futures), f"云端已核对 {done}/{len(futures)}")

    checked = total
    # 全库顺带扫「旧名副本 / 同书多份正本」，不占当前版核对的时间
    if progress is not None:
        progress(total, total, "顺带核对旧名副本与重复正本…")
    extras = _scan_cloud_copies(ctx)
    # 误标的「旧名副本」（文件名与库内一致、云端 SHA 也一致）自动转正，不再报给人看
    reclaimed = 0
    if account_id and any(i["kind"] == "stale_cloud_record" for i in extras):
        try:
            info = ctx.upload.reclaim_mislabeled_stale()
            reclaimed = len(info["fixed"])
            if reclaimed:
                extras = _scan_cloud_copies(ctx)
                if progress is not None:
                    progress(total, total, f"自动修正 {reclaimed} 条误标的旧名副本")
        except Exception:  # noqa: BLE001 - 自愈失败不影响体检结论
            reclaimed = 0
    for item in extras:
        by_kind[item["kind"]] = by_kind.get(item["kind"], 0) + 1
    anomalies.extend(extras)
    if progress is not None:
        progress(total, total, "体检完成")

    # 「同一本书多份正本」「旧名记录」是全库顺带扫出来的，不算进本次范围的 ok 数
    scope_kinds = {"cloud_extra_copy", "stale_cloud_record"}
    scope_anomalies = [a for a in anomalies if a.get("kind") not in scope_kinds]
    report = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "scope": {"book_ids": len(book_ids) if book_ids else 0, "days": days},
        "checked": checked,
        "ok": max(0, checked - len({a['book_id'] for a in scope_anomalies})),
        "anomalies": anomalies,
        "by_kind": by_kind,
        "reclaimed": reclaimed,
    }
    path = _report_path(ctx)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    report["report_path"] = str(path)
    return report


def _scan_cloud_copies(ctx) -> list[dict]:
    """全库扫两类「当前版比对」看不见的问题：

    - cloud_extra_copy：同一本书在云端有 2 份以上 verified 正本（改名后新旧都在传）
    - stale_cloud_record：还有 stale 记录挂着（旧名副本、或同一路径的重复记账）

    数据量小（几万条记录），每轮体检顺带全量扫一遍，不依赖 days 范围。
    """
    sql = text("""
        SELECT b.book_id, b.title, b.author, l.path, l.state
        FROM books b
        JOIN book_contents c ON c.book_id = b.book_id
        JOIN book_files f ON f.content_id = c.content_id
        JOIN file_locations l ON l.file_id = f.file_id
        WHERE l.kind = 'cloud' AND b.deleted_at IS NULL
          AND l.path IS NOT NULL AND l.path <> ''
    """)
    with ctx.db.session() as session:
        rows = session.execute(sql).all()

    grouped: dict[str, dict] = {}
    for book_id, title, author, path, state in rows:
        item = grouped.setdefault(
            str(book_id),
            {"title": title, "author": author or "", "verified": set(), "stale": set()},
        )
        if state == "verified":
            item["verified"].add(path)
        elif state == "stale":
            item["stale"].add(path)

    out: list[dict] = []
    for book_id, item in grouped.items():
        base = {
            "book_id": book_id,
            "title": item["title"],
            "author": item["author"],
            "file_id": "",
            "name": "",
            "size": 0,
            "local_path": "",
            "cloud_path": "",
            "archive_path": "",
            "archive_note": "",
        }
        verified = sorted(item["verified"])
        if len(verified) > 1:
            out.append({
                **base,
                "kind": "cloud_extra_copy",
                "cloud_path": verified[0],
                "detail": f"云端同一本书有 {len(verified)} 份正本："
                          + "；".join(p.split("/")[-1] for p in verified[:4]),
            })
        for path in sorted(item["stale"]):
            same = path in item["verified"]
            out.append({
                **base,
                "kind": "stale_cloud_record",
                "cloud_path": path,
                "detail": ("同一路径已有正本，只是多一条重复记录，可清记录"
                           if same else
                           f"旧名/过期记录，云端可能还留着旧文件，核对后可删：{path}"),
            })
    return out


REPAIRABLE = ("cloud_size", "zero_byte", "cloud_missing")


def audit_and_repair(ctx, *, days: int | None = 1, book_ids=None, progress=None,
                     workers: int = 8, repair_workers: int = 6) -> dict:
    """体检后把「云端大小不符 / 0 字节 / 云端文件不见了」按书库当前版重传一次。

    只信本地：本地文件必须存在且大小等于库里记录，才拿它覆盖云端；
    覆盖后重新 stat，仍不一致就留在异常里等人工看。

    重传是多线程的：一本一次 PUT 约 5~10 秒，一百多本串行要十几分钟，
    六个并发能把这一半时间的等待压掉。
    """
    report = audit(ctx, book_ids=book_ids, days=days, remote=True,
                   progress=progress, workers=workers)
    targets = [a for a in report["anomalies"] if a.get("kind") in REPAIRABLE]
    fixed: list[dict] = []
    failed: list[dict] = []
    if not targets:
        report["repaired"] = 0
        report["repair_failed"] = 0
        return report

    from .upload import UploadRouter, mark_local_verified

    account_id = int(ctx.upload._primary_id() or 0)
    if not account_id:
        report["repaired"] = 0
        report["repair_failed"] = len(targets)
        return report
    import tempfile
    import threading
    import zipfile
    from concurrent.futures import ThreadPoolExecutor

    _local = threading.local()

    def webdav():
        client = getattr(_local, "client", None)
        if client is None:
            client = UploadRouter(ctx, account_id).webdav
            _local.client = client
        return client

    def pick_entry(bundle, item: dict, local_path: Path, expected: int) -> str:
        """在归档包里找这本书的条目。

        归档里同名文件可能被加了「 (1)」「 (2)」去重后缀，所以不能只按本地
        文件名找：先试归档台账里记的条目名，再试本地文件名，最后按「去掉
        去重后缀后同名」兜底，三种都要大小对得上才算。
        """
        names = bundle.namelist()
        wanted_size = expected or 0
        for candidate in (item.get("archive_note") or "", local_path.name):
            if not candidate or candidate not in names:
                continue
            if not wanted_size or bundle.getinfo(candidate).file_size == wanted_size:
                return candidate
        stem = local_path.stem
        for name in names:
            entry_stem = Path(name).stem
            base = entry_stem.rsplit(" (", 1)[0] if entry_stem.endswith(")") else entry_stem
            if base != stem:
                continue
            if wanted_size and bundle.getinfo(name).file_size != wanted_size:
                continue
            return name
        return ""

    def fix_one(item: dict) -> bool:
        local_path = Path(item.get("local_path") or "")
        cloud_path = item.get("cloud_path") or ""
        expected = int(item.get("size") or 0)
        source: Path | None = None
        temp_path: Path | None = None
        if local_path.is_file():
            source = local_path
        else:
            # 本地已归档删除：从归档 zip 里取出对应条目，大小对得上才用。
            archive = item.get("archive_path") or ""
            if archive and expected and Path(archive).is_file():
                try:
                    with zipfile.ZipFile(archive) as bundle:
                        name = pick_entry(bundle, item, local_path, expected)
                        if name:
                            suffix = local_path.suffix or Path(name).suffix or ".txt"
                            temp_path = Path(tempfile.gettempdir()) / (
                                f"ncm_repair_{item['file_id']}"
                                f"_{threading.get_ident()}{suffix}")
                            temp_path.write_bytes(bundle.read(name))
                            source = temp_path
                except (OSError, zipfile.BadZipFile):
                    source = None
        if source is None or not cloud_path:
            item["repair_error"] = item.get("repair_error") or "本地和归档里都取不到原件"
            return False
        try:
            actual = source.stat().st_size
            if expected and actual != expected:
                raise ValueError(f"原件 {actual}B 与库里 {expected}B 不一致，不敢覆盖")
            # 直接走 WebDAV PUT，不经挂载盘：挂载盘会「先报成功、后台慢慢写」，
            # 正是 0 字节假成功的来源。
            webdav().upload(source, cloud_path, overwrite=True,
                            check_exists=False, check_size=False)
            remote = webdav().stat(cloud_path)
            if remote is not None and int(remote.size or 0) == actual:
                # 云端补上了，本地那条「待上传」记账也要一起转正，否则底栏数字对不上按钮
                try:
                    with ctx.db.session() as s:
                        mark_local_verified(s, item.get("file_id") or "")
                except Exception:  # noqa: BLE001
                    pass
                return True
            item["repair_error"] = (
                f"回读 {int(remote.size or 0) if remote is not None else -1}B"
                f" 与原件 {actual}B 不一致")
            return False
        except Exception as exc:  # noqa: BLE001
            item["repair_error"] = f"{type(exc).__name__}：{exc}"
            return False
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink()
                except OSError:
                    pass

    done = 0
    lock = threading.Lock()

    def task(item: dict) -> None:
        nonlocal done
        ok = fix_one(item)
        with lock:
            (fixed if ok else failed).append(item)
            done += 1
            if progress is not None:
                progress(done, len(targets), f"重传《{item.get('title') or ''}》")

    with ThreadPoolExecutor(max_workers=max(1, int(repair_workers))) as pool:
        list(pool.map(task, targets))

    report["repaired"] = len(fixed)
    report["repair_failed"] = len(failed)
    report["repair_details"] = {"fixed": fixed, "failed": failed}
    try:
        Path(report["report_path"]).write_text(
            json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass
    return report

