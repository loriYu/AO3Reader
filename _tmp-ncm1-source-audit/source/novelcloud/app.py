"""应用上下文：把配置、数据库、安全层、任务中心、各业务模块装配在一起。"""
from __future__ import annotations

import threading
import time

from sqlalchemy import text as sa_text

from .config import Config
from .core.crypto import Vault
from .core.logs import audit, get_logger, prune_old_logs, setup_file_logging
from .core.safety import Safety
from .core.tasks import TaskCenter
from .modules import sysbackup
from .constants import TaskStatus, TaskType
from .db import Database
from .modules.accounts import AccountService
from .modules.archiver import ArchiveService
from .modules.baidu_auth import BaiduAuthService
from .modules.body_clean import BodyCleanService
from .modules.baidu_share import BaiduSharePipeline
from .modules.backup_mirror import BackupMirrorService
from .modules.devicesync import DeviceSyncPipeline, DeviceSyncService
from .modules.importer import ImportCenter
from .modules.intro_clean import IntroCleaner
from .modules.library import LibraryService
from .modules.library_index import LibraryIndexService
from .modules.opds import OPDSService
from .modules.publish import PublishService
from .modules.bulk_delivery import BulkDelivery
from .modules.merge import MergePipeline, MergeService
from .modules.mobile_script import MobileScriptService
from .modules.passwords import PasswordManager
from .modules.pipeline import ImportPipeline
from .modules.purge_queue import PurgeQueueService
from .modules.reconcile import ReconcileService
from .modules.rules import RuleStore
from .modules import adlexicon
from .modules.upload import LocalCleanupService, UploadPipeline, UploadService
from .modules.version_update import VersionUpdatePipeline, VersionUpdateService


class AppContext:
    def __init__(self, config: Config | None = None):
        self.config = config or Config.load()
        self.config.ensure_dirs()
        self.logger = setup_file_logging(self.config.dir("database") / "logs")
        self.db = Database(self.config.db_path)
        self.db.create_all()

        self.vault = Vault(self.db)
        self.safety = Safety(self.config, self.db)
        self.rules = RuleStore(self.config.dir("database") / "rules.json")
        self.library = LibraryService(self.db, self.rules)
        self._sync_ad_lexicon()
        self.library_root = self.config.dir("library")
        self.library.library_root = self.library_root
        self.passwords = PasswordManager(self.db, self.vault)
        self.accounts = AccountService(self.db, self.vault, self.config)
        self.backup_mirror = BackupMirrorService(self)
        self.baidu_auth = BaiduAuthService(self.db, self.vault)
        self.upload = UploadService(self)
        # 书库的「待上传」筛选要复用上传服务的清单，别在两边各写一套口径
        self.library.upload = self.upload
        self.cleanup = LocalCleanupService(self)
        self.merge = MergeService(self)
        self.archive = ArchiveService(self)
        # 删除类操作要顺手把归档索引剔掉，否则「库里没了、索引里还在」
        self.library.archive = self.archive
        self.reconcile = ReconcileService(self)
        self.library.cloud_restore = self.reconcile.restore_cloud_trashed
        self.device_sync = DeviceSyncService(self)
        self.mobile_script = MobileScriptService(self)
        self.library_index = LibraryIndexService(self)
        self.opds = OPDSService(self)
        self.publish = PublishService(self)
        self.version_update = VersionUpdateService(self)
        self.bulk_delivery = BulkDelivery(self)
        self.body_clean = BodyCleanService(self)
        self.intro_clean = IntroCleaner(self)
        self.purge_queue = PurgeQueueService(self)

        self.pipeline = ImportPipeline(self)
        self.upload_pipeline = UploadPipeline(self)
        self.version_update_pipeline = VersionUpdatePipeline(self)
        self.merge_pipeline = MergePipeline(self)
        self.device_sync_pipeline = DeviceSyncPipeline(self)
        self.baidu_share_pipeline = BaiduSharePipeline(self)
        self.task_center = TaskCenter(
            self.db,
            self.config,
            {
                TaskType.IMPORT: self.pipeline,
                TaskType.UPLOAD: self.upload_pipeline,
                TaskType.VERSION_UPDATE: self.version_update_pipeline,
                TaskType.MERGE: self.merge_pipeline,
                TaskType.DEVICE_SYNC: self.device_sync_pipeline,
                TaskType.BAIDU_SHARE: self.baidu_share_pipeline,
            },
        )
        # 规则一改：界面在跑就让界面弹窗问用户要不要同步手机脚本；
        # 没有界面（脚本/测试）才退回原来的静默生成，保证不丢本地副本。
        self.rules.on_changed = self._rules_changed
        self.importer = ImportCenter(self.config, self.db, self.task_center, self.safety)
        self._running = False

    def _sync_ad_lexicon(self) -> None:
        """把词表里的手工关键词 + 广告正则同步到清洗模块（头/尾/简介/完结判定共用）。"""
        rules = getattr(self, "rules", None)
        if rules is None:
            return
        adlexicon.set_extra_ad_keywords(rules.ad_keywords)
        patterns = [r.get("pattern", "") for r in rules.enabled_rules("ad")]
        adlexicon.set_extra_ad_patterns(patterns)

    def _rules_changed(self) -> None:
        rules = getattr(self, "rules", None)
        if rules is not None:
            adlexicon.set_extra_ad_keywords(rules.ad_keywords)
            adlexicon.set_extra_ad_patterns(
                [r.get("pattern", "") for r in rules.enabled_rules("ad")])
        hook = getattr(self, "rules_ui_notifier", None)
        if hook is not None:
            try:
                hook()
                return
            except Exception:  # noqa: BLE001
                get_logger().warning("规则变更通知界面失败", exc_info=True)
        try:
            self.mobile_script.export_async()
        except Exception:  # noqa: BLE001
            get_logger().warning("规则变更后导出手机脚本失败", exc_info=True)

    # ---------- 生命周期 ----------
    def start_services(self) -> None:
        if self._running:
            return
        self.task_center.recover_interrupted()
        self._release_legacy_import_confirms()
        self._skip_resolved_import_prompts()
        marked = self.task_center.mark_legacy_import_prompts()
        if marked:
            get_logger().info("历史导入结果已跳过补弹，标记 %s 个", marked)
        self.task_center.start()
        if self.config.get("watch_enabled", True):
            self.importer.start_watching()
        self._running = True
        self.prune_logs_if_due()
        self.backup_if_due()
        get_logger().info("服务已启动")

    def prune_logs_if_due(self) -> None:
        """按 log_retain_days 清理过期审计日志；每天最多一次，后台线程不阻塞启动。"""
        retain = int(self.config.get("log_retain_days", 90) or 0)
        if retain <= 0:
            return
        import time as _time
        today = _time.strftime("%Y-%m-%d", _time.gmtime())
        if self.config.get("last_log_prune_date") == today:
            return

        def work() -> None:
            try:
                n = prune_old_logs(self.db, retain)
                self.config.set("last_log_prune_date", today)
                self.config.save()
                if n:
                    audit(self.db, "logs", "prune", f"清理过期审计日志 {n} 条（保留 {retain} 天）")
            except Exception:  # noqa: BLE001
                get_logger().warning("日志过期清理失败", exc_info=True)

        threading.Thread(target=work, name="log-prune", daemon=True).start()

    def backup_if_due(self) -> None:
        """按 backup_schedule 定时备份软件数据（DB+规则+配置，不含正文）；manual 不自动跑。"""
        schedule = str(self.config.get("backup_schedule", "manual") or "manual")
        interval_days = {"daily": 1, "weekly": 7, "monthly": 30}.get(schedule)
        if not interval_days:
            return
        last = self.config.get("last_backup_at")
        now = time.time()
        if last and now - float(last) < interval_days * 86400:
            return

        def work() -> None:
            try:
                ok, _message = sysbackup.backup_software_data(self)
                if ok:
                    self.config.set("last_backup_at", now)
                    self.config.save()
            except Exception:  # noqa: BLE001
                get_logger().warning("定时软件数据备份失败", exc_info=True)

        threading.Thread(target=work, name="auto-backup", daemon=True).start()

    def _release_legacy_import_confirms(self) -> None:
        """0.4.72 起导入任务解析完直接收尾，不再卡在 waiting_confirm。
        旧版本留下的这类任务要放回队列跑完，核对话才能正常弹出来。"""
        released = 0
        for task in self.task_center.list_tasks([TaskStatus.WAITING_CONFIRM], limit=500, types=[TaskType.IMPORT]):
            payload = task.get("payload") or {}
            if not payload.get("confirm_book_ids"):
                continue
            if self.task_center.resume(task["task_id"]):
                released += 1
        if released:
            get_logger().info("放行旧版导入确认任务 %s 个", released)

    def _skip_resolved_import_prompts(self) -> None:
        """旧版导入任务可能在用户已经手动处理完待确认后才跑完；这种迟到的核对窗不再弹。"""
        pending = self.library.pending_book_ids()
        skipped = 0
        for task in self.task_center.list_tasks([TaskStatus.SUCCESS], limit=500, types=[TaskType.IMPORT]):
            payload = task.get("payload") or {}
            ids = set(payload.get("confirm_book_ids") or [])
            if not ids or (ids & pending):
                continue
            if task.get("confirm_prompted"):
                continue
            self.task_center.mark_prompt(task["task_id"], "confirm")
            skipped += 1
        if skipped:
            get_logger().info("跳过已处理完待确认的旧核对窗 %s 个", skipped)

    def shutdown(self) -> None:
        self.importer.stop_watching()
        self.task_center.stop()
        self.vault.lock()
        self.db.close()
        self._running = False

    # ---------- 待确认 ----------
    def confirm_book(self, book_id: str, title: str, author: str, completion: str) -> list[str]:
        """确认一本书：写入最终字段 → 没有剩余问题时才移进书库并规范命名。

        如果原因里还有版本差异、疑似重复、疑似番外，人工确认书名/作者只是保存了
        「已经核对过的字段」，书必须继续留在待确认，等用户在版本对比里做完选择。
        """
        cleared = self.library.confirm_book(book_id, title, author, completion)
        if not cleared:
            self._resume_confirm_tasks(book_id)
            return []
        changes = self.library.finalize_files(book_id, self.safety, self.config.dir("library"))
        self._resume_confirm_tasks(book_id)
        return changes

    def prune_stale_version_books(self) -> dict:
        """只剩一版的「版本差异」待确认书：原因已失效，清掉后直接进书库。

        这类书没有第二版可比，版本对比表放不进去（要 ≥2 个文件），以前会永远卡在
        待确认里，把「待整理」的总数撑到几百本，看起来像怎么处理都不见少。
        只清版本差异这一类原因，作者缺失/疑似重复等照样留着。
        """
        items = self.library.stale_version_books()
        cleared, kept, problems = 0, 0, []
        for item in items:
            try:
                result = self.library.clear_version_reasons(item["book_id"])
                if result["cleared"]:
                    self.library.finalize_files(item["book_id"], self.safety,
                                                self.config.dir("library"))
                    cleared += 1
                else:
                    kept += 1
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{item['title']}：{exc}")
        if cleared:
            from .core.logs import audit
            audit(self.db, "library", "prune_stale_version",
                  f"清掉失效的版本差异原因：{cleared} 本只剩一版，已放行入库")
        self.library._pending_cache.clear()
        return {"total": len(items), "cleared": cleared, "kept": kept,
                "problems": problems,
                "titles": [i["title"] for i in items[:15]]}

    def _resume_confirm_tasks(self, book_id: str) -> None:        self._resume_confirm_tasks_bulk([book_id])

    def _resume_confirm_tasks_bulk(self, book_ids) -> None:
        """确认/移走若干本后一次性看哪些任务能放行 —— 别每本都重新查一遍等待确认的任务。"""
        ids = set(book_ids)
        if not ids:
            return
        still_pending = self.library.pending_book_ids()
        for task in self.task_center.list_tasks([TaskStatus.WAITING_CONFIRM], limit=200):
            payload_ids = set((task.get("payload") or {}).get("confirm_book_ids") or [])
            if not (payload_ids & ids):
                continue
            if not (payload_ids & still_pending):
                self.task_center.resume(task["task_id"])

    # ---------- 统计 ----------
    _STATS_SQL = """
        SELECT
          (SELECT COUNT(*) FROM books WHERE deleted_at IS NULL),
          (SELECT COUNT(*) FROM books WHERE deleted_at IS NOT NULL),
          (SELECT COUNT(*) FROM books WHERE needs_confirm = 1 AND deleted_at IS NULL),
          (SELECT COUNT(*) FROM tasks
            WHERE status IN ('pending','running','waiting_password','waiting_confirm')),
          (SELECT COUNT(*) FROM file_locations l
             JOIN book_files f ON f.file_id = l.file_id
            WHERE l.kind = 'local' AND l.state IN ('ready','verified') AND f.is_current = 1),
          (SELECT COUNT(*) FROM file_locations l
             JOIN book_files f ON f.file_id = l.file_id
            WHERE l.kind = 'local' AND l.state IN ('pending','cloud_pending') AND f.is_current = 1
              AND NOT EXISTS (SELECT 1 FROM file_locations cl
                               WHERE cl.file_id = f.file_id
                                 AND cl.kind = 'cloud' AND cl.state = 'verified'))
    """

    def stats(self) -> dict:
        """底部统计。

        原来是五条 ORM count，各扫一遍三万多本，合计 0.5–0.6 秒；状态栏每 5 秒就重算一次。
        改成一条 SQL 一次取完，再按数据库指纹缓存：没有写入时直接返回上次结果。
        """
        try:
            stamp = self.library._db_stamp()
        except Exception:  # noqa: BLE001
            stamp = None
        cache_key = ("stats", stamp)
        if stamp is not None and getattr(self, "_stats_cache_key", None) == cache_key:
            return dict(self._stats_cache)
        with self.db.session() as s:
            row = s.execute(sa_text(self._STATS_SQL)).one()
        data = {
            "books": row[0],
            "trashed": row[1],
            "pending_confirm": row[2],
            "tasks_open": row[3],
            "local_files": row[4],
            "local_pending": row[5],
            "created_at": None,
        }
        if stamp is not None:
            self._stats_cache_key = cache_key
            self._stats_cache = data
        return dict(data)
