"""导入中心：手动导入、批量导入、文件夹递归、监控目录。

监控规则：
    文件大小稳定 N 秒后才处理；
    同一文件（路径+大小+修改时间）只导入一次；
    正在被占用的文件跳过；
    失败文件保留，不移动。
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

from ..constants import ARCHIVE_EXTS, IGNORED_DIR_NAMES, IGNORED_FILE_NAMES, NOVEL_EXTS, TaskType
from ..core.logs import audit
from ..core.safety import Safety
from .archive import is_archive_file


class ImportCenter:
    def __init__(self, config, db, task_center, safety: Safety):
        self.config = config
        self.db = db
        self.tasks = task_center
        self.safety = safety
        self._fingerprints_path = config.dir("database") / "imported.json"
        self._fingerprints: dict[str, dict] = {}
        self._candidates: dict[str, tuple[int, float]] = {}
        self.last_skipped: list[dict] = []       # 上一次扫描跳过了什么、为什么
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._task_ids_cache: set[str] = set()
        self._task_ids_at = 0.0
        self._load()

    # ---------- 指纹 ----------
    def _load(self) -> None:
        if self._fingerprints_path.exists():
            try:
                self._fingerprints = json.loads(self._fingerprints_path.read_text(encoding="utf-8"))
            except Exception:
                self._fingerprints = {}

    def _save(self) -> None:
        self._fingerprints_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._fingerprints_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._fingerprints, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._fingerprints_path)

    @staticmethod
    def _key(path: Path, size: int, mtime: float) -> str:
        return f"{path.resolve()}|{size}|{int(mtime)}"

    def is_imported(self, path: Path) -> bool:
        """这个文件还该不该再导一次。

        指纹在「入队」时就写下了（为了防重复双击），所以任务被取消/在任务中心被
        「清理已结束」删掉以后，光看指纹会让文件永久躺在监控目录里再也进不来。
        这里补一条：指纹指向的任务已经不存在、也没有成功标记 → 指纹作废，允许重导。
        """
        try:
            stat = path.stat()
        except OSError:
            return True
        key = self._key(path, stat.st_size, stat.st_mtime)
        record = self._fingerprints.get(key)
        if record is None:
            return False
        if record.get("done"):
            return True
        task_id = str(record.get("task_id") or "")
        if task_id and task_id in self._known_task_ids():
            return True
        self._fingerprints.pop(key, None)
        self._save()
        audit(self.db, "import", "fingerprint_stale",
              f"清理失效指纹（任务记录已不存在）：{path.name}", level="WARNING")
        return False

    def _known_task_ids(self) -> set[str]:
        """当前任务表里还存在的任务 id（缓存 15 秒，扫描时不用每本书查一次库）。"""
        now = time.time()
        if now - self._task_ids_at < 15:
            return self._task_ids_cache
        try:
            from ..db.models import TaskRecord

            with self.db.session() as s:
                self._task_ids_cache = {row[0] for row in s.query(TaskRecord.task_id).all()}
        except Exception:  # noqa: BLE001
            self._task_ids_cache = set()
        self._task_ids_at = now
        return self._task_ids_cache

    def _active_sources(self) -> set[str]:
        """还在排队/运行/等密码/等确认的导入任务，各自的源文件路径。

        用于兜底：万一指纹丢了，同一份文件也不能再开第二个任务（否则等密码的包会越试越多）。
        """
        try:
            from ..db.models import TaskRecord

            statuses = ("pending", "running", "waiting_password", "waiting_confirm")
            sources: set[str] = set()
            with self.db.session() as s:
                rows = s.query(TaskRecord.payload).filter(TaskRecord.status.in_(statuses)).all()
            for row in rows:
                try:
                    data = json.loads(row[0] or "{}")
                except Exception:  # noqa: BLE001
                    continue
                src = data.get("source") or ""
                if src:
                    try:
                        sources.add(str(Path(src).resolve()))
                    except OSError:
                        sources.add(str(src))
            return sources
        except Exception:  # noqa: BLE001
            return set()

    def mark_done(self, task_id: str) -> None:
        """导入任务跑完了：给它的指纹打上 done，这样以后任务记录被清掉也不会误判成「没导过」。"""
        if not task_id:
            return
        changed = False
        for record in self._fingerprints.values():
            if str(record.get("task_id") or "") == task_id and not record.get("done"):
                record["done"] = True
                changed = True
        if changed:
            self._save()

    def mark_imported(self, path: Path, task_id: str = "") -> None:
        try:
            stat = path.stat()
        except OSError:
            return
        key = self._key(path, stat.st_size, stat.st_mtime)
        self._fingerprints[key] = {"path": str(path), "size": stat.st_size,
                                   "mtime": int(stat.st_mtime), "task_id": task_id, "ts": int(time.time())}
        self._save()

    # ---------- 支持判断 ----------
    @staticmethod
    def supported(path: Path) -> bool:
        return path.suffix.lower() in (ARCHIVE_EXTS | NOVEL_EXTS) or is_archive_file(path)

    @staticmethod
    def _ignored(path: Path) -> bool:
        if path.name.lower() in IGNORED_FILE_NAMES:
            return True
        return any(part.lower() in IGNORED_DIR_NAMES for part in path.parts)

    # ---------- 提交 ----------
    def enqueue(self, path: Path, source_kind: str = "manual", force: bool = False,
                batch: str = "", name_rule: dict | None = None) -> str | None:
        """batch：同一次「选一批 txt」提交的所有任务共用一个批次号，界面按批弹一次确认窗。

        压缩包例外：一个包（可能解出好几本）自己单独成一个弹窗，不并进批次里。
        name_rule：只对这次导入（这个包）生效文件名正则；clean=先清洗再识别，
        capture=用 (?P<title>...)/(?P<author>...) 直接取字段。不会写进全局规则库。
        """
        path = Path(path)
        if not path.is_file():
            self.last_skipped.append({"name": path.name, "path": str(path), "kind": "missing",
                                      "reason": "文件不存在（可能已经导过、被移进「已处理」了）"})
            return None
        if not self.supported(path):
            self.last_skipped.append({"name": path.name, "path": str(path), "kind": "unsupported",
                                      "reason": "不支持的文件类型"})
            audit(self.db, "import", "skip", f"不支持的文件类型：{path.name}", level="WARNING")
            return None
        if not force and self.is_imported(path):
            self.last_skipped.append({"name": path.name, "path": str(path), "kind": "already",
                                      "reason": "已导入过（同一路径 + 大小 + 修改时间命中历史记录）"})
            audit(self.db, "import", "skip", f"已导入过：{path.name}")
            return None
        if not self._is_readable(path):
            self.last_skipped.append({"name": path.name, "path": str(path), "kind": "busy",
                                      "reason": "文件被占用或无法读取"})
            audit(self.db, "import", "skip", f"文件被占用或无法读取：{path.name}", level="WARNING")
            return None
        normalized_rule: dict = {}
        if name_rule:
            from .identify import normalize_name_rule, validate_name_rule

            ok, message = validate_name_rule(name_rule)
            if not ok:
                self.last_skipped.append({"name": path.name, "path": str(path), "kind": "rule",
                                          "reason": f"本包正则无效：{message}"})
                audit(self.db, "import", "skip", f"本包正则无效：{path.name}：{message}", level="WARNING")
                return None
            normalized_rule = normalize_name_rule(name_rule)
        payload = {"source": str(path), "source_kind": source_kind,
                   "original_name": path.name, "phase": "extract"}
        if normalized_rule:
            payload["name_rule"] = normalized_rule
        if batch and path.suffix.lower() not in ARCHIVE_EXTS:
            payload["batch"] = batch
        task_id = self.tasks.submit(TaskType.IMPORT, payload, priority=100)
        self.mark_imported(path, task_id)
        audit(self.db, "import", "enqueue", f"{path.name} → 任务 {task_id}", task_id=task_id)
        return task_id

    def enqueue_many(self, paths: list[Path | str], source_kind: str = "manual",
                     force: bool = False) -> list[str]:
        self.last_skipped = []
        batch = f"b{uuid.uuid4().hex[:10]}"
        ids = []
        for path in paths:
            task_id = self.enqueue(Path(path), source_kind, force=force, batch=batch)
            if task_id:
                ids.append(task_id)
        return ids

    def enqueue_folder(self, folder: Path | str, recursive: bool = True,
                       source_kind: str = "folder", force: bool = False) -> list[str]:
        folder = Path(folder)
        if not folder.is_dir():
            return []
        pattern = folder.rglob("*") if recursive else folder.glob("*")
        files = [p for p in pattern if p.is_file() and not self._ignored(p)]
        return self.enqueue_many(sorted(files), source_kind=source_kind, force=force)

    @staticmethod
    def _is_readable(path: Path) -> bool:
        try:
            with open(path, "rb") as fh:
                fh.read(1)
            return True
        except OSError:
            return False

    # ---------- 监控 ----------
    @property
    def watch_dirs(self) -> list[Path]:
        return [Path(p) for p in (self.config.get("watch_dirs") or []) if Path(p).is_dir()]

    def scan_once(self, force: bool = False, ignore_history: bool = False) -> list[str]:
        """扫描监控目录，返回本次入队的任务 id。

        force=True          「现在就扫」：不等大小稳定（仍尊重“处理过就不再重复”）
        ignore_history=True 「连处理过的也再走一遍」（配合界面的强制重新导入）
        跳过原因记到 self.last_skipped，方便界面直接告诉用户卡在哪一步。
        """
        if not self.config.get("watch_enabled", True) and not force:
            return []
        stable_seconds = float(self.config.get("size_stable_seconds", 30))
        now = time.time()
        created = []
        self.last_skipped = []
        batch = f"b{uuid.uuid4().hex[:10]}"     # 一次扫描到的 txt 算同一批；压缩包各自成组
        active_sources = self._active_sources()
        for watch in self.watch_dirs:
            for path in watch.rglob("*"):
                if not path.is_file() or self._ignored(path) or not self.supported(path):
                    continue
                try:
                    size = path.stat().st_size
                except OSError:
                    continue
                key = str(path.resolve())
                previous = self._candidates.get(key)
                if not force:
                    if previous is None or previous[0] != size:
                        self._candidates[key] = (size, now)
                        self.last_skipped.append({
                            "name": path.name, "path": str(path), "kind": "stabilizing",
                            "reason": f"刚有变化，等大小稳定 {stable_seconds:.0f} 秒后再导",
                        })
                        continue
                    if now - previous[1] < stable_seconds:
                        self.last_skipped.append({
                            "name": path.name, "path": str(path), "kind": "stabilizing",
                            "reason": f"大小还没稳定满 {stable_seconds:.0f} 秒",
                        })
                        continue
                self._candidates.pop(key, None)
                if not ignore_history and self.is_imported(path):
                    self.last_skipped.append({
                        "name": path.name, "path": str(path), "kind": "already",
                        "reason": "已导入过（同一路径 + 大小 + 修改时间命中历史记录）",
                    })
                    continue
                if not ignore_history and key in active_sources:
                    self.last_skipped.append({
                        "name": path.name, "path": str(path), "kind": "active",
                        "reason": "已经在任务列表里（排队 / 等密码 / 等确认），不会再开一个重复任务",
                    })
                    continue
                if not self._is_readable(path):
                    self.last_skipped.append({
                        "name": path.name, "path": str(path), "kind": "busy",
                        "reason": "文件被占用或无法读取",
                    })
                    continue
                task_id = self.enqueue(path, source_kind="watch", force=ignore_history, batch=batch)
                if task_id:
                    created.append(task_id)
        return created

    def start_watching(self, interval: float = 15.0) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()

        def loop() -> None:
            while not self._stop.is_set():
                try:
                    self.scan_once()
                except Exception:  # noqa: BLE001
                    audit(self.db, "import", "scan_error", "监控扫描异常", level="ERROR")
                self._stop.wait(interval)

        self._thread = threading.Thread(target=loop, name="import-watcher", daemon=True)
        self._thread.start()

    def stop_watching(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None
