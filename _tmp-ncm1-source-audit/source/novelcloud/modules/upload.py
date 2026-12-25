"""上传主网盘 + 校验 + 本地保留倒计时 + 本地清理。

规则（对应需求 15、16、20 章）：
* 云端路径统一为「小说书库/已完结|未完结|完结未知/A-Z|#/文件名」。
* WebDAV 只做控制面和回退：建目录、查存在、改名/移动、删除、校验。
* 批量/大文件优先走 Cloudreve 桌面客户端挂载盘；复制只算写缓存，必须回读云端同大小才算成功。
* 客户端不可用时，≤ WebDAV 安全上限（约 1.9MB）才回退 WebDAV；更大的文件明确报错，不硬塞。
* 上传前先查同名；**云端已存在且内容不同 → 停下等用户确认**，绝不覆盖。
* 上传后必须用 PROPFIND 回读大小校验，失败就导出副本并标记失败。
* 本地文件只有"云端已校验通过 + 到了保留期"才允许清理，且清理前重新算哈希。
"""
from __future__ import annotations

import json
import shutil
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..constants import Completion, LocationKind, TaskStatus
from ..core.logs import audit
from ..core.safety import SafetyError
from ..core.tasks import TaskCancelled
from ..core.util import human_size, sha256_file
from ..db.models import Account, Book, BookContent, BookFile, FileLocation, TaskRecord
from sqlalchemy import and_, text
from .cloudreve_mount import CloudreveMountClient, MountCancelled, MountError
from .cloudreve_api import CloudreveAPI, CloudreveAPIError, CloudreveConflict, CloudreveTooLarge
from .naming import sanitize, strip_version_tags, build_name
from .webdav import WebDAVConflict, WebDAVError, WebDAVTooLarge
from .s3 import S3Error, S3Conflict, S3TooLarge

ROOT_DIR = "小说书库"
UNKNOWN_DIR = "完结未知"
ARCHIVE_DIR = "_旧版"


def mark_local_verified(session, file_id: str) -> int:
    """云端这条已经校验通过时，把同名文件的本地记账从「待上传」转成「已校验」。

    底栏「待上传文件」数的是本地 location 的 pending/cloud_pending 状态；
    只写云端、不写本地，就会出现「底栏说有 44 个待上传，点上传又说没有」。
    返回转正的条数。
    """
    if not file_id:
        return 0
    result = session.execute(text(
        "UPDATE file_locations SET state = 'verified' "
        "WHERE file_id = :fid AND kind = 'local' AND state IN ('pending', 'cloud_pending')"
    ), {"fid": file_id})
    return int(getattr(result, "rowcount", 0) or 0)


def archive_cloud_copy(client, path: str, title: str) -> str | None:
    """把云端旧副本挪进云盘根目录的 ``_旧版/<书名>/``，返回新路径；不动就返回 None。

    为什么放书库外面：``_旧版`` 若放在 小说书库 里，会被当成一个分类目录，OPDS /
    阅读器 / 云端管理器都会把旧版又列一遍。放到书库同级，书库目录里每本只剩一份。
    为什么挪不删：换版本后旧文件直接删没得回头；MOVE 不重传、不占上传带宽。
    """
    path = (path or "").strip("/")
    if not path:
        return None
    folder = f"{ARCHIVE_DIR}/{(sanitize(title) or '未命名')[:80]}"
    try:
        client.mkdirs(folder)
    except Exception:  # noqa: BLE001 - 建不了目录就走不成，交给上层记账
        return None
    name = Path(path).name
    stem, suffix = Path(name).stem, Path(name).suffix
    candidate = f"{folder}/{name}"
    index = 2
    while True:
        try:
            if client.stat(candidate) is None:
                break
        except Exception:  # noqa: BLE001
            pass
        candidate = f"{folder}/{stem}（旧{index}）{suffix}"
        index += 1
        if index > 50:
            return None
    try:
        client.move(path, candidate, overwrite=False)
    except Exception:  # noqa: BLE001
        return None
    return candidate


def _now() -> datetime:
    return datetime.now(timezone.utc)


def cloud_letter(title: str) -> str:
    """书名 → 云端 A-Z / # 目录。与归档分组共用同一套规则，避免两边分叉。"""
    from .archiver import letter_for_title

    return letter_for_title(title)


class UploadRouter:
    """WebDAV 控制面 + Cloudreve 挂载盘数据面的上传路由。"""

    def __init__(self, ctx, account_id: int):
        self.ctx = ctx
        self.account_id = account_id
        self.webdav_limit = int(float(ctx.config.get("webdav_max_mb", 1.9)) * 1024 * 1024)
        account = ctx.accounts.get(account_id)
        self.account_kind = (account or {}).get("kind") or ""
        client = ctx.accounts.client(account_id, max_bytes=self.webdav_limit)
        # cloudreve / s3 类型账户：控制面方法与上传直传都走各自后端（方法签名与 WebDAV 对齐）
        if account and account.get("kind") in ("cloudreve", "s3"):
            self.api = client
            self.webdav = client
        else:
            self.api = None
            self.webdav = client
        self.mount = CloudreveMountClient(
            ctx.config.cloudreve_mount_root,
            self.webdav,
            app_id=str(ctx.config.get("cloudreve_app_id", "") or ""),
            wait_seconds=int(ctx.config.get("cloudreve_wait_seconds", 60)),
            verify_timeout_seconds=int(ctx.config.get("cloudreve_verify_timeout_seconds", 600)),
            poll_seconds=int(ctx.config.get("cloudreve_poll_seconds", 5)),
            min_free_bytes=int(float(ctx.config.get("min_free_gb", 1)) * 1024 * 1024 * 1024),
        )

    def should_use_api(self, size: int, batch_count: int = 1) -> bool:
        """是否走 Cloudreve v4 后端直传（脱离挂载盘）。"""
        mode = str(self.ctx.config.get("upload_backend", "auto") or "auto").lower()
        api = getattr(self, "api", None)
        if api is None:
            return False
        if mode == "cloudreve":
            return False
        # cloudreve_api 显式直传；账户本身是 v4 类型时 auto 也直传
        return True

    def should_use_mount(self, size: int, batch_count: int = 1) -> bool:
        mode = str(self.ctx.config.get("upload_backend", "auto") or "auto").lower()
        if mode == "cloudreve":
            return True
        if mode in ("webdav", "cloudreve_api"):
            return False
        if batch_count >= int(self.ctx.config.get("bulk_threshold_files", 20)):
            return True
        return int(size or 0) > self.webdav_limit

    def upload(self, local_path: Path, remote_path: str, *, size: int,
               batch_count: int = 1, task=None, overwrite: bool = False,
               force_mount: bool = False) -> dict:
        mode = str(self.ctx.config.get("upload_backend", "auto") or "auto").lower()

        # v4 后端直传分支：脱离挂载盘，三段式直传 OneDrive
        if self.should_use_api(size, batch_count):
            def api_progress(done: int, total: int) -> None:
                if task is not None and total:
                    task.progress(35 + int(done / total * 35), "云端直传中，等待确认")
            # v4 直传后端启用远端哈希回算核验；S3 本轮维持大小回读（远端 SHA256 核验待办）。
            verify = "hash" if self.account_kind == "cloudreve" else "size"
            try:
                return self.api.upload(
                    local_path, remote_path, overwrite=overwrite, progress=api_progress,
                    verify=verify,
                )
            except CloudreveConflict as exc:
                raise WebDAVConflict(str(exc), detail=exc.detail) from exc
            except CloudreveTooLarge as exc:
                raise WebDAVTooLarge(str(exc), detail=exc.detail) from exc
            except CloudreveAPIError as exc:
                raise WebDAVError(f"Cloudreve v4 上传失败：{exc}", exc.status, exc.detail) from exc
            except S3Conflict as exc:
                raise WebDAVConflict(str(exc), detail=exc.detail) from exc
            except S3TooLarge as exc:
                raise WebDAVTooLarge(str(exc), detail=exc.detail) from exc
            except S3Error as exc:
                raise WebDAVError(f"S3 上传失败：{exc}", exc.status, exc.detail) from exc

        use_mount = self.should_use_mount(size, batch_count)
        # 版本更新这类单文件任务必须优先走客户端：WebDAV 网关 30 秒就 524，
        # 1~2MB 的小文件也可能传不完。用户显式选 webdav 时仍尊重设置。
        if force_mount and mode != "webdav":
            use_mount = True
        if not use_mount:
            return self.webdav.upload(local_path, remote_path, overwrite=overwrite)

        def progress(done: int, total: int) -> None:
            if task is not None and total:
                task.progress(35 + int(done / total * 35), "客户端上传中，等待云端确认")

        def cancelled() -> bool:
            return bool(task is not None and getattr(task, "center", None)
                        and task.center._cancel_flags.get(task.task_id))

        try:
            return self.mount.upload(
                local_path, remote_path, overwrite=overwrite,
                progress=progress, cancel=cancelled,
            )
        except MountCancelled as exc:
            raise TaskCancelled(str(exc)) from exc
        except MountError as exc:
            if force_mount:
                raise WebDAVError(
                    f"Cloudreve 客户端上传失败：{exc}；版本更新已强制走客户端，不回退 WebDAV。"
                    "请确认小蓝云盘客户端已登录并挂载后再重试。"
                ) from exc
            # 大文件回退 WebDAV 必失败（网关约 2.4MB 上限）；只对安全范围内的小文件回退。
            if size > self.webdav_limit:
                raise WebDAVTooLarge(
                    f"Cloudreve 客户端上传未确认：{exc}；文件 {human_size(size)} "
                    f"超过 WebDAV 安全上限 {human_size(self.webdav_limit)}，不能回退 WebDAV。"
                    "请检查客户端登录/挂载目录后重试。"
                ) from exc

            if task is not None:
                task.log(f"Cloudreve 客户端上传失败，回退 WebDAV：{exc}", action="fallback_webdav", level="WARNING")
            # 客户端可能留下半截云端文件；回退前先清掉不同大小的目标，避免 WebDAV 报冲突。
            try:
                existing = self.webdav.stat(remote_path)
                if existing is not None and int(existing.size or 0) != int(size):
                    self.webdav.delete(remote_path)
            except WebDAVError:
                pass
            return self.webdav.upload(local_path, remote_path, overwrite=overwrite)


class UploadService:
    """上传队列的提交与查询（实际执行交给任务中心里的 UploadPipeline）。"""

    def __init__(self, ctx):
        self.ctx = ctx
        # 待上传清单按数据库指纹缓存：书库没变时重复点按钮/状态栏统计不再重算，
        # 这条查询三万多本要 0.5–1 秒。
        self._pending_cache_key = None
        self._pending_cache: list[dict] = []

    # ---------- 选择待上传文件 ----------
    # CROSS JOIN 是故意用来固定连接顺序的：从 book_files 的 is_current 索引出发，
    # 不要让 SQLite 先去扫 kind='local' 的六万条 location。
    _PENDING_SQL = """
        SELECT f.file_id, c.book_id, b.title, b.author, b.completion,
               COALESCE(f.current_name, f.original_name) AS name,
               f.format, f.size, l.path, l.size
        FROM book_files f
        CROSS JOIN book_contents c ON c.content_id = f.content_id
        CROSS JOIN books b ON b.book_id = c.book_id AND b.deleted_at IS NULL
        CROSS JOIN file_locations l ON l.file_id = f.file_id AND l.kind = 'local'
        WHERE f.is_current = 1
          AND NOT EXISTS (
              SELECT 1 FROM file_locations cl
              WHERE cl.file_id = f.file_id AND cl.kind = 'cloud' AND cl.state = 'verified'
          )
    """

    def pending_files(self, book_id: str | None = None) -> list[dict]:
        """当前版本还没传上云的文件。

        以前用 ORM 一行行取、再逐个懒加载 locations/book/content，三万多文件要 28 秒，
        点「上传全部待上传」像卡死。这里一条 SQL 拿全，0.2 秒左右。
        """
        sql = self._PENDING_SQL
        params: dict = {}
        if book_id:
            sql += " AND c.book_id = :book_id"
            params["book_id"] = book_id
        try:
            stamp = self.ctx.library._db_stamp()
        except Exception:  # noqa: BLE001
            stamp = None
        cache_key = (stamp, book_id or "")
        if stamp is not None and self._pending_cache_key == cache_key:
            return list(self._pending_cache)
        with self.ctx.db.session() as s:
            rows = s.execute(text(sql), params).all()
        out = []
        seen: set[str] = set()
        for row in rows:
            file_id = row[0]
            if file_id in seen:
                continue
            seen.add(file_id)
            out.append(
                {
                    "file_id": file_id,
                    "book_id": row[1] or "",
                    "title": row[2] or "",
                    "author": row[3] or "",
                    "completion": row[4] or Completion.UNKNOWN,
                    "name": row[5] or "",
                    "format": row[6],
                    "size": row[9] or row[7] or 0,
                    "local_path": row[8],
                }
            )
        if stamp is not None:
            self._pending_cache_key = cache_key
            self._pending_cache = out
        return out

    def enqueue(self, file_ids: list[str], account_id: int | None = None,
                overwrite: bool = False) -> list[str]:
        """批量入队。一条事务写完全部任务记录，别一个文件一次提交。

        以前 8,574 个文件要 8,574 次 submit（每次 2 个事务 + 2 条审计日志），
        界面线程要跑好几分钟，看着就是「卡死」。

        ``account_id`` 显式指定时照用；不传则逐条按完结状态分仓：已完结→备份盘，
        未完结/未知→主盘。``overwrite`` 为 True 时，遇到云端同名旧版本直接用本地
        当前版覆盖，不再逐本停在冲突确认；默认 False，保留现有安全确认。
        """
        explicit = account_id
        if explicit is None and not self._primary_id():
            raise ValueError("还没有配置主网盘账户，请先在「网盘账户」里添加并测试连接")
        ids = [str(f) for f in file_ids if f]
        if not ids:
            return []
        batch_count = len(ids)
        created: list[str] = []
        with self.ctx.db.session() as s:
            records = []
            for file_id in ids:
                aid = explicit or self._account_for(self._completion_of(file_id))
                if not aid:
                    raise ValueError("还没有配置可用的网盘账户")
                record = TaskRecord(
                    type="upload",
                    status=TaskStatus.PENDING,
                    priority=300,
                    payload=json.dumps(
                        {"file_id": file_id, "account_id": aid,
                         "batch_count": batch_count, "overwrite": bool(overwrite)},
                        ensure_ascii=False,
                    ),
                    message="排队中",
                )
                s.add(record)
                records.append(record)
            s.flush()
            created = [record.task_id for record in records]
        audit(self.ctx.db, "task", "submit",
              f"提交任务 upload × {len(created)}（批量入队）")
        return created

    def _primary_id(self) -> int | None:
        for account in self.ctx.accounts.list_accounts():
            if account["role"] == "primary" and account["enabled"]:
                return account["id"]
        return None

    def _account_for(self, completion: str | None) -> int | None:
        """按完结状态选盘：已完结→备份盘，未完结/未知→主盘；选不到回退主盘。"""
        account = self.ctx.accounts.account_for_completion(completion)
        return account["id"] if account else self._primary_id()

    def _completion_of(self, file_id: str) -> str:
        with self.ctx.db.session() as s:
            row = s.execute(text(
                "SELECT b.completion FROM book_files f "
                "JOIN book_contents c ON c.content_id = f.content_id "
                "JOIN books b ON b.book_id = c.book_id WHERE f.file_id = :fid"
            ), {"fid": file_id}).first()
        return (row[0] if row else "") or Completion.UNKNOWN

    def _file_info(self, file_id: str) -> dict | None:
        """读文件信息；具体实现在 UploadPipeline，避免两套逻辑漂移。"""
        return self.ctx.upload_pipeline._file_info(file_id)

    def _set_upload_state(self, file_id: str, account_id: int | None,
                          remote_path: str, state: str, *,
                          detail: dict | None = None, size: int = 0) -> None:
        """持久化上传状态到对应 CLOUD 位置；崩溃重启后可按状态扫描补偿。"""
        with self.ctx.db.session() as s:
            loc = s.query(FileLocation).filter(
                FileLocation.file_id == file_id,
                FileLocation.kind == LocationKind.CLOUD,
                FileLocation.path == remote_path,
            ).first()
            if loc is None:
                loc = FileLocation(
                    file_id=file_id, kind=LocationKind.CLOUD, path=remote_path,
                    account_id=account_id, size=size, state="pending",
                )
                s.add(loc)
            loc.upload_state = state
            loc.account_id = account_id
            if size:
                loc.size = size
            if detail is not None:
                loc.upload_state_detail = json.dumps(detail, ensure_ascii=False)

    def list_unfinished_uploads(self) -> list[dict]:
        """重启后可检索的未完成上传：uploading / registered / unknown / pending_hash。

        自动重排与远端核对属补偿扫描；本方法仅提供可查询入口。
        """
        states = ("uploading", "registered", "unknown", "pending_hash")
        with self.ctx.db.session() as s:
            rows = s.query(FileLocation).filter(
                FileLocation.kind == LocationKind.CLOUD,
                FileLocation.upload_state.in_(states),
            ).all()
            out = []
            for loc in rows:
                detail = {}
                if loc.upload_state_detail:
                    try:
                        detail = json.loads(loc.upload_state_detail)
                    except Exception:  # noqa: BLE001
                        detail = {}
                out.append({
                    "location_id": loc.location_id,
                    "file_id": loc.file_id,
                    "account_id": loc.account_id,
                    "path": loc.path,
                    "state": loc.upload_state,
                    "size": loc.size,
                    "detail": detail,
                })
            return out

    # ---------- 未完成上传远端核查 ----------
    def reconcile_unfinished_uploads(self) -> list[dict]:
        """核查未完成上传在远端的实际状态：先核对远端，再决定恢复/重试/人工处理。

        结论（``conclusion``）：
        * ``missing``        远端不存在：未写，待人工确认后再传，不盲目重传；
        * ``same_size``      远端存在且大小一致：远端已写，可补登记，不重复上传；
        * ``size_mismatch``  远端存在但大小不一致：人工处理，不自动删/覆盖/切后端；
        * ``check_failed``   核查连接/查询失败：保留原状态与诊断，待下次再核。

        本方法只做远端只读核查与诊断记录：不上传、不删除远端对象、不清理本地文件、
        不自动切换 WebDAV；恢复/重试由上层人工或任务流程在核查结论明确后触发。
        """
        records = self.list_unfinished_uploads()
        out: list[dict] = []
        for rec in records:
            account_id = rec.get("account_id")
            remote_path = rec["path"]
            expected_size = int(rec.get("size") or 0)
            conclusion = "check_failed"
            remote_size: int | None = None
            note = ""
            try:
                client = (self.ctx.accounts.client(account_id)
                          if account_id is not None else None)
                item = client.stat(remote_path) if client is not None else None
                if item is None:
                    conclusion = "missing"
                else:
                    remote_size = int(item.size or 0)
                    if expected_size and remote_size != expected_size:
                        conclusion = "size_mismatch"
                    else:
                        conclusion = "same_size"
            except Exception as exc:  # noqa: BLE001
                conclusion = "check_failed"
                remote_size = None
                note = f"{type(exc).__name__}: {exc}"
            self._record_check(rec, conclusion, remote_size, note)
            out.append({**rec, "conclusion": conclusion,
                        "remote_size": remote_size, "note": note})
        return out

    def _record_check(self, rec: dict, conclusion: str,
                      remote_size: int | None, note: str) -> None:
        """把核查结论追加到上传状态诊断；不改动 upload_state，不触发重传。"""
        with self.ctx.db.session() as s:
            loc = s.get(FileLocation, rec["location_id"])
            if loc is None:
                return
            detail = rec.get("detail") or {}
            detail["last_check"] = _now().isoformat()
            detail["check_conclusion"] = conclusion
            detail["remote_size"] = remote_size
            if note:
                detail["check_error"] = note
            loc.upload_state_detail = json.dumps(detail, ensure_ascii=False)

    def reverify_unfinished(self, location_id: str) -> dict:
        """对一条未完成/待核验记录做幂等远端复核与补登记入口。

        幂等保证：
        * 已是 verified → 直接返回 ``already_verified``，不下载、不新增任务/记录；
        * 复用现有云位置补登记，不新建 FileLocation；不新建上传任务；不删本地文件。

        核验口径：``same_size`` 只表示远端尺寸一致，**不代表内容一致**；必须再过
        远端 SHA256 核验：
        * ``matched``   哈希一致 → 幂等补登记 verified；
        * ``pending_hash`` 远端哈希不可读/不可算 → 保持 pending_hash，不冒充成功；
        * ``hash_mismatch`` 哈希不一致 → 不登记，记诊断；
        * ``missing / size_mismatch / check_failed`` → 不登记。
        """
        with self.ctx.db.session() as s:
            loc = s.get(FileLocation, location_id)
            if loc is None:
                return {"conclusion": "not_found", "location_id": location_id}
            if loc.kind != LocationKind.CLOUD:
                return {"conclusion": "not_cloud", "location_id": location_id}
            if loc.state == "verified" and loc.upload_state == "verified":
                return {"conclusion": "already_verified", "location_id": location_id}
            file_id = loc.file_id
            account_id = loc.account_id
            remote_path = loc.path
            expected_size = int(loc.size or 0)
            detail = {}
            if loc.upload_state_detail:
                try:
                    detail = json.loads(loc.upload_state_detail)
                except Exception:  # noqa: BLE001
                    detail = {}
            rec = {"location_id": location_id, "file_id": file_id,
                   "account_id": account_id, "path": remote_path,
                   "size": expected_size, "detail": detail}

        info = self._file_info(file_id)
        local_sha = (info or {}).get("sha256") or ""

        try:
            client = (self.ctx.accounts.client(account_id)
                      if account_id is not None else None)
            item = client.stat(remote_path) if client is not None else None
        except Exception as exc:  # noqa: BLE001
            self._record_check(rec, "check_failed", None, f"{type(exc).__name__}: {exc}")
            return {"conclusion": "check_failed", "location_id": location_id,
                    "note": f"{type(exc).__name__}: {exc}"}

        if item is None:
            self._record_check(rec, "missing", None, "")
            return {"conclusion": "missing", "location_id": location_id}
        remote_size = int(item.size or 0)
        if expected_size and remote_size != expected_size:
            self._record_check(rec, "size_mismatch", remote_size, "")
            return {"conclusion": "size_mismatch", "location_id": location_id,
                    "remote_size": remote_size}

        # same_size：仅大小一致，继续远端 SHA256 核验，不凭尺寸登记。
        verdict, remote_sha = UploadPipeline._hash_verify(client, remote_path, local_sha)
        if verdict == "matched":
            self.ctx.upload_pipeline._mark_verified(
                account_id, file_id, remote_path, expected_size, local_sha, None)
            self._set_upload_state(
                file_id, account_id, remote_path, "verified",
                detail={"remote_path": remote_path, "phase": "reverify_verified",
                        "remote_size": remote_size},
                size=expected_size,
            )
            return {"conclusion": "verified", "location_id": location_id,
                    "hash_status": "matched", "remote_size": remote_size}
        if verdict == "mismatch":
            # 明确结论：远端存在且哈希已算、与本地不一致 → 冲突态，待人工处理；
            # 不是结果未知，不进 unknown；不登记 verified。
            self._record_check(rec, "hash_mismatch", remote_size,
                               "远端 SHA256 与本地不一致")
            self._set_upload_state(
                file_id, account_id, remote_path, "conflict",
                detail={"remote_path": remote_path, "phase": "hash_conflict",
                        "conclusion": "hash_mismatch", "remote_size": remote_size},
                size=expected_size,
            )
            return {"conclusion": "hash_mismatch", "location_id": location_id,
                    "remote_size": remote_size}

        if verdict == "unsupported":
            # 后端不提供远端 SHA256（既有 WebDAV/S3 过渡通道）：对齐原有大小回读兼容，
            # 仅按大小核验补登记；detail 显式标注 size_only，不冒充 SHA256 内容核验通过。
            self.ctx.upload_pipeline._mark_verified(
                account_id, file_id, remote_path, expected_size, local_sha, None)
            self._set_upload_state(
                file_id, account_id, remote_path, "verified",
                detail={"remote_path": remote_path, "phase": "reverify_verified_size_only",
                        "remote_size": remote_size, "hash_check": "size_only",
                        "note": "后端不提供远端 SHA256，仅大小核验，未做内容哈希比对"},
                size=expected_size,
            )
            return {"conclusion": "verified_size_only", "location_id": location_id,
                    "hash_status": "unsupported", "remote_size": remote_size}

        # pending_hash：后端有哈希能力但本次暂不可读/不可算，保持待复核，稍后再核。
        self._set_upload_state(
            file_id, account_id, remote_path, "pending_hash",
            detail={"remote_path": remote_path, "phase": "reverify_hash_pending",
                    "note": "远端哈希待复核（大小一致不代表内容一致）",
                    "remote_size": remote_size},
            size=expected_size,
        )
        return {"conclusion": "pending_hash", "location_id": location_id,
                "hash_status": verdict, "remote_size": remote_size}

    def review_unfinished_uploads(self, progress=None, should_stop=None) -> dict:
        """「复核待核验」聚合入口：先远端只读核查，same_size 再逐条幂等补登记。

        流程：
        1. ``reconcile_unfinished_uploads()`` 只读 stat 远端，得到 missing / same_size /
           size_mismatch / check_failed 结论并写诊断；不重传、不删远端、不清本地。
        2. 仅对 ``same_size`` 条目调 ``reverify_unfinished()`` 继续远端 SHA256 核验与补登记；
           其余结论保留原样，不自动处理。

        返回分组汇总，供界面弹窗展示。``progress(i, total)`` / ``should_stop()`` 为可选回调。
        """
        checked = self.reconcile_unfinished_uploads()
        total = len(checked)
        details: list[dict] = []
        by_conclusion: dict[str, int] = {}

        def _bump(conclusion: str) -> None:
            by_conclusion[conclusion] = by_conclusion.get(conclusion, 0) + 1

        for index, rec in enumerate(checked):
            if should_stop is not None and should_stop():
                break
            location_id = rec["location_id"]
            if rec.get("conclusion") == "same_size":
                try:
                    res = self.reverify_unfinished(location_id)
                    conclusion = res.get("conclusion", "pending_hash")
                except Exception as exc:  # noqa: BLE001
                    conclusion = "check_failed"
                    rec["note"] = f"{type(exc).__name__}: {exc}"
            else:
                conclusion = rec.get("conclusion", "check_failed")
            _bump(conclusion)
            details.append({"location_id": location_id, "file_id": rec.get("file_id"),
                            "path": rec.get("path"), "conclusion": conclusion,
                            "note": rec.get("note", "")})
            if progress is not None:
                progress(index + 1, total)

        return {"total": total, "by_conclusion": by_conclusion, "details": details}

    def fetch_from_cloud(self, file_id: str, dest_dir=None):
        """把云端副本取回本地；实际下载/登记在 UploadPipeline。"""
        return self.ctx.upload_pipeline.fetch_from_cloud(file_id, dest_dir)

    def upload_now(self, file_id: str, account_id: int | None = None,
                   force_mount: bool = True, status=None) -> dict:
        """同步上传一个当前文件并回读校验；用于编辑改名后的“立即重传”。

        不投任务队列：编辑流程要等上传成功后再删旧云端文件、替换 ZIP，
        异步任务拿不到这个时序。全程强制走 Cloudreve 客户端（用户显式选 WebDAV 时除外）。
        """
        info = self._file_info(file_id)
        if info is None:
            raise ValueError("数据库中没有该文件记录")
        local_path = Path(info["local_path"])
        if not local_path.is_file():
            raise ValueError(f"本地文件不存在，无法上传：{local_path}")
        account = account_id or self._account_for(info["completion"])
        if not account:
            raise ValueError("还没有配置可用的网盘账户")
        remote_dir = UploadPipeline._remote_dir(info["completion"], info["title"])
        remote_name = strip_version_tags(info["name"])
        remote_path = f"{remote_dir}/{remote_name}"
        local_size = local_path.stat().st_size
        router = UploadRouter(self.ctx, account)
        if status:
            status(f"上传新文件 {info['name']}（{human_size(local_size)}）…")
        router.webdav.mkdirs(remote_dir)
        # 进入上传：持久化中间态，崩溃重启后可见 uploading。
        self._set_upload_state(
            file_id, account, remote_path, "uploading",
            detail={"remote_path": remote_path, "attempt_at": _now().isoformat(),
                     "phase": "upload"},
            size=local_size,
        )
        try:
            result = router.upload(
                local_path, remote_path, size=local_size, batch_count=1,
                force_mount=force_mount, overwrite=True,
            )
        except Exception as exc:  # noqa: BLE001
            # 请求是否抵达远端未知：置 unknown，待补偿先核对远端再决定重传/清理。
            self._set_upload_state(
                file_id, account, remote_path, "unknown",
                detail={"remote_path": remote_path, "attempt_at": _now().isoformat(),
                        "phase": "upload",
                        "error": f"{type(exc).__name__}: {exc}"},
                size=local_size,
            )
            raise
        try:
            remote = router.webdav.stat(remote_path)
            if remote is None or int(remote.size or 0) != local_size:
                raise WebDAVError(
                    f"上传后回读校验不一致：云端 {remote.size if remote else '不存在'} / "
                    f"本地 {local_size}"
                )
        except Exception as exc:  # noqa: BLE001
            self._set_upload_state(
                file_id, account, remote_path, "unknown",
                detail={"remote_path": remote_path, "attempt_at": _now().isoformat(),
                        "phase": "readback",
                        "error": f"{type(exc).__name__}: {exc}"},
                size=local_size,
            )
            raise
        # 远端已写且回读一致：registered（台账尚未登记）。
        self._set_upload_state(
            file_id, account, remote_path, "registered",
            detail={"remote_path": remote_path, "attempt_at": _now().isoformat(),
                    "phase": "registered", "remote_size": int(remote.size or 0)},
            size=local_size,
        )
        # 远端哈希暂不可读/不可算：落 pending_hash，台账不置 verified，
        # 不用本地哈希/大小/文件名冒充远端校验通过；本地文件保留不删。
        if result.get("hash_status") == "pending_hash":
            self._set_upload_state(
                file_id, account, remote_path, "pending_hash",
                detail={"remote_path": remote_path, "attempt_at": _now().isoformat(),
                        "phase": "hash_pending",
                        "note": result.get("note", "远端哈希待复核"),
                        "remote_size": int(remote.size or 0)},
                size=local_size,
            )
            return {
                "file_id": file_id,
                "remote_path": remote_path,
                "size": local_size,
                "backend": result.get("backend", "webdav"),
                "hash_status": "pending_hash",
            }
        try:
            self.ctx.upload_pipeline._mark_verified(
                account, file_id, remote_path, local_size, info["sha256"], None,
            )
        except Exception as exc:  # noqa: BLE001
            # 远端已写但台账登记失败：保持 registered，待补偿补登记。
            self._set_upload_state(
                file_id, account, remote_path, "registered",
                detail={"remote_path": remote_path, "attempt_at": _now().isoformat(),
                        "phase": "register_failed",
                        "error": f"{type(exc).__name__}: {exc}"},
                size=local_size,
            )
            raise
        self._set_upload_state(
            file_id, account, remote_path, "verified",
            detail={"remote_path": remote_path, "verified_at": _now().isoformat()},
            size=local_size,
        )
        self.ctx.upload_pipeline._archive_old_cloud(info, remote_path, router.webdav, None)
        return {
            "file_id": file_id,
            "remote_path": remote_path,
            "size": local_size,
            "backend": result.get("backend", "webdav"),
        }

    def rename_cloud_book(self, book_id: str, title: str, author: str,
                          completion: str = "") -> dict:
        """云端改名：用服务端 MOVE 把当前版云端文件改成新规范名，不下载正文。

        目标目录按「完结状态 / 书名拼音首字母」重算，和上传规则一致；
        目标已存在就跳过（绝不覆盖）；MOVE 成功但库更新失败时把文件移回去。
        """
        from .naming import build_name

        result = {"moved": [], "skipped": [], "failed": []}
        with self.ctx.db.session() as s:
            book = s.get(Book, book_id)
            if book is None:
                result["failed"].append("书籍不存在")
                return result
            category = (completion or book.completion or "完结未知")
            if category not in (Completion.FINISHED, Completion.UNFINISHED, "完结未知"):
                category = "完结未知"
            seq = int(book.update_seq or 0)
            default_tags = [f"更{seq}"] if seq else []
            jobs = []
            for content in book.contents:
                for file_row in content.files:
                    if not file_row.is_current:
                        continue
                    # 版本标签以文件记录为准（和本地重命名 rename_current_files 对齐），
                    # 否则本地会带（攻宠受·番外全）而云端只剩裸名。
                    version_tags = [t for t in (file_row.version_tag or "").split("、") if t] or default_tags
                    target_name = build_name(
                        title, author, version_tags, "main",
                        (file_row.format or "txt"),
                    )
                    for loc in file_row.locations:
                        if loc.kind == LocationKind.CLOUD and loc.path:
                            jobs.append((loc.location_id, loc.account_id, loc.path, target_name))
        if not jobs:
            return result

        clients: dict[int, object] = {}
        folder = f"{ROOT_DIR}/{category}/{cloud_letter(title)}"
        for location_id, account_id, old_path, target_name in jobs:
            new_path = f"{folder}/{target_name}"
            if new_path == old_path:
                result["skipped"].append(old_path)
                continue
            try:
                key = int(account_id or self._primary_id() or 0)
                if key not in clients:
                    clients[key] = self.ctx.accounts.client(key)
                client = clients[key]
                client.mkdirs(folder)
                if client.exists(new_path):
                    result["skipped"].append(f"{old_path}（目标已存在，未动）")
                    continue
                if not client.move(old_path, new_path, overwrite=False):
                    raise ValueError("云端 MOVE 返回失败")
            except Exception as exc:  # noqa: BLE001
                result["failed"].append(f"{old_path}：{exc}")
                continue
            try:
                with self.ctx.db.session() as s:
                    s.query(FileLocation).filter(
                        FileLocation.location_id == location_id
                    ).update({"path": new_path, "state": "verified"},
                             synchronize_session=False)
            except Exception as exc:  # noqa: BLE001
                try:
                    client.move(new_path, old_path, overwrite=False)
                except Exception:  # noqa: BLE001
                    pass
                result["failed"].append(f"{old_path}：库更新失败已回滚（{exc}）")
                continue
            result["moved"].append(f"{Path(old_path).name} → {Path(new_path).name}")
        return result

    def reclassify_cloud(self, book_ids=None, progress=None, should_stop=None) -> dict:
        """批量把已上云文件按本地当前完结状态/书名重新归类（服务端 MOVE，不下载正文）。

        路径已经一致的会被 :meth:`rename_cloud_book` 自动跳过；这里先在库内批量预判，
        只把云端位置确实落后于本地库的书送进移动，避免全库几万本逐本走一遍 ORM。
        ``book_ids`` 不传 = 全部已上云书，传入则只处理这些。
        """
        result = {"moved": [], "skipped": 0, "failed": [], "total": 0, "unchanged": 0}
        with self.ctx.db.session() as s:
            rows = s.execute(
                text(
                    """
                    SELECT b.book_id, b.title, b.author, b.completion, l.path, f.format
                    FROM books b
                    JOIN book_contents c ON c.book_id = b.book_id
                    JOIN book_files f ON f.content_id = c.content_id AND f.is_current = 1
                    JOIN file_locations l ON l.file_id = f.file_id
                    WHERE b.deleted_at IS NULL AND l.kind = 'cloud' AND l.state = 'verified'
                    """
                )
            ).all()

        def expected_path(title: str, author: str, completion: str, ext: str) -> str:
            category = (completion if completion in
                        (Completion.FINISHED, Completion.UNFINISHED, UNKNOWN_DIR)
                        else UNKNOWN_DIR)
            name = build_name(title, author, [], "main", ext)
            return f"{ROOT_DIR}/{category}/{cloud_letter(title)}/{name}"

        # book_id -> (title, author, completion, 主云端路径, 格式)；一本书可能有多条云端记录，取首条预判
        info: dict[str, tuple] = {}
        for bid, title, author, completion, path, fmt in rows:
            if str(bid) not in info:
                info[str(bid)] = (title or "", author or "", completion or "",
                                  path or "", fmt or "txt")

        wanted = {str(x) for x in book_ids} if book_ids else None
        targets: list[tuple] = []
        unchanged = 0
        for bid, (title, author, completion, path, fmt) in info.items():
            if wanted is not None and bid not in wanted:
                continue
            if path and expected_path(title, author, completion, fmt) == path:
                unchanged += 1
                result["skipped"] += 1
                continue
            targets.append((bid, title, author, completion))

        result["total"] = len(targets)
        result["unchanged"] = unchanged
        for index, (bid, title, author, completion) in enumerate(targets, 1):
            if should_stop and should_stop():
                break
            try:
                one = self.rename_cloud_book(bid, title, author, completion)
                result["moved"].extend(one.get("moved") or [])
                result["skipped"] += len(one.get("skipped") or [])
                result["failed"].extend(one.get("failed") or [])
            except Exception as exc:  # noqa: BLE001 单本失败不阻断其余
                result["failed"].append(f"{title}：{exc}")
            if progress:
                progress(index, result["total"])
        audit(
            self.ctx.db, "upload", "reclassify_cloud",
            f"云端重新归类：移动 {len(result['moved'])}、跳过 {result['skipped']}、"
            f"一致未动 {unchanged}、失败 {len(result['failed'])}",
        )
        return result

    def reclaim_mislabeled_stale(self, max_download_mb: float = 20.0) -> dict:
        """把「文件名与库内一致、云端 SHA 也相同」的 stale 记录自动转回 verified。

        典型的误标来源：版本更新选了「云端延后」→ 本地记 cloud_pending、云端记录记 stale，
        之后云端扫描回填又没把它转正，于是界面把它当成「旧名副本」，底栏还挂着「待上传」。
        实际上云端那份就是当前版。

        三条同时满足才动手：文件名等于 current_name、同路径没有别的 file_id 占着、
        云端大小一致且下载后的 SHA 等于库内记录。只下载这几本，不会全库拉一遍。
        """
        result = {"checked": 0, "fixed": [], "failed": [], "skipped": 0}
        with self.ctx.db.session() as s:
            rows = s.execute(text("""
                SELECT l.location_id, l.file_id, l.path, b.title,
                       f.current_name, f.size, f.sha256
                FROM file_locations l
                JOIN book_files f ON f.file_id = l.file_id
                JOIN book_contents c ON c.content_id = f.content_id
                JOIN books b ON b.book_id = c.book_id
                WHERE l.kind = 'cloud' AND l.state = 'stale' AND b.deleted_at IS NULL
            """)).all()
        if not rows:
            return result
        result["checked"] = len(rows)

        taken_paths: set[str] = set()
        with self.ctx.db.session() as s:
            for path in s.execute(text("""
                SELECT l.path FROM file_locations l
                WHERE l.kind = 'cloud' AND l.state = 'verified'
            """)).all():
                taken_paths.add(str(path[0]))

        limit = int(max_download_mb * 1024 * 1024)
        client = None
        for location_id, file_id, path, title, current_name, size, sha in rows:
            name = Path(path).name
            want = int(size or 0)
            if not current_name or name != current_name:
                result["skipped"] += 1
                continue
            if str(path) in taken_paths:
                # 这条路径已经被某个 verified 占着：那是真重复记账，交给旧名副本流程
                result["skipped"] += 1
                continue
            if want <= 0 or want > limit:
                result["skipped"] += 1
                continue
            try:
                if client is None:
                    account_id = self._primary_id()
                    if not account_id:
                        return result
                    client = self.ctx.accounts.client(account_id)
                item = client.stat(path)
                remote_size = int(item.size or 0) if item else 0
                if not item or remote_size != want:
                    result["failed"].append(f"{name}：云端大小 {remote_size}B / 库内 {want}B")
                    continue
                work = Path(tempfile.mkdtemp(prefix="stale-"))
                try:
                    target = work / name
                    client.download(path, target)
                    got = sha256_file(target)
                    target.unlink(missing_ok=True)
                finally:
                    shutil.rmtree(work, ignore_errors=True)
                if sha and got != sha:
                    result["failed"].append(f"{name}：SHA 与库内不一致")
                    continue
                with self.ctx.db.session() as s:
                    s.query(FileLocation).filter(and_(
                        FileLocation.location_id == location_id,
                        FileLocation.kind == LocationKind.CLOUD,
                        FileLocation.state == "stale",
                    )).update(
                        {"state": "verified", "verified_at": _now(),
                         "note": "文件名与库内一致、云端 SHA 相同，stale 误标已自动修正"},
                        synchronize_session=False,
                    )
                result["fixed"].append(f"{title}：{name}")
                audit(self.ctx.db, "stale_reclaim", "verified",
                      f"{name} 误标为旧名副本，云端 SHA 与库内一致，已自动转正")
            except Exception as exc:  # noqa: BLE001
                result["failed"].append(f"{name}：{exc}")
        return result

    def stale_cloud_plan(self) -> dict:
        """盘点云端「旧名副本」（state=stale），只读不改，给界面出预览。

        分五类：
        - move：同书另有正本、云端这条文件确实存在 → 挪进 `_旧版/<书名>/`，不删
        - record_only：同一路径重复记账，或文件早没了 → 只清这条记录
        - skip_shared：这条路径正被**另一本书**的 verified 用着 → 不许碰
        - skip_no_primary：同书没有别的正本，这条就是唯一副本 → 不许碰
        - unreachable：网盘问不到（账号没配/网络断）→ 先不动
        """
        plan = {"move": [], "record_only": [], "skip_shared": [],
                "skip_no_primary": [], "unreachable": []}
        # 盘点前先自愈：文件名与库内一致、云端 SHA 也一致的 stale 其实不是旧名副本
        try:
            self.reclaim_mislabeled_stale()
        except Exception:  # noqa: BLE001 - 自愈失败就当没发生，不影响下面的盘点
            pass
        with self.ctx.db.session() as s:
            rows = s.execute(text("""
                SELECT l.location_id, l.file_id, l.path, c.book_id, b.title
                FROM file_locations l
                JOIN book_files f ON f.file_id = l.file_id
                JOIN book_contents c ON c.content_id = f.content_id
                JOIN books b ON b.book_id = c.book_id
                WHERE l.kind = 'cloud' AND l.state = 'stale'
            """)).all()
            if not rows:
                return plan
            verified = s.execute(text("""
                SELECT l.path, c.book_id
                FROM file_locations l
                JOIN book_files f ON f.file_id = l.file_id
                JOIN book_contents c ON c.content_id = f.content_id
                WHERE l.kind = 'cloud' AND l.state = 'verified'
            """)).all()
        by_path: dict[str, set[str]] = {}
        by_book: dict[str, set[str]] = {}
        for path, book_id in verified:
            by_path.setdefault(path, set()).add(book_id)
            by_book.setdefault(book_id, set()).add(path)

        client = None
        for location_id, file_id, path, book_id, title in rows:
            base = {"location_id": location_id, "file_id": file_id, "path": path,
                    "book_id": book_id, "book": title}
            owners = by_path.get(path) or set()
            if owners and book_id not in owners:
                plan["skip_shared"].append(base)
                continue
            if owners:
                base["reason"] = "同一路径重复记账"
                plan["record_only"].append(base)
                continue
            primaries = sorted(p for p in (by_book.get(book_id) or set()) if p != path)
            if not primaries:
                plan["skip_no_primary"].append(base)
                continue
            base["primary"] = primaries[0]
            try:
                if client is None:
                    account_id = self._primary_id()
                    client = self.ctx.accounts.client(account_id) if account_id else None
                exists = bool(client and client.exists(path))
            except Exception:  # noqa: BLE001
                exists = None
            if exists is None:
                plan["unreachable"].append(base)
            elif exists:
                plan["move"].append(base)
            else:
                base["reason"] = "云端文件已不存在"
                plan["record_only"].append(base)
        return plan

    def clear_stale_cloud(self, plan: dict | None = None) -> dict:
        """处理旧名副本：能挪的挪进 `_旧版`（不删文件），重复记账的只清记录。

        动手前把整份清单落盘到 Backup\\stale-clean-<时间>.json，
        万一事后要查「它到底删了什么」，这份文件就是凭证。
        """
        plan = plan or self.stale_cloud_plan()
        result = {"moved": [], "dropped": [], "failed": [],
                  "skipped": len(plan["skip_shared"]) + len(plan["skip_no_primary"])
                  + len(plan["unreachable"]), "manifest": ""}
        try:
            folder = Path(self.ctx.config.dir("backup"))
            folder.mkdir(parents=True, exist_ok=True)
            manifest = folder / f"stale-clean-{_now():%Y%m%d-%H%M%S}.json"
            manifest.write_text(
                json.dumps({"at": _now().isoformat(), "plan": plan,
                            "skipped_detail": {
                                "shared": [i["path"] for i in plan["skip_shared"]],
                                "no_primary": [i["path"] for i in plan["skip_no_primary"]],
                                "unreachable": [i["path"] for i in plan["unreachable"]],
                            }}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            result["manifest"] = str(manifest)
        except Exception:  # noqa: BLE001 - 清单写不下来就继续，但要如实报告
            result["manifest"] = ""

        for item in plan["record_only"]:
            try:
                with self.ctx.db.session() as s:
                    s.query(FileLocation).filter(and_(
                        FileLocation.location_id == item["location_id"],
                        FileLocation.kind == LocationKind.CLOUD,
                        FileLocation.state == "stale",
                    )).delete(synchronize_session=False)
                result["dropped"].append(Path(item["path"]).name)
            except Exception as exc:  # noqa: BLE001
                result["failed"].append(f"{Path(item['path']).name}：{exc}")

        client = None
        for item in plan["move"]:
            name = Path(item["path"]).name
            try:
                if client is None:
                    account_id = self._primary_id()
                    client = self.ctx.accounts.client(account_id) if account_id else None
                if client is None:
                    raise ValueError("没有可用的网盘账号")
                new_path = archive_cloud_copy(client, item["path"], item["book"])
                if not new_path:
                    raise ValueError("挪进 _旧版 失败")
            except Exception as exc:  # noqa: BLE001
                result["failed"].append(f"{name}：{exc}")
                continue
            try:
                with self.ctx.db.session() as s:
                    s.query(FileLocation).filter(and_(
                        FileLocation.location_id == item["location_id"],
                        FileLocation.kind == LocationKind.CLOUD,
                        FileLocation.state == "stale",
                    )).update({"path": new_path, "state": "archived"},
                              synchronize_session=False)
            except Exception as exc:  # noqa: BLE001
                try:
                    client.move(new_path, item["path"], overwrite=False)
                except Exception:  # noqa: BLE001
                    pass
                result["failed"].append(f"{name}：库更新失败已挪回（{exc}）")
                continue
            result["moved"].append(f"{name} → _旧版/{item['book']}")
        return result

    def sync_edited_book(self, book_id: str, title: str, author: str, completion: str,
                         safety=None, update_seq=None, tags=None, summary=None,
                         status=None) -> dict:
        """本地缺失但云端有记录时：下载 → 改信息/改名 → 重传 → 删旧云端 → 替换 ZIP。

        旧版不共存。顺序是先替换 ZIP、再上传新文件，最后才删旧云端路径：
        ZIP 替换失败就停在上传之前，旧云端文件仍然是完整可用的；上传失败也不删旧云端。
        """
        from ..core.logs import audit

        result = {
            "title": title, "author": author, "completion": completion,
            "downloaded": [], "renamed": [], "uploaded": [],
            "cloud_deleted": [], "cloud_delete_failed": [], "cloud_skipped": [],
            "archive_replaced": False, "archive_error": "",
        }
        detail = self.ctx.library.book_detail(book_id) or {}
        current_files = [
            item for content in (detail.get("contents") or [])
            for item in (content.get("files") or [])
            if item.get("is_current")
        ]
        if not current_files:
            raise ValueError("找不到这本书的当前文件")
        old_cloud = []
        with self.ctx.db.session() as s:
            for item in current_files:
                for loc in s.get(BookFile, item["file_id"]).locations:
                    if loc.kind == LocationKind.CLOUD:
                        old_cloud.append((loc.account_id, loc.path))
        old_archive = self.ctx.archive.lookup_book(book_id)

        # 1) 只补缺失的当前文件；已经在本地的不重复下载
        for item in current_files:
            local = next((l for l in item.get("locations") or []
                          if l.get("kind") == LocationKind.LOCAL), None)
            if local and Path(local.get("path") or "").is_file():
                continue
            if status:
                status(f"从云端下载 {item.get('current_name') or item.get('file_id')} …")
            downloaded = self.fetch_from_cloud(item["file_id"])
            result["downloaded"].append(str(downloaded))

        # 2) 改数据库信息，并按新书名/作者把本地文件改成规范名
        if status:
            status("改写书籍信息并重命名本地文件…")
        info_result = self.ctx.library.update_book_info(
            book_id, title, author, completion, safety=safety, rename_local=True,
            update_seq=update_seq, tags=tags, summary=summary,
        )
        result["renamed"] = info_result.get("renamed") or []
        result["title"] = info_result.get("title") or title
        result["author"] = info_result.get("author") or author
        result["completion"] = info_result.get("completion") or completion

        # 3) 已经归档过的书：先原地替换 ZIP 条目；失败就停，旧云端文件不删
        if old_archive:
            if status:
                status("替换本地 ZIP 归档条目…")
            row = self.ctx.archive.book_archive_row(book_id)
            if row is None:
                result["archive_error"] = "找不到可归档的本地文件，ZIP 未替换"
                raise ValueError(result["archive_error"])
            try:
                entry = self.ctx.archive.replace_book_entry(book_id, row)
                result["archive_replaced"] = True
                result["archive"] = entry.get("archive") or ""
            except Exception as exc:  # noqa: BLE001
                result["archive_error"] = str(exc)
                raise ValueError(f"ZIP 归档替换失败，云端旧文件未动：{exc}") from exc

        # 4) 上传新文件；失败就保留旧云端文件，不做删除
        for item in current_files:
            if status:
                status(f"重新上传 {item.get('current_name') or item.get('file_id')} …")
            result["uploaded"].append(self.upload_now(item["file_id"]))

        # 5) 删旧云端路径：只删这本书自己的旧路径，且没有别的有效记录共用
        new_paths = {u["remote_path"] for u in result["uploaded"]}
        for account_id, path in old_cloud:
            if not path or path in new_paths:
                continue
            with self.ctx.db.session() as s:
                shared = (
                    s.query(FileLocation)
                    .filter(
                        FileLocation.kind == LocationKind.CLOUD,
                        FileLocation.path == path,
                        FileLocation.state == "verified",
                        FileLocation.file_id.notin_([i["file_id"] for i in current_files]),
                    )
                    .count()
                )
            if shared:
                result["cloud_skipped"].append(path)
                continue
            try:
                client = self.ctx.accounts.client(account_id or self._primary_id())
                existing = client.stat(path)
                if existing is None:
                    result["cloud_deleted"].append(path)
                else:
                    client.delete(path)
                    result["cloud_deleted"].append(path)
                with self.ctx.db.session() as s:
                    s.query(FileLocation).filter(
                        FileLocation.file_id.in_([i["file_id"] for i in current_files]),
                        FileLocation.kind == LocationKind.CLOUD,
                        FileLocation.path == path,
                        FileLocation.state.in_(["stale", "verified"]),
                    ).delete(synchronize_session=False)
            except Exception as exc:  # noqa: BLE001
                result["cloud_delete_failed"].append(f"{path}：{exc}")

        audit(
            self.ctx.db, "upload", "edit_resync_book",
            f"编辑补文件《{result['title']}》：下载 {len(result['downloaded'])}、"
            f"上传 {len(result['uploaded'])}、删旧云端 {len(result['cloud_deleted'])}",
            detail="；".join(result["cloud_delete_failed"]) or "无失败",
        )
        return result

    # ---------- 云端上传记录 ----------
    def cloud_locations(self) -> list[dict]:
        with self.ctx.db.session() as s:
            rows = (
                s.query(FileLocation)
                .filter(FileLocation.kind == LocationKind.CLOUD)
                .order_by(FileLocation.created_at.desc())
                .all()
            )
            return [
                {
                    "location_id": r.location_id,
                    "file_id": r.file_id,
                    "path": r.path,
                    "state": r.state,
                    "size": r.size,
                    "account_id": r.account_id,
                    "created_at": r.created_at,
                }
                for r in rows
            ]


class UploadPipeline:
    """任务类型 upload 的处理体。"""

    def __init__(self, ctx):
        self.ctx = ctx
        # 目录建过一次就记住：并发上传同一目录时，6 个任务不该各建一遍目录
        self._dir_ready: set[str] = set()
        self._dir_locks: dict[str, threading.Lock] = {}
        self._dir_guard = threading.Lock()

    def _set_upload_state(self, file_id: str, account_id: int | None,
                          remote_path: str, state: str, *,
                          detail: dict | None = None, size: int = 0) -> None:
        """持久化上传状态到对应 CLOUD 位置（与 UploadService 同构，供批量链路落态）。"""
        with self.ctx.db.session() as s:
            loc = s.query(FileLocation).filter(
                FileLocation.file_id == file_id,
                FileLocation.kind == LocationKind.CLOUD,
                FileLocation.path == remote_path,
            ).first()
            if loc is None:
                loc = FileLocation(
                    file_id=file_id, kind=LocationKind.CLOUD, path=remote_path,
                    account_id=account_id, size=size, state="pending",
                )
                s.add(loc)
            loc.upload_state = state
            loc.account_id = account_id
            if size:
                loc.size = size
            if detail is not None:
                loc.upload_state_detail = json.dumps(detail, ensure_ascii=False)

    @staticmethod
    def _hash_verify(client, remote_path: str, local_sha: str) -> tuple[str, str | None]:
        """远端 SHA256 核验，返回 ``(verdict, remote_sha)``。

        verdict：
        * ``matched``      远端哈希与本地一致；
        * ``pending_hash`` 远端哈希不可读/不可算；
        * ``mismatch``     远端哈希与本地不一致；
        * ``unsupported``  后端不提供远端哈希核验能力。

        注意：大小一致（same_size）只代表尺寸相同，不代表内容一致；
        只有 ``matched`` 才允许登记为已校验。
        """
        if not hasattr(client, "remote_sha256"):
            return "unsupported", None
        remote_sha = client.remote_sha256(remote_path)
        if remote_sha is None:
            return "pending_hash", None
        if not local_sha or remote_sha != local_sha:
            return "mismatch", remote_sha
        return "matched", remote_sha

    def _ensure_dir(self, account_id: int, client, remote_dir: str, task) -> bool:
        """确保云端目录存在；同一目录只真正建一次。返回本次是否真去建了。"""
        key = f"{account_id}|{remote_dir}"
        with self._dir_guard:
            lock = self._dir_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._dir_locks[key] = lock
        with lock:
            if key in self._dir_ready:
                task.progress(15, f"复用已有目录 {remote_dir}")
                return False
            task.progress(15, f"在云端创建目录 {remote_dir}")
            client.mkdirs(remote_dir)
            self._dir_ready.add(key)
            return True

    # ---------- 入口 ----------
    def __call__(self, task) -> None:  # noqa: ANN001 - TaskContext
        payload = task.payload
        file_id = payload.get("file_id")
        if not file_id:
            raise ValueError("上传任务缺少 file_id")

        info = self._file_info(file_id)
        if info is None:
            raise ValueError("数据库中没有该文件记录")
        account_id = payload.get("account_id") or self.ctx.upload._account_for(info["completion"])
        if not account_id:
            raise ValueError("没有可用的网盘账户")
        local_path = Path(info["local_path"])
        remote_dir = self._remote_dir(info["completion"], info["title"])
        remote_path = f"{remote_dir}/{strip_version_tags(info['name'])}"
        if info["completion"] == Completion.UNKNOWN:
            task.patch(phase="unknown_category", remote_path=remote_path)

        task.progress(5, "检查本地文件与网盘连接")
        if not local_path.is_file():
            raise ValueError(f"本地文件已不存在（可能已被清理）：{local_path}")

        local_size = local_path.stat().st_size
        router = UploadRouter(self.ctx, account_id)
        client = router.webdav
        batch_count = int(payload.get("batch_count") or 1)
        use_mount = router.should_use_mount(local_size, batch_count)
        # 版本更新选择“云端延后”时，本地位置会标成 cloud_pending；
        # 周末批量上传要直接覆盖同名旧版，不能再逐本停在冲突确认。
        deferred = info.get("local_state") == "cloud_pending" or bool(payload.get("overwrite"))

        self._ensure_dir(account_id, client, remote_dir, task)

        # 覆盖保护：云端已有同名文件（exists+stat 是同一个 PROPFIND，只发一次）
        existing = client.stat(remote_path)
        if existing is not None:
            remote_size = existing.size if existing else 0
            if remote_size != local_size:
                serial = int(info.get("update_seq") or 0)
                if serial or deferred:
                    # 连载书 / 版本更新延后同步：云端只留最新一版，直接覆盖
                    task.patch(phase="overwrite", remote_path=remote_path, remote_size=remote_size)
                    if serial:
                        task.log(
                            f"连载更新（更{serial}）：云端旧版 {human_size(remote_size)} 直接覆盖为 "
                            f"{human_size(local_size)}",
                            action="serial_overwrite",
                        )
                    else:
                        task.log(
                            f"延迟同步：云端同名旧版 {human_size(remote_size)} 直接覆盖为 "
                            f"{human_size(local_size)}",
                            action="deferred_overwrite",
                        )
                else:
                    task.patch(phase="conflict", remote_path=remote_path, remote_size=remote_size)
                    task.wait(
                        TaskStatus.WAITING_CONFIRM,
                        f"云端已存在同名文件且大小不同（远端 {human_size(remote_size)} / 本地 {human_size(local_size)}），默认不覆盖",
                    )
            else:
                # 大小一致只代表尺寸相同，不代表内容一致；必须继续远端 SHA256 核验。
                verdict, _ = self._hash_verify(client, remote_path, info["sha256"])
                if verdict == "matched":
                    self._mark_verified(account_id, file_id, remote_path, local_size,
                                        info["sha256"], task, reused=True)
                    self._set_upload_state(
                        file_id, account_id, remote_path, "verified",
                        detail={"remote_path": remote_path, "phase": "reuse_verified",
                                "verified_at": _now().isoformat()},
                        size=local_size,
                    )
                    self._archive_old_cloud(info, remote_path, client, task)
                    task.patch(phase="done", uploaded=False, remote_path=remote_path, reused=True)
                    task.progress(100, "远端 SHA256 一致，幂等登记为已校验")
                    return
                if verdict == "mismatch":
                    # 明确结论：远端存在且哈希已算、与本地不一致 → 冲突态，待人工处理；
                    # 不是结果未知，不进 unknown；不登记 verified。
                    self._set_upload_state(
                        file_id, account_id, remote_path, "conflict",
                        detail={"remote_path": remote_path, "phase": "hash_conflict",
                                "conclusion": "hash_mismatch", "remote_size": local_size},
                        size=local_size,
                    )
                    raise WebDAVError(
                        f"云端同名文件大小一致但 SHA256 不一致：{remote_path}，未标记已校验"
                    )
                if verdict == "pending_hash":
                    # 远端哈希暂不可算：落 pending_hash，不标 verified，保留本地与任务记录。
                    self._set_upload_state(
                        file_id, account_id, remote_path, "pending_hash",
                        detail={"remote_path": remote_path, "phase": "reuse_hash_pending",
                                "note": "远端哈希待复核（大小一致不代表内容一致）",
                                "remote_size": local_size},
                        size=local_size,
                    )
                    task.patch(phase="hash_pending", remote_path=remote_path, size=local_size,
                               hash_status="pending_hash",
                               backend=getattr(router, "account_kind", ""))
                    task.progress(100, "远端哈希待复核（pending_hash），未标记已校验")
                    return
                # unsupported：后端暂不提供远端哈希核验（既有 WebDAV/S3 过渡通道），
                # 维持既有大小回读语义；远端 SHA256 核验列入待办，不冒充内容校验。
                self._mark_verified(account_id, file_id, remote_path, local_size,
                                    info["sha256"], task, reused=True)
                self._set_upload_state(
                    file_id, account_id, remote_path, "verified",
                    detail={"remote_path": remote_path, "phase": "reuse_verified_size_only",
                            "hash_check": "size_only",
                            "note": "后端不提供远端 SHA256，仅大小核验，未做内容哈希比对",
                            "verified_at": _now().isoformat()},
                    size=local_size,
                )
                self._archive_old_cloud(info, remote_path, client, task)
                task.patch(phase="done", uploaded=False, remote_path=remote_path, reused=True)
                task.progress(100, "云端已有同样大小的文件，登记为已校验（大小核验）")
                return

        # WebDAV 回退有网关硬上限；客户端挂载盘不受此限。
        limit = router.webdav_limit
        if not use_mount and local_size > limit:
            exported = self._export_failed_copy(local_path)
            task.patch(phase="too_large", remote_path=remote_path, exported_path=str(exported or ""))
            tip = f"已复制一份到 {exported}，请手动传到网盘对应文件夹，之后重新点「上传选中书籍」做校验登记。" if exported else ""
            raise WebDAVTooLarge(
                f"文件 {human_size(local_size)} 超过 WebDAV 单文件安全上限 {human_size(limit)}，上传失败。{tip}"
                "可把「设置 → 上传模式」改成「自动」或「Cloudreve 客户端」，大文件走客户端通道；"
                "WebDAV 网关单请求约 30 秒超时，即使调大上限也仍可能被掐断（524）。"
            )

        task.progress(35, f"上传 {human_size(local_size)}（{'Cloudreve 客户端' if use_mount else 'WebDAV'}）")
        try:
            result = router.upload(
                local_path, remote_path, size=local_size, batch_count=batch_count, task=task,
                overwrite=deferred,
            )
        except WebDAVConflict as exc:
            task.patch(phase="conflict", remote_path=remote_path)
            task.wait(TaskStatus.WAITING_CONFIRM, str(exc))
            return
        except WebDAVError as exc:
            # 请求是否抵达远端未知：置 unknown，待补偿先核对远端再决定重传/清理。
            self._set_upload_state(
                file_id, account_id, remote_path, "unknown",
                detail={"remote_path": remote_path, "attempt_at": _now().isoformat(),
                        "phase": "upload",
                        "error": f"{type(exc).__name__}: {exc}"},
                size=local_size,
            )
            exported = self._export_failed_copy(local_path)
            task.patch(phase="upload_failed", remote_path=remote_path, exported_path=str(exported or ""))
            if exported:
                raise WebDAVError(
                    f"{exc}\n\n上传失败（已导出至手动上传目录 {exported}）：请手动传到网盘对应文件夹 "
                    f"{remote_dir}，之后重新点「上传选中书籍」做校验登记（大小一致会直接登记，不重传）。"
                ) from exc
            raise

        task.progress(75, f"上传完成，用时 {result['elapsed']}s（{result['speed_kbps']} KB/s），回读校验")
        # 远端哈希暂不可读/不可算：落 pending_hash，不登记为已校验，本地文件保留。
        if result.get("hash_status") == "pending_hash":
            self._set_upload_state(
                file_id, account_id, remote_path, "pending_hash",
                detail={"remote_path": remote_path,
                        "phase": "hash_pending",
                        "note": result.get("note", "远端哈希待复核"),
                        "remote_size": local_size},
                size=local_size,
            )
            task.patch(phase="hash_pending", remote_path=remote_path,
                       size=local_size, hash_status="pending_hash",
                       backend=result.get("backend", "cloudreve_api"))
            task.progress(100, "远端哈希待复核（pending_hash），未标记已校验")
            return
        self._mark_verified(account_id, file_id, remote_path, local_size, info["sha256"], task)
        self._set_upload_state(
            file_id, account_id, remote_path, "verified",
            detail={"remote_path": remote_path, "verified_at": _now().isoformat()},
            size=local_size,
        )
        self._archive_old_cloud(info, remote_path, client, task)
        task.patch(
            phase="done", uploaded=True, remote_path=remote_path,
            size=local_size, elapsed=result["elapsed"], speed_kbps=result["speed_kbps"],
            backend=result.get("backend", "webdav"),
        )
        task.log(f"上传并校验成功（{result.get('backend', 'webdav')}）：{remote_path}", action="upload")

    # ---------- 辅助 ----------
    def export_failed_dir(self) -> Path:
        """上传失败副本目录：设置里配了就用配置，空则用数据目录下 UploadFailed。"""
        configured = str(self.ctx.config.get("export_failed_dir", "") or "").strip()
        return Path(configured) if configured else self.ctx.config.dir("upload_failed")

    def _export_failed_copy(self, local_path: Path) -> Path | None:
        """把成品 txt 复制一份到手动上传目录（不存在自动建、同名追加 (1)(2)）。原文件不移动不修改。"""
        if local_path.suffix.lower() != ".txt" or not local_path.is_file():
            return None
        target_dir = self.export_failed_dir()
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            return None
        name = local_path.name
        dest = target_dir / name
        serial = 1
        while dest.exists():
            dest = target_dir / f"{local_path.stem}({serial}){local_path.suffix}"
            serial += 1
        try:
            shutil.copy2(local_path, dest)
        except OSError:
            return None
        return dest

    def _file_info(self, file_id: str) -> dict | None:
        with self.ctx.db.session() as s:
            row = s.get(BookFile, file_id)
            if row is None:
                return None
            content = s.get(BookContent, row.content_id)
            book = s.get(Book, content.book_id) if content else None
            local = next((loc for loc in row.locations if loc.kind == LocationKind.LOCAL), None)
            return {
                "file_id": row.file_id,
                "book_id": content.book_id if content else "",
                "name": row.current_name or row.original_name,
                "sha256": row.sha256,
                "size": row.size,
                "completion": book.completion if book else Completion.UNKNOWN,
                "title": book.title if book else "",
                "local_path": local.path if local else "",
                "local_state": local.state if local else "",
                "local_location_id": local.location_id if local else "",
                "update_seq": int(row.update_seq or 0),
            }

    @staticmethod
    def _remote_dir(completion: str, title: str = "") -> str:
        if completion == Completion.FINISHED:
            category = Completion.FINISHED
        elif completion == Completion.UNFINISHED:
            category = Completion.UNFINISHED
        else:
            category = UNKNOWN_DIR
        return f"{ROOT_DIR}/{category}/{cloud_letter(title)}"

    def _archive_old_cloud(self, info: dict, remote_path: str, client, task=None) -> int:
        """把这本书留在云端的旧版本挪进 ``_旧版``，保证书库目录里一本只有一份。

        只处理「去掉更N/完结标记后与新版同名」的路径：番外、精校版稳定名不同，
        不会被误挪。只在云端已确认新副本之后调用；挪失败就保留台账，下次再挪。
        """
        book_id = info.get("book_id") or ""
        title = info.get("title") or ""
        target_name = Path(remote_path).name
        if not book_id or client is None:
            return 0
        with self.ctx.db.session() as s:
            rows = s.execute(text("""
                SELECT l.location_id, l.path, l.state FROM file_locations l
                JOIN book_files f ON f.file_id = l.file_id
                JOIN book_contents c ON c.content_id = f.content_id
                WHERE c.book_id = :book_id AND l.kind = 'cloud'
                  AND l.state IN ('verified', 'stale')
                  AND l.path <> :keep AND l.path IS NOT NULL
            """), {"book_id": book_id, "keep": remote_path}).all()
        moved = 0
        for location_id, old_path, _state in rows:
            if strip_version_tags(Path(old_path).name) != target_name:
                continue
            new_path = archive_cloud_copy(client, old_path, title)
            if not new_path:
                if task is not None:
                    task.log(f"旧云端副本挪进 _旧版 失败，台账保留：{old_path}",
                             action="cloud_archive_failed", level="WARNING")
                continue
            with self.ctx.db.session() as s:
                loc = s.get(FileLocation, location_id)
                if loc is not None:
                    loc.path = new_path
                    loc.state = "archived"
                    loc.note = ("旧版已移入 _旧版｜" + (loc.note or ""))[:255]
            moved += 1
            if task is not None:
                task.log(f"旧云端副本已移入 _旧版：{new_path}", action="cloud_archive")
        return moved

    def _mark_verified(self, account_id: int, file_id: str, remote_path: str, size: int,
                       sha256: str, task=None, reused: bool = False) -> None:
        retain_days = int(self.ctx.config.get("retain_local_days", 3))
        retain_until = _now() + timedelta(days=max(0, retain_days))
        with self.ctx.db.session() as s:
            file_row = s.get(BookFile, file_id)
            if file_row is not None:
                file_row.sha256 = sha256 or file_row.sha256
                file_row.size = file_row.size or size
            duplicate = (
                s.query(FileLocation)
                .filter(
                    FileLocation.file_id == file_id,
                    FileLocation.kind == LocationKind.CLOUD,
                    FileLocation.path == remote_path,
                )
                .first()
            )
            # 0 字节空壳不许记成已校验：留在待上传，等补传顶替，避免空壳被当成正本。
            if size <= 0:
                if duplicate is not None:
                    duplicate.state = "pending"
                    duplicate.size = size
                return
            if duplicate is None:
                s.add(
                    FileLocation(
                        file_id=file_id, kind=LocationKind.CLOUD, path=remote_path,
                        state="verified", size=size, sha256=sha256,
                        account_id=account_id, verified_at=_now(),
                        retain_until=retain_until,
                        note="重复上传，已存在同大小文件" if reused else "上传后回读校验通过",
                    )
                )
            else:
                duplicate.state = "verified"
                duplicate.verified_at = _now()
                duplicate.size = size
                duplicate.sha256 = sha256 or duplicate.sha256
                # 换盘重传后刷新落盘账户，避免登记残留旧盘 id（落盘与台账必须一致）
                duplicate.account_id = account_id
            # 同一文件的其他云端记录（典型是改名/改作者之前上传的旧名副本）标成 stale：
            # 否则「云端已有」的判定会一直为真，改了名字也永远排不进待上传
            for other in s.query(FileLocation).filter(
                FileLocation.file_id == file_id,
                FileLocation.kind == LocationKind.CLOUD,
                FileLocation.path != remote_path,
            ).all():
                other.state = "stale"
            for loc in s.query(FileLocation).filter(
                FileLocation.file_id == file_id, FileLocation.kind == LocationKind.LOCAL
            ):
                if size > 0:
                    loc.state = "verified"
                    loc.retain_until = retain_until
                    loc.verified_at = _now()
        audit(
            self.ctx.db, "upload", "verified",
            f"{Path(remote_path).name} → 云端已校验（{human_size(size)}，本地保留至 {retain_until:%Y-%m-%d}）",
            task_id=task.task_id if task is not None else "",
        )

    # ---------- 从云端取回本地（编辑前补文件用） ----------
    def fetch_from_cloud(self, file_id: str, dest_dir: Path | None = None) -> Path:
        """把云端副本下载回书库并登记本地位置。用于「本地文件缺失但有云端记录」时先下载再改名。"""
        from .naming import sanitize

        info = self._file_info(file_id)
        if info is None:
            raise ValueError("数据库中没有该文件记录")
        with self.ctx.db.session() as s:
            cloud = (
                s.query(FileLocation)
                .filter(FileLocation.file_id == file_id, FileLocation.kind == LocationKind.CLOUD,
                        FileLocation.state == "verified")
                .order_by(FileLocation.created_at.desc())
                .first()
            )
            if cloud is None:
                cloud = (
                    s.query(FileLocation)
                    .filter(FileLocation.file_id == file_id, FileLocation.kind == LocationKind.CLOUD)
                    .order_by(FileLocation.created_at.desc())
                    .first()
                )
            local_rows = (
                s.query(FileLocation)
                .filter(FileLocation.file_id == file_id, FileLocation.kind == LocationKind.LOCAL)
                .all()
            )
        if cloud is None:
            raise ValueError("这本书没有云端记录可下载")
        account_id = cloud.account_id or self._primary_id()
        if not account_id:
            raise ValueError("没有可用的主网盘账户")
        client = self.ctx.accounts.client(account_id)
        target_dir = Path(dest_dir) if dest_dir else Path(self.ctx.library_root) / sanitize(info["title"])
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / Path(cloud.path).name
        if target.exists():
            target = self.ctx.safety.unique_path(target)
        client.download(cloud.path, target)
        size = target.stat().st_size
        sha = sha256_file(target)
        with self.ctx.db.session() as s:
            file_row = s.get(BookFile, file_id)
            if local_rows:
                loc = local_rows[0]
                loc.path, loc.state, loc.size, loc.sha256 = str(target), "verified", size, sha
            else:
                s.add(FileLocation(file_id=file_id, kind=LocationKind.LOCAL, path=str(target),
                                   state="verified", size=size, sha256=sha))
            if file_row is not None:
                file_row.current_name = target.name
                file_row.size = size
                file_row.sha256 = sha
        audit(self.ctx.db, "upload", "fetch_from_cloud",
              f"从云端取回 {Path(cloud.path).name} → {target}（{human_size(size)}）")
        return target


class LocalCleanupService:
    """本地清理：只清"云端已校验 + 保留期已到"的本地副本。"""

    def __init__(self, ctx):
        self.ctx = ctx

    def candidates(self) -> list[dict]:
        with self.ctx.db.session() as s:
            rows = (
                s.query(FileLocation)
                .filter(FileLocation.kind == LocationKind.LOCAL, FileLocation.state == "verified")
                .all()
            )
            out = []
            trash_dir = getattr(self.ctx.library, "TRASH_DIR", "_回收站")
            for loc in rows:
                if trash_dir in Path(loc.path).parts:      # 回收站里的文件永远不自动清理
                    continue
                file_row = s.get(BookFile, loc.file_id)
                cloud = (
                    s.query(FileLocation)
                    .filter(FileLocation.file_id == loc.file_id, FileLocation.kind == LocationKind.CLOUD,
                            FileLocation.state == "verified")
                    .first()
                )
                retain = loc.retain_until
                if retain is not None and retain.tzinfo is None:
                    retain = retain.replace(tzinfo=timezone.utc)
                out.append(
                    {
                        "file_id": loc.file_id,
                        "location_id": loc.location_id,
                        "path": loc.path,
                        "size": loc.size,
                        "sha256": loc.sha256,
                        "retain_until": retain,
                        "due": bool(retain and retain <= _now()),
                        "cloud_verified": cloud is not None,
                        "name": (file_row.current_name if file_row else Path(loc.path).name),
                    }
                )
            return out

    def clean(self, location_id: str, task_id: str = "") -> tuple[bool, str]:
        with self.ctx.db.session() as s:
            loc = s.get(FileLocation, location_id)
            if loc is None or loc.kind != LocationKind.LOCAL:
                return False, "没有该本地记录"
            cloud = (
                s.query(FileLocation)
                .filter(FileLocation.file_id == loc.file_id, FileLocation.kind == LocationKind.CLOUD,
                        FileLocation.state == "verified")
                .first()
            )
            if cloud is None:
                return False, "云端尚未校验通过，不能清理"
            if cloud.size and loc.size and cloud.size != loc.size:
                return False, "云端与本地大小不一致，不能清理"
            archived = (
                s.query(FileLocation)
                .filter(
                    FileLocation.file_id == loc.file_id,
                    FileLocation.kind == LocationKind.ARCHIVE,
                    FileLocation.state == "verified",
                )
                .first()
            )
            path = Path(loc.path)
            sha = loc.sha256
        if not path.exists():
            return False, "本地文件已不存在"
        try:
            self.ctx.safety.assert_inside(path, "library")
        except SafetyError as exc:
            return False, f"文件不在书库目录内，拒绝清理：{exc}"
        retain = loc.retain_until
        if retain is not None and retain.tzinfo is None:
            retain = retain.replace(tzinfo=timezone.utc)
        if retain and retain > _now():
            return False, f"未到保留期（保留至 {retain:%Y-%m-%d %H:%M}）"
        if archived is None:
            # 只上传不归档就删本地 = 这份书只剩云端一份，本地 ZIP 归档永远补不进来。
            return False, "还没进本地 ZIP 归档，先归档再清理（否则本地一清就只剩云端一份）"
        if sha and sha256_file(path) != sha:
            return False, "文件哈希与登记不一致（可能被改动），拒绝清理"
        size = path.stat().st_size
        path.unlink()
        self._last_pruned = self._prune_empty_dirs(path.parent)
        with self.ctx.db.session() as s:
            loc = s.get(FileLocation, location_id)
            if loc is not None:
                loc.state = "cleaned"
                loc.note = (loc.note or "") + f"｜已清理（{size}B）"
        audit(self.ctx.db, "cleanup", "local", f"清理本地副本 {path.name}（云端已校验）", task_id=task_id, level="WARNING")
        removed_dirs = self._last_pruned
        if removed_dirs:
            return True, f"已清理（顺带删掉 {removed_dirs} 个空文件夹）"
        return True, "已清理"

    def _prune_empty_dirs(self, start: Path) -> int:
        """清空后从书名目录一路向上删掉空文件夹，止于书库根目录（书库根永不删）。"""
        root = self.ctx.config.dir("library").resolve()
        parent = Path(start).resolve()
        removed = 0
        while parent != root and root in parent.parents:
            try:
                if any(parent.iterdir()):
                    break
                parent.rmdir()
            except OSError:
                break
            removed += 1
            parent = parent.parent
        return removed

    def auto_clean(self) -> dict:
        """自动清理本地中转副本：只处理「云端已校验 + 已过保留期」的，返回统计。

        配置 auto_clean_local 关闭时直接返回空统计，不做任何删除。
        """
        stats = {"files": 0, "dirs": 0, "skipped": 0}
        if not self.ctx.config.get("auto_clean_local", True):
            return stats
        self._last_pruned = 0
        for item in self.candidates():
            if not item["due"] or not item["cloud_verified"]:
                continue
            ok, _ = self.clean(item["location_id"])
            if ok:
                stats["files"] += 1
                stats["dirs"] += getattr(self, "_last_pruned", 0)
            else:
                stats["skipped"] += 1
        if stats["files"]:
            audit(
                self.ctx.db, "cleanup", "auto",
                f"自动清理本地副本 {stats['files']} 个，删除空文件夹 {stats['dirs']} 个（云端已校验）",
            )
        return stats

    def clean_expired(self) -> int:
        return self.auto_clean()["files"]
