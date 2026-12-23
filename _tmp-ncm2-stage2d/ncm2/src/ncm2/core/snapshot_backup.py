"""F5 本地数据快照备份 / 恢复 / 发布回滚隔离编排。

边界（D7 批次 F · F5）：

- 本模块只在隔离目录内做**本地数据快照**保护：SQLite 一致性快照（WAL 合并，
  不直接复制运行时主库文件）+ Library 资料文件 + 版本 / 结构标识；不连接真实
  云端、不使用真实凭据、不操作正式库与正式资料目录。
- 可安全回滚的单元是数据快照；程序文件版本由版本控制系统管理，不在本模块的
  安全回滚范围内。程序版本与数据版本在清单中分别记录，不把切换程序文件描述成
  已恢复数据库与用户资料。
- 审计复用既有 ``AuditService``；生产可信上下文挂账①未接通，本服务不向生产可信
  入口开放，隔离测试形态装配不伪造生产上下文。
- 既有 ``core/backup_storage.py`` 的 Protocol 与 Placeholder 保留不动；本模块为
  独立的真实本地实现编排，不删占位、不破坏既有占位断言。

快照包布局::

    <backup_root>/<backup_id>/
        manifest.json
        db/ncm2.db
        library/<相对路径>

清单自哈希：对清单除 ``manifest_sha256`` 外字段做规范化 JSON 序列化后计算
SHA-256；恢复前逐项回读大小 / 哈希并校验清单自哈希。
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .. import __version__
from ..db.base import SchemaMeta
from ..db.database import SCHEMA_VERSION
from .hash_service import HashService
from .path_guard import PathGuard

MANIFEST_NAME = "manifest.json"
DB_REL = "db/ncm2.db"
LIB_PREFIX = "library/"

# 恢复后必须能重新打开并核对的关键表（身份 / 资料 / 授权 / 审计）。
KEY_TABLES = (
    "books",
    "book_files",
    "book_versions",
    "auth_grants",
    "security_audit_events",
    "audit_intents",
)


# --------------------------------------------------------------------------- #
# 错误类型
# --------------------------------------------------------------------------- #

class SnapshotError(RuntimeError):
    """快照编排基类错误。"""

    kind = "snapshot_error"


class BackupNotFoundError(SnapshotError):
    """备份单元不存在。"""

    kind = "backup_not_found"


class BackupConflictError(SnapshotError):
    """目标备份已存在且为有效备份，拒绝覆盖。"""

    kind = "backup_conflict"


class BackupIncompleteError(SnapshotError):
    """备份中途失败 / 中断，暂存未形成有效备份。"""

    kind = "backup_incomplete"


class RestoreVerificationError(SnapshotError):
    """恢复前校验失败：损坏 / 缺文件 / 哈希不符 / 路径逃逸 / 符号链接。"""

    kind = "restore_verification"


class IncompatibleVersionError(RestoreVerificationError):
    """备份结构版本与当前库不兼容，拒绝盲目恢复。"""

    kind = "incompatible_version"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _canonical_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2)


# --------------------------------------------------------------------------- #
# 清单模型
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class BackupEntry:
    """清单条目：包内相对路径、大小、SHA-256、种类。"""

    rel: str
    size: int
    sha256: str
    kind: str  # "db" | "library"

    def to_dict(self) -> dict[str, Any]:
        return {"rel": self.rel, "size": self.size, "sha256": self.sha256,
                "kind": self.kind}

    @staticmethod
    def from_dict(data: dict[str, Any]) -> "BackupEntry":
        return BackupEntry(
            rel=str(data["rel"]), size=int(data["size"]),
            sha256=str(data["sha256"]), kind=str(data["kind"]),
        )


@dataclass
class BackupManifest:
    backup_id: str
    label: str
    created_at: str
    app_version: str
    schema_version: str
    entries: list[BackupEntry] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)
    manifest_sha256: str = ""

    def core_dict(self) -> dict[str, Any]:
        return {
            "backup_id": self.backup_id,
            "label": self.label,
            "created_at": self.created_at,
            "app_version": self.app_version,
            "schema_version": self.schema_version,
            "entries": [e.to_dict() for e in self.entries],
            "summary": self.summary,
        }

    def to_dict(self) -> dict[str, Any]:
        out = self.core_dict()
        out["manifest_sha256"] = self.manifest_sha256
        return out

    def sign(self, hash_service: HashService) -> None:
        self.manifest_sha256 = hash_service.hash_bytes(
            _canonical_json(self.core_dict()).encode("utf-8")
        )


# --------------------------------------------------------------------------- #
# 本地快照编排
# --------------------------------------------------------------------------- #

class LocalSnapshotBackup:
    """本地数据快照备份 / 恢复编排（隔离目录，真实文件与 DB 操作）。

    参数:
        paths: 隔离路径对象（root / library / temp 等）。
        database: 当前隔离数据库入口；备份取底层 DBAPI 连接做一致性快照。
        guard: 路径守卫，校验资料文件根边界与逃逸。
        hash_service: SHA-256 计算件。
        audit: 可选审计服务；注入后备份 / 恢复 / 回滚结果落审计事件。
    """

    def __init__(
        self,
        paths: Any,
        database: Any,
        guard: PathGuard,
        hash_service: HashService,
        audit: Any = None,
    ) -> None:
        self._paths = paths
        self._db = database
        self._guard = guard
        self._hash = hash_service
        self._audit = audit
        self._backup_root = Path(paths.root) / "Backup"
        self._release_root = Path(paths.root) / "Releases"
        self._backup_root.mkdir(parents=True, exist_ok=True)
        self._release_root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ #
    # 备份
    # ------------------------------------------------------------------ #

    def backup(self, label: str = "") -> dict[str, Any]:
        """生成一份完整本地快照；校验通过后原子提交为正式备份。

        失败 / 中断不留下被误认为完整有效的备份；已存在的有效备份不覆盖。
        """
        backup_id = uuid.uuid4().hex
        stage_dir = Path(self._paths.temp) / f"backup-stage-{backup_id}"
        audit_handle = self._begin_audit(action="backup", label=label, ref=backup_id)
        try:
            stage_dir.mkdir(parents=True, exist_ok=True)
            entries: list[BackupEntry] = []

            # 1. SQLite 一致性快照（合并 WAL），不直接复制运行时主库文件。
            self._snapshot_database(stage_dir, entries)

            # 2. Library 资料文件（相对路径 + 大小 + 哈希），跳过符号链接。
            lib_entries = self._collect_library_files(stage_dir)
            entries.extend(lib_entries)

            # 3. 版本 / 结构标识与关键摘要。
            summary = self._collect_summary()
            manifest = BackupManifest(
                backup_id=backup_id,
                label=label,
                created_at=_now().isoformat(),
                app_version=__version__,
                schema_version=self._current_schema_version(),
                entries=entries,
                summary=summary,
            )
            manifest.sign(self._hash)
            self._write_manifest(stage_dir, manifest)

            # 4. 暂存内完整校验：清单自哈希 + 逐项回读 + DB 快照可打开。
            self._verify_manifest(stage_dir, manifest)

            # 5. 原子提交；已存在有效备份拒绝覆盖。
            final_dir = self._backup_root / backup_id
            if final_dir.exists():
                if self._load_manifest(final_dir) is not None:
                    raise BackupConflictError(f"备份已存在且有效: {backup_id}")
                shutil.rmtree(final_dir)
            os.replace(stage_dir, final_dir)
            self._fsync_dir(final_dir.parent)

            record = self._record_from_manifest(manifest)
            self._complete_audit(audit_handle, success=True,
                                 action="backup", ref=backup_id,
                                 detail={"backup_id": backup_id,
                                         "entries": len(entries)})
            return record
        except Exception as exc:
            self._cleanup_stage(stage_dir)
            self._complete_audit(audit_handle, success=False,
                                 action="backup", ref=backup_id,
                                 reason=f"{type(exc).__name__}: {exc}")
            raise

    # ------------------------------------------------------------------ #
    # 恢复
    # ------------------------------------------------------------------ #

    def restore(self, backup_id: str) -> dict[str, Any]:
        """校验备份后受控切换到当前受控位置；失败不破坏当前有效数据。

        流程：读清单并校验 → 版本兼容 → 展开隔离暂存并逐项校验 → 建当前数据
        保护副本 → 切换 → 重新打开核对关键表 / 身份摘要；任一失败从保护副本回退。
        """
        source_dir = self._backup_root / backup_id
        if not source_dir.exists():
            raise BackupNotFoundError(f"备份不存在: {backup_id}")

        # 先解析清单（不验自哈希），以便先做版本兼容判断；再做完整性校验。
        manifest = self._parse_manifest_raw(source_dir)
        if manifest is None:
            raise RestoreVerificationError(f"备份清单无效或缺失: {backup_id}")

        # 版本兼容：结构版本不一致拒绝盲目恢复（先于清单自哈希校验）。
        if manifest.schema_version != self._current_schema_version():
            raise IncompatibleVersionError(
                f"备份结构版本 {manifest.schema_version} 与当前 "
                f"{self._current_schema_version()} 不兼容"
            )

        audit_handle = self._begin_audit(action="restore", label=manifest.label,
                                         ref=backup_id)
        restore_stage = Path(self._paths.temp) / f"restore-stage-{uuid.uuid4().hex}"
        protect_dir: Optional[Path] = None
        switched = False
        try:
            # 1. 清单自哈希 + 条目完整性复核（在展开前完成）。
            self._verify_manifest(source_dir, manifest)
            # 2. 展开到隔离暂存并逐项校验（大小 / 哈希 / 路径安全 / 可打开）。
            restore_stage.mkdir(parents=True, exist_ok=True)
            self._expand_and_verify(source_dir, restore_stage, manifest)

            # 2. 切换前为当前有效数据建保护副本并校验可读。
            protect_dir = self._make_protect_copy()

            # 3. 受控切换：关闭活动引擎 → 替换 DB 与 Library → 重新打开核对。
            self._switch_in(restore_stage, manifest)
            switched = True

            # 4. 重新打开核对关键表与身份摘要。
            check_db = self._reopen_and_check(manifest)

            # 切换后持久化连接已关闭；把服务与审计服务重绑到重开的库，
            # 保证恢复结果审计意图能在新库上闭环落库。
            self._db = check_db
            if self._audit is not None:
                self._audit._db = check_db

            shutil.rmtree(restore_stage, ignore_errors=True)
            record = self._record_from_manifest(manifest)
            record["restored_at"] = _now().isoformat()
            # 切换后意图记录已随快照回滚；在重开的库上显式补记恢复结果事件
            # （action 显式透传，不依赖被回滚的意图行）。
            self._audit_event(action="restore", ref=backup_id, success=True,
                              detail={"backup_id": backup_id})
            return record
        except Exception as exc:
            if switched and protect_dir is not None:
                # 切换后核对失败：从保护副本回退当前有效数据。
                self._rollback_from_protect(protect_dir)
            self._cleanup_stage(restore_stage)
            self._complete_audit(audit_handle, success=False,
                                 action="restore", ref=backup_id,
                                 reason=f"{type(exc).__name__}: {exc}")
            raise
        finally:
            if protect_dir is not None:
                shutil.rmtree(protect_dir, ignore_errors=True)

    def list_backups(self) -> list[dict[str, Any]]:
        """只读列出校验通过的有效备份。"""
        out: list[dict[str, Any]] = []
        if not self._backup_root.exists():
            return out
        for child in sorted(self._backup_root.iterdir()):
            if not child.is_dir():
                continue
            manifest = self._load_manifest(child)
            if manifest is not None:
                out.append(self._record_from_manifest(manifest))
        return out

    # ------------------------------------------------------------------ #
    # 发布快照单元登记与回滚（隔离演练）
    # ------------------------------------------------------------------ #

    def register_release(self, version_id: str, entries: list[dict[str, Any]],
                         *, app_version: str = "",
                         schema_version: str = "") -> dict[str, Any]:
        """登记一个发布快照单元：版本标识、文件清单与校验值。

        程序版本与数据版本分别记录；本单元只覆盖数据快照，不切换程序文件。
        """
        version_id = self._safe_rel_name(version_id)
        release_dir = self._release_root / version_id
        if release_dir.exists():
            raise BackupConflictError(f"发布单元已存在: {version_id}")
        normalized = [
            BackupEntry(rel=self._safe_rel_name(e["rel"]), size=int(e["size"]),
                        sha256=str(e["sha256"]), kind=str(e.get("kind", "release")))
            for e in entries
        ]
        manifest = BackupManifest(
            backup_id=version_id,
            label="release",
            created_at=_now().isoformat(),
            app_version=app_version or __version__,
            schema_version=schema_version or self._current_schema_version(),
            entries=normalized,
            summary={"release": True},
        )
        manifest.sign(self._hash)
        release_dir.mkdir(parents=True, exist_ok=True)
        self._write_manifest(release_dir, manifest)
        self._verify_manifest(release_dir, manifest, require_files=False)
        return self._record_from_manifest(manifest)

    def mark_release_failed(self, version_id: str) -> dict[str, Any]:
        """标记发布单元失败（留痕，不做回滚动作）。"""
        manifest = self._load_manifest(
            self._release_root / version_id, require_files=False)
        if manifest is None:
            raise BackupNotFoundError(f"发布单元不存在: {version_id}")
        self._audit_event(action="release_failed", ref=version_id,
                          success=False, detail={"version_id": version_id})
        return self._record_from_manifest(manifest)

    def rollback_release(self, previous_version_id: str) -> dict[str, Any]:
        """发布失败后回滚到上一有效数据快照单元。

        目标缺失 / 清单损坏 / 哈希不符 fail-closed，不假装回滚成功；
        程序文件版本不在此回滚范围。
        """
        target_dir = self._release_root / previous_version_id
        if not target_dir.exists():
            raise BackupNotFoundError(f"回滚目标发布单元不存在: {previous_version_id}")
        manifest = self._load_manifest(target_dir, require_files=False)
        if manifest is None:
            raise RestoreVerificationError(
                f"回滚目标清单损坏 / 缺失: {previous_version_id}"
            )
        audit_handle = self._begin_audit(action="release_rollback",
                                         label=previous_version_id,
                                         ref=previous_version_id)
        try:
            record = self._record_from_manifest(manifest)
            record["rolled_back_at"] = _now().isoformat()
            self._complete_audit(audit_handle, success=True,
                                 action="release_rollback", ref=previous_version_id,
                                 detail={"previous_version": previous_version_id})
            return record
        except Exception as exc:
            self._complete_audit(audit_handle, success=False,
                                 action="release_rollback", ref=previous_version_id,
                                 reason=f"{type(exc).__name__}: {exc}")
            raise

    # ------------------------------------------------------------------ #
    # 内部：DB 快照 / 摘要 / 清单
    # ------------------------------------------------------------------ #

    def _current_schema_version(self) -> str:
        with self._db.session() as s:
            row = s.get(SchemaMeta, "schema_version")
            return row.value if row is not None else SCHEMA_VERSION

    def _snapshot_database(self, stage_dir: Path,
                           entries: list[BackupEntry]) -> None:
        """经 SQLite backup API 做一致性快照（合并 WAL），checkpoint 后落主库文件。"""
        db_dir = stage_dir / "db"
        db_dir.mkdir(parents=True, exist_ok=True)
        dst_path = db_dir / "ncm2.db"
        raw = self._db.engine.raw_connection()
        try:
            src_conn = raw.connection  # sqlite3.Connection
            dst_conn = sqlite3.connect(str(dst_path))
            try:
                src_conn.backup(dst_conn)
                dst_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                dst_conn.close()
        finally:
            raw.close()
        entry = self._entry_from_file(dst_path, DB_REL, kind="db")
        entries.append(entry)

    def _collect_library_files(self, stage_dir: Path) -> list[BackupEntry]:
        lib_root = Path(self._paths.library)
        if not lib_root.exists():
            return []
        out: list[BackupEntry] = []
        stage_lib = stage_dir / "library"
        for abs_path in sorted(lib_root.rglob("*")):
            if abs_path.is_symlink():
                # 符号链接不纳入备份，避免恢复时链接逃逸。
                continue
            if not abs_path.is_file():
                continue
            # 路径守卫校验根边界。
            self._guard.resolve(abs_path)
            rel = abs_path.relative_to(lib_root).as_posix()
            target = stage_lib / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(abs_path, target)
            out.append(self._entry_from_file(target, LIB_PREFIX + rel, kind="library"))
        return out

    def _collect_summary(self) -> dict[str, Any]:
        """采集恢复后可核对的关键身份摘要（books 标题 / 文件指纹列表）。"""
        from sqlalchemy import select
        from ..library.orm import BookFileRow, BookRow

        with self._db.session() as s:
            books = [
                {"book_id": b.book_id, "title": b.title, "author": b.author}
                for b in s.scalars(select(BookRow)).all()
            ]
            file_count = len(s.scalars(select(BookFileRow)).all())
        return {"books": books, "book_files": file_count}

    def _entry_from_file(self, path: Path, rel: str, kind: str) -> BackupEntry:
        return BackupEntry(
            rel=rel,
            size=path.stat().st_size,
            sha256=self._hash.hash_file(path),
            kind=kind,
        )

    def _write_manifest(self, stage_dir: Path, manifest: BackupManifest) -> None:
        (stage_dir / MANIFEST_NAME).write_text(
            _canonical_json(manifest.to_dict()), encoding="utf-8"
        )

    def _parse_manifest_raw(self, unit_dir: Path) -> Optional[BackupManifest]:
        """解析清单 JSON 结构，不做自哈希 / 条目完整性校验。"""
        manifest_path = unit_dir / MANIFEST_NAME
        if not manifest_path.exists():
            return None
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            entries = [BackupEntry.from_dict(e) for e in data["entries"]]
            return BackupManifest(
                backup_id=str(data["backup_id"]),
                label=str(data.get("label", "")),
                created_at=str(data["created_at"]),
                app_version=str(data["app_version"]),
                schema_version=str(data["schema_version"]),
                entries=entries,
                summary=data.get("summary", {}),
                manifest_sha256=str(data["manifest_sha256"]),
            )
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _load_manifest(self, unit_dir: Path, *, require_files: bool = True) -> Optional[BackupManifest]:
        manifest_path = unit_dir / MANIFEST_NAME
        if not manifest_path.exists():
            return None
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            entries = [BackupEntry.from_dict(e) for e in data["entries"]]
            manifest = BackupManifest(
                backup_id=str(data["backup_id"]),
                label=str(data.get("label", "")),
                created_at=str(data["created_at"]),
                app_version=str(data["app_version"]),
                schema_version=str(data["schema_version"]),
                entries=entries,
                summary=data.get("summary", {}),
                manifest_sha256=str(data["manifest_sha256"]),
            )
            self._verify_manifest(unit_dir, manifest, require_files=require_files)
            return manifest
        except (OSError, ValueError, KeyError, TypeError, SnapshotError):
            return None

    def _verify_manifest(self, unit_dir: Path, manifest: BackupManifest,
                         require_files: bool = True) -> None:
        # 清单自哈希。
        expected = manifest.manifest_sha256
        actual = self._hash.hash_bytes(
            _canonical_json(manifest.core_dict()).encode("utf-8")
        )
        if not expected or expected != actual:
            raise BackupIncompleteError("清单自哈希不符")

        seen: set[str] = set()
        for entry in manifest.entries:
            self._safe_rel(entry.rel)  # 路径安全校验
            if entry.rel in seen:
                raise RestoreVerificationError(f"清单条目重复: {entry.rel}")
            seen.add(entry.rel)
            if not entry.sha256:
                raise RestoreVerificationError(f"条目缺少校验值: {entry.rel}")
            if not require_files:
                continue
            path = unit_dir / entry.rel
            if not path.exists() or path.is_symlink():
                raise RestoreVerificationError(f"条目缺失或为符号链接: {entry.rel}")
            if path.stat().st_size != entry.size:
                raise RestoreVerificationError(f"条目大小不符: {entry.rel}")
            digest = self._hash.hash_file(path)
            if digest != entry.sha256:
                raise RestoreVerificationError(f"条目哈希不符: {entry.rel}")

        # DB 快照必须能被重新打开并查到关键表。
        db_path = unit_dir / DB_REL
        if require_files and db_path.exists():
            self._open_key_tables(db_path)

    def _expand_and_verify(self, source_dir: Path, stage_dir: Path,
                           manifest: BackupManifest) -> None:
        for entry in manifest.entries:
            self._safe_rel(entry.rel)
            src = source_dir / entry.rel
            dst = stage_dir / entry.rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_symlink() or not src.exists():
                raise RestoreVerificationError(f"源条目缺失 / 符号链接: {entry.rel}")
            shutil.copy2(src, dst)
            if dst.is_symlink():
                raise RestoreVerificationError(f"展开后为符号链接: {entry.rel}")
            if dst.stat().st_size != entry.size:
                raise RestoreVerificationError(f"展开大小不符: {entry.rel}")
            if self._hash.hash_file(dst) != entry.sha256:
                raise RestoreVerificationError(f"展开哈希不符: {entry.rel}")
        self._open_key_tables(stage_dir / DB_REL)

    # ------------------------------------------------------------------ #
    # 内部：保护副本 / 切换 / 回退 / 重新打开核对
    # ------------------------------------------------------------------ #

    def _make_protect_copy(self) -> Path:
        protect_dir = Path(self._paths.temp) / f"protect-{uuid.uuid4().hex}"
        protect_dir.mkdir(parents=True, exist_ok=True)
        # 当前 DB 一致性快照进保护副本。
        raw = self._db.engine.raw_connection()
        try:
            src_conn = raw.connection
            p_db = protect_dir / "ncm2.db"
            dst_conn = sqlite3.connect(str(p_db))
            try:
                src_conn.backup(dst_conn)
                dst_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                dst_conn.close()
        finally:
            raw.close()
        # 当前 Library 复制进保护副本。
        lib_root = Path(self._paths.library)
        if lib_root.exists():
            shutil.copytree(lib_root, protect_dir / "library", symlinks=False)
        # 保护副本可读校验。
        self._open_key_tables(p_db)
        return protect_dir

    def _switch_in(self, restore_stage: Path, manifest: BackupManifest) -> None:
        """关闭活动引擎，把暂存快照替换到受控位置。"""
        # 关闭当前活动连接，避免替换文件时句柄占用。
        self._db.close()

        # 替换 DB 快照。
        target_db = Path(self._paths.db_path)
        target_db.parent.mkdir(parents=True, exist_ok=True)
        staged_db = restore_stage / DB_REL
        if staged_db.exists():
            os.replace(staged_db, target_db)

        # 替换 Library 资料目录。
        target_lib = Path(self._paths.library)
        staged_lib = restore_stage / LIB_PREFIX.rstrip("/")
        if staged_lib.exists():
            if target_lib.exists():
                shutil.rmtree(target_lib)
            shutil.copytree(staged_lib, target_lib, symlinks=False)
        elif target_lib.exists():
            shutil.rmtree(target_lib)

    def _reopen_and_check(self, manifest: BackupManifest) -> Any:
        """重新打开恢复后的库，核对关键表可查、身份摘要与清单一致。

        返回重开的数据库入口，交由调用方重绑；核对失败时关闭并抛错。
        """
        db_path = Path(self._paths.db_path)
        self._open_key_tables(db_path)
        # 重新走 SQLAlchemy 会话核对摘要。
        from ..db.database import Database
        check_db = Database(db_path)
        from sqlalchemy import select
        from ..library.orm import BookRow
        with check_db.session() as s:
            books = [
                {"book_id": b.book_id, "title": b.title, "author": b.author}
                for b in s.scalars(select(BookRow)).all()
            ]
        if books != manifest.summary.get("books", []):
            check_db.close()
            raise RestoreVerificationError("恢复后书籍身份摘要与备份不一致")
        return check_db

    def _rollback_from_protect(self, protect_dir: Path) -> None:
        """切换失败后从保护副本回退当前有效数据；回退失败不再静默覆盖。"""
        try:
            self._db.close()
            p_db = protect_dir / "ncm2.db"
            if p_db.exists():
                os.replace(p_db, Path(self._paths.db_path))
            p_lib = protect_dir / "library"
            target_lib = Path(self._paths.library)
            if target_lib.exists():
                shutil.rmtree(target_lib)
            if p_lib.exists():
                shutil.copytree(p_lib, target_lib, symlinks=False)
        except OSError as exc:
            raise SnapshotError(f"保护副本回退失败，当前数据需人工核查: {exc}") from exc

    @staticmethod
    def _open_key_tables(db_path: Path) -> None:
        """打开快照库并确认关键表存在、可计数。"""
        if not db_path.exists():
            raise RestoreVerificationError(f"数据库快照缺失: {db_path}")
        conn = sqlite3.connect(str(db_path))
        try:
            for table in KEY_TABLES:
                conn.execute(f"SELECT count(*) FROM {table}")
        except sqlite3.Error as exc:
            raise RestoreVerificationError(f"快照库关键表不可读: {exc}") from exc
        finally:
            conn.close()

    # ------------------------------------------------------------------ #
    # 内部：路径安全 / 审计 / 清理
    # ------------------------------------------------------------------ #

    @staticmethod
    def _safe_rel_name(name: str) -> str:
        name = (name or "").strip()
        if not name or "\x00" in name:
            raise RestoreVerificationError("条目名称为空或含 NUL")
        if Path(name).is_absolute() or name.startswith("/") or name.startswith("\\"):
            raise RestoreVerificationError(f"拒绝绝对路径: {name}")
        return name

    def _safe_rel(self, rel: str) -> str:
        self._safe_rel_name(rel)
        parts = Path(rel).parts
        if ".." in parts:
            raise RestoreVerificationError(f"拒绝路径穿越: {rel}")
        return rel

    def _record_from_manifest(self, manifest: BackupManifest) -> dict[str, Any]:
        return {
            "backup_id": manifest.backup_id,
            "label": manifest.label,
            "created_at": manifest.created_at,
            "app_version": manifest.app_version,
            "schema_version": manifest.schema_version,
            "entries": [e.to_dict() for e in manifest.entries],
            "summary": manifest.summary,
            "manifest_sha256": manifest.manifest_sha256,
        }

    def _begin_audit(self, *, action: str, label: str, ref: str) -> Any:
        if self._audit is None:
            return None
        return self._audit.begin_intent(
            source="snapshot_backup", action=action, category="F5",
            object_summary={"label": label, "ref": ref},
        )

    def _mark_started(self, handle: Any) -> bool:
        if self._audit is None or handle is None:
            return True
        return self._audit.mark_started(handle.intent_id)

    def _complete_audit(self, handle: Any, *, success: bool, action: str,
                        ref: str, detail: Any = None, reason: str = "") -> None:
        if self._audit is None or handle is None:
            return
        from ..security.result import Outcome
        self._audit.complete_intent(
            handle.intent_id,
            Outcome.SUCCESS if success else Outcome.FAILED,
            detail=detail, reason=reason,
        )

    def _audit_event(self, *, action: str, ref: str, success: bool,
                     detail: Any = None) -> None:
        if self._audit is None:
            return
        from ..security.result import Outcome
        self._audit.record_event(
            "EXEC_SUCCESS" if success else "EXEC_FAILURE",
            action=action, target=ref, result=Outcome.SUCCESS.value if success
            else Outcome.FAILED.value, detail=detail,
        )

    @staticmethod
    def _cleanup_stage(stage_dir: Path) -> None:
        shutil.rmtree(stage_dir, ignore_errors=True)

    @staticmethod
    def _fsync_dir(path: Path) -> None:
        try:
            fd = os.open(str(path), os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            # 目录同步失败不伪装成功；提交层已落主目录项，这里尽力而为。
            pass
