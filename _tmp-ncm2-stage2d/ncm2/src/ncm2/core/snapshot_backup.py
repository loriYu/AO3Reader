"""F5 本地数据快照备份 / 恢复 / 发布回滚隔离编排。

边界（D7 批次 F · F5）：

- 本模块只在隔离目录内做**本地数据快照**保护：SQLite 一致性快照（WAL 合并，
  不直接复制运行时主库文件）+ Library 资料文件 + 版本 / 结构标识；不连接真实
  云端、不使用真实凭据、不操作正式库与正式资料目录。
- 可安全回滚的单元是**数据快照**；程序文件版本由版本控制系统（Git）/ 发布
  管理承担，不在本模块的安全回滚范围内。本模块只负责发布前数据保护与数据
  恢复：**数据快照回滚不等同于程序版本回滚**，清单与回滚记录不宣称已恢复
  程序文件版本；程序版本与数据版本在清单中分别记录，不把切换程序文件描述成
  已恢复数据库与用户资料。本仓库当前没有独立的隔离程序发布 / 版本管理实现，
  程序回滚不在 F5 范围。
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
import re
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

# ---- 软件回滚数据范围分组（方案 2：软件数据 / 资料正文拆分）----
# 软件运行状态表：软件发布回滚可从快照合并覆盖。当前隔离库内属于软件运行
# 状态、可纳入软件回滚范围的仅模式状态单行表；规则 / 配置来自代码常量，不
# 落库，因此不在下列表内。
SOFTWARE_STATE_TABLES = (
    "mode_state",
)

# 用户资料数据表：软件回滚必须保留当前数据，不得覆盖、删除或抹除发布后
# 新增的 Book / BookFile 等用户资料元数据。
USER_DATA_TABLES = (
    "books",
    "book_files",
    "book_versions",
    "book_archive_entries",
    "book_distinct_pairs",
    "metadata_op_records",
    "review_tasks",
    "review_items",
    "credential_entries",
    "vault_meta",
    "credential_migration_runs",
    "remote_identity_links",
    "auth_grants",
    "auth_grant_objects",
    "candidates",
)

# 操作 / 审计记录表：软件回滚必须保留当前，避免抹掉发布后产生的真实授权、
# 审计事件与任务操作记录。
OPERATION_LOG_TABLES = (
    "security_audit_events",
    "audit_intents",
    "tasks",
    "task_events",
    "task_logs",
    "task_results",
    "upload_tasks",
    "delete_tasks",
    "clean_tasks",
)

# 软件回滚必须保留当前（用户资料 + 操作 / 审计记录）的表白名单。
PRESERVED_ON_SOFTWARE_ROLLBACK = USER_DATA_TABLES + OPERATION_LOG_TABLES

# 审计落库维度（与 ``ncm2.security.audit_service`` 常量同值；局部字符串避免
# core → security 包级导入环，取值不得改动 D6 既有三态语义）。
_AUDIT_STATE_RECORDED = "recorded"
_AUDIT_STATE_PENDING_REPAIR = "pending_repair"
_AUDIT_STATE_MISSING = "missing"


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


# 单元类型：完整批次（软件单元 + 正文单元）/ 仅软件单元 / 仅正文单元。
UNIT_FULL = "full"
UNIT_SOFTWARE = "software"
UNIT_BODY = "body"


@dataclass
class BackupManifest:
    backup_id: str
    label: str
    created_at: str
    app_version: str
    schema_version: str
    entries: list[BackupEntry] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)
    # 批次统一快照编号：同一批次的软件单元与正文单元据此关联。
    snapshot_id: str = ""
    # 单元类型：full / software / body。
    unit: str = UNIT_FULL
    # 正文 ↔ 数据库元数据关联清单：每条对应 book_file 的身份与正文指纹。
    pairing: list[dict[str, Any]] = field(default_factory=list)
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
            "snapshot_id": self.snapshot_id,
            "unit": self.unit,
            "pairing": self.pairing,
        }

    def to_dict(self) -> dict[str, Any]:
        out = self.core_dict()
        out["manifest_sha256"] = self.manifest_sha256
        return out

    def sign(self, hash_service: HashService) -> None:
        self.manifest_sha256 = hash_service.hash_bytes(
            _canonical_json(self.core_dict()).encode("utf-8")
        )

    @staticmethod
    def from_legacy(data: dict[str, Any]) -> "BackupManifest":
        return BackupManifest(
            backup_id=str(data["backup_id"]),
            label=str(data.get("label", "")),
            created_at=str(data["created_at"]),
            app_version=str(data["app_version"]),
            schema_version=str(data["schema_version"]),
            entries=[BackupEntry.from_dict(e) for e in data["entries"]],
            summary=data.get("summary", {}),
            snapshot_id=str(data.get("snapshot_id", data["backup_id"])),
            unit=str(data.get("unit", UNIT_FULL)),
            pairing=data.get("pairing", []),
            manifest_sha256=str(data.get("manifest_sha256", "")),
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
        # paths.root 先规范化解析，作为 Backup / Releases 根目录归属基准。
        self._paths_root = Path(paths.root).resolve(strict=False)
        self._backup_root = Path(paths.root) / "Backup"
        self._release_root = Path(paths.root) / "Releases"
        # 根目录自身归属校验先于任何目录创建 / 读取 / 复制 / 删除副作用。
        self._ensure_root_within_paths_root()
        self._backup_root.mkdir(parents=True, exist_ok=True)
        self._release_root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ #
    # 备份
    # ------------------------------------------------------------------ #

    def backup(self, label: str = "") -> dict[str, Any]:
        """完整灾难恢复批次：软件单元（DB 元数据/规则/配置/任务状态）+ 正文单元。

        失败 / 中断不留下被误认为完整有效的备份；已存在的有效备份不覆盖。
        """
        return self._backup(label, unit=UNIT_FULL, include_body=True)

    def backup_software(self, label: str = "") -> dict[str, Any]:
        """软件单元独立备份：仅数据库软件运行数据，不纳入 Library 正文文件。

        用于软件发布 / 规则配置回滚；该类回滚不覆盖用户新增或更新的正文。
        """
        return self._backup(label, unit=UNIT_SOFTWARE, include_body=False)

    def _backup(self, label: str, *, unit: str, include_body: bool) -> dict[str, Any]:
        backup_id = uuid.uuid4().hex
        # 根目录运行时归属复核：在审计副作用、暂存提交、最终目录读取 / 删除 /
        # 替换之前完成；根被重定向出 paths.root 时 fail-closed，不留半成品。
        self._ensure_root_within_paths_root()
        stage_dir = Path(self._paths.temp) / f"backup-stage-{backup_id}"
        audit_handle = self._begin_audit(action="backup", label=label, ref=backup_id)
        self._audit_ready(audit_handle)
        try:
            stage_dir.mkdir(parents=True, exist_ok=True)
            entries: list[BackupEntry] = []

            # 1. SQLite 一致性快照（合并 WAL），不直接复制运行时主库文件。
            self._snapshot_database(stage_dir, entries)

            # 2. 正文 Library 文件（相对路径 + 大小 + 哈希），跳过符号链接；
            #    软件单元独立备份不采集正文。
            pairing: list[dict[str, Any]] = []
            if include_body:
                entries.extend(self._collect_library_files(stage_dir))
                pairing = self._collect_pairing()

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
                snapshot_id=backup_id,
                unit=unit,
                pairing=pairing,
            )
            manifest.sign(self._hash)
            self._write_manifest(stage_dir, manifest)

            # 4. 暂存内完整校验：清单自哈希 + 逐项回读 + DB 快照可打开。
            self._verify_manifest(stage_dir, manifest)

            # 5. 正式提交前推进 STARTED：未可靠持久化则拒绝提交，不得先替换
            #    正式备份目录再补审计。
            if not self._mark_started(audit_handle):
                raise SnapshotError("STARTED 未可靠持久化，拒绝提交备份")

            # 原子提交；已存在有效备份拒绝覆盖。最终目录必须经统一安全路径解析
            # （根归属复核 + 单组件校验 + resolve 归属），不得直接拼接未校验根目录。
            final_dir = self._resolve_within(self._backup_root, backup_id, root_label="备份")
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
            try:
                self._complete_audit(audit_handle, success=False,
                                     action="backup", ref=backup_id,
                                     reason=f"{type(exc).__name__}: {exc}")
            except Exception:
                # 失败闭环本身不可靠时不叠加新异常掩盖原始失败原因；意图保留
                # 待 D6 恢复核对幂等补写。
                pass
            raise

    # ------------------------------------------------------------------ #
    # 恢复
    # ------------------------------------------------------------------ #

    def restore(self, backup_id: str) -> dict[str, Any]:
        """校验备份后受控切换到当前受控位置；失败不破坏当前有效数据。

        流程：读清单并校验 → 版本兼容 → 展开隔离暂存并逐项校验 → 建当前数据
        保护副本 → 分阶段受控切换 → 重新打开核对关键表 / 身份摘要；任一阶段发生
        变更后失败，从已验证的保护副本完整回退 DB + Library。
        """
        source_dir = self._backup_dir(backup_id)
        if not source_dir.exists():
            raise BackupNotFoundError(f"备份不存在: {backup_id}")

        manifest = self._parse_manifest_raw(source_dir)
        if manifest is None:
            raise RestoreVerificationError(f"备份清单无效或缺失: {backup_id}")
        self._verify_unit_identity(manifest, backup_id)

        if manifest.schema_version != self._current_schema_version():
            raise IncompatibleVersionError(
                f"备份结构版本 {manifest.schema_version} 与当前 "
                f"{self._current_schema_version()} 不兼容"
            )

        return self._restore_snapshot(
            source_dir, manifest, audit_action="restore", ref=backup_id,
            restore_body=True,
        )

    def restore_software(self, backup_id: str) -> dict[str, Any]:
        """仅恢复软件单元（数据库软件运行数据），不覆盖 Library 正文。

        用于软件发布 / 规则配置回滚：用户新增或更新的正文文件保持不变；
        仅替换受控 DB，失败从 DB 保护副本回退。软件单元清单不含正文条目。
        """
        source_dir = self._backup_dir(backup_id)
        if not source_dir.exists():
            raise BackupNotFoundError(f"备份不存在: {backup_id}")

        manifest = self._parse_manifest_raw(source_dir)
        if manifest is None:
            raise RestoreVerificationError(f"备份清单无效或缺失: {backup_id}")
        self._verify_unit_identity(manifest, backup_id)
        if manifest.unit not in (UNIT_SOFTWARE, UNIT_FULL):
            raise RestoreVerificationError(
                f"该备份非软件单元，不能用于软件独立回滚: {backup_id}")

        if manifest.schema_version != self._current_schema_version():
            raise IncompatibleVersionError(
                f"备份结构版本 {manifest.schema_version} 与当前 "
                f"{self._current_schema_version()} 不兼容"
            )

        return self._restore_snapshot(
            source_dir, manifest, audit_action="restore_software",
            ref=backup_id, restore_body=False,
        )

    # ------------------------------------------------------------------ #
    # 内部：受控恢复核心链路（restore / 发布回滚复用）
    # ------------------------------------------------------------------ #

    def _restore_snapshot(self, unit_dir: Path, manifest: BackupManifest,
                          *, audit_action: str, ref: str,
                          restore_body: bool = True) -> dict[str, Any]:
        """把一个已校验快照单元受控恢复到受控位置。

        分阶段记录切换进度；任一阶段已发生文件变更后，后续异常都尝试从保护
        副本完整回退；回退成功后重开 DB 核对关键表与切换前身份摘要；回退失败
        保留保护副本并 fail-closed，不在 finally 中无条件删除唯一可用副本。

        ``restore_body=False`` 为软件单元独立恢复：只替换受控 DB，Library 正文
        保持当前用户数据不变，保护副本 / 切换 / 回退均跳过 Library。
        """
        audit_handle = self._begin_audit(action=audit_action, label=manifest.label,
                                         ref=ref)
        self._audit_ready(audit_handle)
        stage_dir = Path(self._paths.temp) / f"restore-stage-{uuid.uuid4().hex}"
        protect_dir: Optional[Path] = None
        protect_summary: Optional[dict[str, Any]] = None
        # 切换阶段：none（未变更）→ db_replaced（DB 已替换）→ lib_replaced（Library 已替换）。
        state: dict[str, str] = {"phase": "none"}
        success = False
        rollback_ok = False
        recovered = False
        protect_retained = False
        try:
            # 1. 清单自哈希 + 条目完整性复核（展开前完成）。
            self._verify_manifest(unit_dir, manifest)
            # 2. 展开到隔离暂存并逐项校验（大小 / 哈希 / 路径安全 / 可打开）。
            stage_dir.mkdir(parents=True, exist_ok=True)
            self._expand_and_verify(unit_dir, stage_dir, manifest)

            # 3. 切换前为当前有效数据建保护副本并校验可读，记录切换前身份摘要。
            protect_dir = self._make_protect_copy(restore_body=restore_body)
            protect_summary = self._summary_from_protect(protect_dir)

            # 4. 破坏性切换前推进 STARTED：未可靠持久化则拒绝替换 DB/Library，
            #    不得先替换 DB 或 Library 再补审计。
            if not self._mark_started(audit_handle):
                raise SnapshotError("STARTED 未可靠持久化，拒绝切换 DB/Library")

            # 5. 分阶段受控切换；阶段随真实文件变更实时写回 state。
            self._switch_in_phase(stage_dir, manifest, state,
                                  restore_body=restore_body)

            # 5. 重新打开核对关键表与身份摘要。
            check_db = self._reopen_and_check(
                manifest, restore_body=restore_body,
                protect_summary=protect_summary, stage_dir=stage_dir)

            # 切换后持久化连接已关闭；把服务与审计服务重绑到重开的库。
            self._db = check_db
            if self._audit is not None:
                self._audit._db = check_db

            shutil.rmtree(stage_dir, ignore_errors=True)
            record = self._record_from_manifest(manifest)
            record["restored_at"] = _now().isoformat()
            # 闭环本次执行意图：完整批次整库替换后原始意图可能已随快照库回滚，
            # 在重开库补记可追溯闭环记录；结果事件由 complete_intent 落库并
            # 回写 event_id 关联。
            closed_handle = self._reconcile_after_switch(
                audit_handle, audit_action, ref, restore_body)
            self._complete_audit(
                closed_handle, success=True, action=audit_action, ref=ref,
                detail={"ref": ref, "restore_body": restore_body,
                        "original_intent_id": audit_handle.intent_id,
                        "reconciled": closed_handle is not audit_handle})
            success = True
            return record
        except Exception as exc:
            if state["phase"] != "none" and protect_dir is not None:
                # 只要 DB 或 Library 任一部分已发生变更，就必须尝试完整回退。
                try:
                    rollback_db = self._rollback_from_protect(
                        protect_dir, protect_summary, restore_body=restore_body)
                    rollback_ok = True
                    # 回退后把服务与审计服务重绑到回退核对通过的库。
                    self._db = rollback_db
                    if self._audit is not None:
                        self._audit._db = rollback_db
                    recovered = True
                except SnapshotError:
                    # 回退本身失败：保护副本保留供人工处理，不再删除。
                    protect_retained = True
                    raise
            elif state["phase"] == "none":
                # DB 尚未替换（关闭连接后、DB 替换前失败）：受控位置文件未变更，
                # 但活动连接可能已被关闭。尝试重开当前库并核对切换前身份；
                # 成功才重绑服务 / 审计服务，失败则保留保护副本 fail-closed。
                try:
                    current_db = self._reopen_untouched_current(protect_summary)
                    self._db = current_db
                    if self._audit is not None:
                        self._audit._db = current_db
                    recovered = True
                except SnapshotError:
                    # 重开失败：受控位置 DB 文件未变更，但活动入口已关闭。保留
                    # 保护副本，并尝试用临时独立连接在原库上完成失败意图闭环；
                    # 不把服务 / 审计入口错绑到不可用连接。
                    protect_retained = True
                    self._close_failed_audit_loop(
                        audit_handle, audit_action, ref,
                        reason=f"{type(exc).__name__}: {exc}")
                    raise
            try:
                self._complete_audit(audit_handle, success=False,
                                     action=audit_action, ref=ref,
                                     reason=f"{type(exc).__name__}: {exc}")
            except Exception:
                # 失败闭环本身不可靠时不叠加新异常掩盖原始失败原因；意图保留
                # 待 D6 恢复核对幂等补写。
                pass
            raise
        finally:
            # 隔离暂存目录无论成功 / 失败都清理；保护副本仅在成功、回退成功或
            # 替换前失败后重开核验成功后清理。切换前失败（state=none，受控位置
            # 未变更）保护副本是临时复制；已发生变更后回退失败、或替换前失败后
            # 重开失败的保护副本保留供人工处理，不在 finally 中无条件删除。
            shutil.rmtree(stage_dir, ignore_errors=True)
            if protect_dir is not None and not protect_retained:
                if success or rollback_ok or recovered:
                    shutil.rmtree(protect_dir, ignore_errors=True)

    def _switch_in_phase(self, restore_stage: Path, manifest: BackupManifest,
                         state: dict[str, str],
                         *, restore_body: bool = True) -> None:
        """分阶段替换受控位置；阶段推进实时写回 ``state``，不依赖方法是否返回。

        阶段推进：关闭活动引擎 → 替换 DB 快照（``db_replaced``）→ 替换 Library
        （``lib_replaced``）。任一步失败，调用方据 ``state`` 判断已完成阶段并回退。

        完整批次（``restore_body=True``）：DB 整库替换，Library 一并替换。
        软件独立回滚（``restore_body=False``）：**不整库替换 DB**，只把软件
        运行状态表从快照合并进当前库；用户资料表与操作 / 审计记录表保留当前
        数据，Library 正文保持当前用户数据不变。
        """
        # 关闭当前活动连接，避免替换文件时句柄占用。
        self._db.close()

        # 阶段一：DB 快照。
        target_db = Path(self._paths.db_path)
        target_db.parent.mkdir(parents=True, exist_ok=True)
        staged_db = restore_stage / DB_REL
        if staged_db.exists():
            if restore_body:
                # 完整灾难恢复：整库替换（DB + Library 全部回到快照时点）。
                os.replace(staged_db, target_db)
            else:
                # 软件独立回滚：按软件状态表合并，不整库覆盖资料 / 操作记录。
                self._merge_software_state(staged_db, target_db)
        state["phase"] = "db_replaced"

        # 阶段二：替换 Library 资料目录（仅完整批次）。
        if not restore_body:
            return
        target_lib = Path(self._paths.library)
        staged_lib = restore_stage / LIB_PREFIX.rstrip("/")
        if staged_lib.exists():
            if target_lib.exists():
                shutil.rmtree(target_lib)
            shutil.copytree(staged_lib, target_lib, symlinks=False)
        elif target_lib.exists():
            shutil.rmtree(target_lib)
        state["phase"] = "lib_replaced"

    def _merge_software_state(self, staged_db: Path, target_db: Path) -> None:
        """软件单元回滚：只合并软件运行状态表，保留用户资料与操作 / 审计记录。

        快照库（``staged_db``）仍为整库备份存档；恢复时只读取
        :data:`SOFTWARE_STATE_TABLES` 内的状态表，在当前库单事务内覆盖这些表。
        用户资料表、授权 / 审计 / 任务操作记录表的当前行一律不删除、不覆盖，
        避免软件回滚抹掉发布后新增的 Book / BookFile 元数据与真实操作记录。
        """
        target_conn = sqlite3.connect(str(target_db))
        try:
            snap_conn = sqlite3.connect(str(staged_db))
            try:
                for table in SOFTWARE_STATE_TABLES:
                    self._merge_table(target_conn, snap_conn, table)
                target_conn.commit()
            except sqlite3.Error:
                target_conn.rollback()
                raise
            finally:
                snap_conn.close()
        except sqlite3.Error as exc:
            raise SnapshotError(f"软件状态表合并失败: {exc}") from exc
        finally:
            target_conn.close()

    @staticmethod
    def _merge_table(target: sqlite3.Connection, snap: sqlite3.Connection,
                     table: str) -> None:
        """在当前库事务内用快照行覆盖单张软件状态表。

        表结构以当前库为准（结构版本已在恢复入口校验一致）；表缺失或无列则
        跳过，不臆造结构。表名取自模块内固定白名单常量，非外部输入。
        """
        cols = [r[1] for r in target.execute(
            f"PRAGMA table_info({table})").fetchall()]
        if not cols:
            return
        col_sql = ", ".join(cols)
        rows = snap.execute(f"SELECT {col_sql} FROM {table}").fetchall()
        target.execute(f"DELETE FROM {table}")
        if rows:
            ph = ", ".join("?" for _ in cols)
            target.executemany(
                f"INSERT INTO {table} ({col_sql}) VALUES ({ph})", rows)

    def list_backups(self) -> list[dict[str, Any]]:
        """只读列出校验通过的有效备份。"""
        # exists / iterdir / 读取 manifest 之前先复核根目录归属；根被重定向
        # 出 paths.root 时 fail-closed，不得把外部目录内容当作备份列表返回。
        self._ensure_root_within_paths_root()
        out: list[dict[str, Any]] = []
        if not self._backup_root.exists():
            return out
        for child in sorted(self._backup_root.iterdir()):
            # 只读列举：非法 / 逃逸 / 身份不符条目安全跳过，不删除、不移动、
            # 不修复，也不纳入结果；先做路径与身份校验，最后才读取 manifest。
            try:
                if child.is_symlink():
                    continue
                if not child.is_dir():
                    continue
                # child.name 单组件校验 + resolve 归属复核（在 Backup 根与 paths.root 内）。
                safe_dir = self._resolve_within(
                    self._backup_root, child.name, root_label="备份")
                if not safe_dir.is_dir():
                    continue
                # 先解析清单原始结构 → 核对目录身份 → 最后才做条目文件大小 /
                # 哈希与 DB 打开校验；别名目录不在身份核对前读取全部文件内容。
                manifest = self._read_manifest_raw(safe_dir)
                if manifest is None:
                    continue
                self._verify_unit_identity(manifest, child.name)
                self._verify_manifest(safe_dir, manifest)
            except SnapshotError:
                continue
            out.append(self._record_from_manifest(manifest))
        return out

    # ------------------------------------------------------------------ #
    # 发布快照单元登记与回滚（隔离演练）
    # ------------------------------------------------------------------ #

    def register_release(self, version_id: str,
                         source_backup_id: str) -> dict[str, Any]:
        """从一个真实数据快照建立发布单元（数据快照，非程序文件）。

        复制备份快照的实体文件（DB + Library）到 Releases/<version>，清单
        版本标识改为 version_id 并重签自哈希；程序文件版本不在此单元范围。

        登记属于有文件系统副作用的操作：执行前必须取得可靠审计意图，STARTED
        未持久化前不复制文件、不创建发布单元；失败 / 中断清理半成品发布目录。
        """
        dst_dir = self._release_dir(version_id)
        src_dir = self._backup_dir(source_backup_id)
        audit_handle = self._begin_audit(
            action="register_release", label=version_id, ref=source_backup_id)
        self._audit_ready(audit_handle)
        try:
            if not src_dir.exists():
                raise BackupNotFoundError(f"源备份快照不存在: {source_backup_id}")
            if dst_dir.exists():
                raise BackupConflictError(f"发布单元已存在: {version_id}")

            src_manifest = self._load_manifest(src_dir, require_files=True)
            if src_manifest is None:
                raise RestoreVerificationError(f"源备份快照清单无效: {source_backup_id}")
            self._verify_unit_identity(src_manifest, source_backup_id)

            # 破坏性复制前推进 STARTED：未可靠持久化则拒绝创建发布单元，
            # 不先复制文件再补审计。
            if not self._mark_started(audit_handle):
                raise SnapshotError("STARTED 未可靠持久化，拒绝创建发布单元")

            # 复制实体文件（DB 快照 + Library 资料），稍后覆盖清单。
            shutil.copytree(src_dir, dst_dir)
            new_manifest = BackupManifest(
                backup_id=version_id,
                label="release",
                created_at=_now().isoformat(),
                app_version=src_manifest.app_version,
                schema_version=src_manifest.schema_version,
                entries=src_manifest.entries,
                summary=src_manifest.summary,
                snapshot_id=src_manifest.snapshot_id or source_backup_id,
                unit=src_manifest.unit,
                pairing=src_manifest.pairing,
            )
            new_manifest.sign(self._hash)
            self._write_manifest(dst_dir, new_manifest)
            self._verify_manifest(dst_dir, new_manifest, require_files=True)
            self._complete_audit(
                audit_handle, success=True, action="register_release",
                ref=source_backup_id,
                detail={"version_id": version_id,
                        "source_backup_id": source_backup_id})
            return self._record_from_manifest(new_manifest)
        except Exception as exc:
            # 清理半成品发布目录；清理前再次复核目标确实位于 Releases 根内，
            # 绝不能因非法 version_id 清理根目录之外的目录。
            cleanup_dir = self._safe_release_cleanup_dir(version_id)
            if cleanup_dir is not None and cleanup_dir.exists():
                shutil.rmtree(cleanup_dir, ignore_errors=True)
            # 失败闭环单独容错：闭环本身不可靠时不叠加新异常掩盖原始业务
            # 失败原因；意图保留待 D6 受控核对后幂等补写，不伪造审计成功。
            try:
                self._complete_audit(
                    audit_handle, success=False, action="register_release",
                    ref=source_backup_id,
                    reason=f"{type(exc).__name__}: {exc}")
            except Exception:
                pass
            raise

    def mark_release_failed(self, version_id: str) -> dict[str, Any]:
        """标记发布单元失败（留痕，不做回滚动作）。"""
        release_dir = self._release_dir(version_id)
        manifest = self._load_manifest(
            release_dir, require_files=False)
        if manifest is None:
            raise BackupNotFoundError(f"发布单元不存在: {version_id}")
        self._verify_unit_identity(manifest, version_id)
        self._audit_event(action="release_failed", ref=version_id,
                          success=False, detail={"version_id": version_id})
        return self._record_from_manifest(manifest)

    def rollback_release(self, previous_version_id: str) -> dict[str, Any]:
        """发布失败后把受控数据真正回滚到上一有效数据快照单元。

        复用受控恢复链路：实体校验（DB + Library + 哈希）→ 保护副本 → 分阶段
        切换 → 重开核对。目标缺失 / 清单损坏 / 哈希不符 fail-closed，当前数据不
        被破坏；程序文件版本不在此回滚范围，不宣称已实现程序文件回滚。

        软件单元回滚（``unit=software``）只替换受控 DB，不覆盖用户新增或更新的
        Library 正文；完整批次（``full``）按同一快照编号连同正文一并恢复。
        """
        target_dir = self._release_dir(previous_version_id)
        if not target_dir.exists():
            raise BackupNotFoundError(
                f"回滚目标发布单元不存在: {previous_version_id}")
        manifest = self._load_manifest(target_dir, require_files=True)
        if manifest is None:
            raise RestoreVerificationError(
                f"回滚目标清单损坏 / 缺失 / 哈希不符: {previous_version_id}"
            )
        self._verify_unit_identity(manifest, previous_version_id)
        if manifest.schema_version != self._current_schema_version():
            raise IncompatibleVersionError(
                f"回滚目标结构版本 {manifest.schema_version} 与当前 "
                f"{self._current_schema_version()} 不兼容"
            )

        restore_body = manifest.unit != UNIT_SOFTWARE
        record = self._restore_snapshot(
            target_dir, manifest, audit_action="release_rollback",
            ref=previous_version_id, restore_body=restore_body)
        record["rolled_back_at"] = _now().isoformat()
        record["restore_body"] = restore_body
        return record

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
        """采集恢复后可核对的关键身份摘要、各类记录数量与数据范围说明。

        - ``books``：书籍逻辑身份清单（book_id/title/author）。
        - ``counts``：关键表记录数量，区分软件运行数据（资料元数据 / 授权 / 模式
          状态）与正文条目；恢复 / 回滚后据此核对记录数量一致。
        - ``data_scope``：备份单元口径说明——DB 快照承载软件运行数据，
          ``library/`` 条目为资料正文，二者在同一版本快照内保持一致；本模块不
          把正文混入独立的"软件配置备份"单元。
        """
        from sqlalchemy import select, text
        from ..library.orm import BookFileRow, BookRow

        with self._db.session() as s:
            books = [
                {"book_id": b.book_id, "title": b.title, "author": b.author}
                for b in s.scalars(select(BookRow)).all()
            ]
            file_count = len(s.scalars(select(BookFileRow)).all())
            counts = {
                "books": len(books),
                "book_files": file_count,
                "book_versions": self._count_table(s, "book_versions"),
                "auth_grants": self._count_table(s, "auth_grants"),
                "mode_state": self._count_table(s, "mode_state"),
            }
        return {
            "books": books,
            "book_files": file_count,
            "counts": counts,
            "data_scope": (
                "db=ncm2.db snapshot of software runtime data (metadata/grants/"
                "mode state); library/=body files carried in the same version snapshot"
            ),
        }

    @staticmethod
    def _count_table(session: Any, table: str) -> int:
        """计数固定白名单内的关键表；表缺失或不可读记 0，不中断备份。

        ``table`` 取值为本模块内固定常量，非外部输入，不构成 SQL 注入面。
        """
        try:
            row = session.execute(text(f"SELECT count(*) FROM {table}")).scalar()
            return int(row or 0)
        except Exception:
            return 0

    def _collect_pairing(self, db_entry: Any = None) -> list[dict[str, Any]]:
        """采集正文 ↔ 数据库元数据关联清单。

        每条对应一条 ``book_files`` 记录：书标识、源路径、正文文件名、
        正文指纹与大小；完整灾难恢复时据此核对 DB 指向的正文文件存在且哈希匹配。
        """
        from sqlalchemy import select
        from ..library.orm import BookFileRow

        lib_root = Path(self._paths.library)
        entry = db_entry if db_entry is not None else self._db
        pairing: list[dict[str, Any]] = []
        with entry.session() as s:
            for f in s.scalars(select(BookFileRow)).all():
                rel = ""
                try:
                    src = Path(f.source_path)
                    if lib_root.exists():
                        rel = src.relative_to(lib_root).as_posix()
                except ValueError:
                    rel = ""
                pairing.append({
                    "book_id": f.book_id,
                    "file_id": f.file_id,
                    "original_name": f.original_name,
                    "library_rel": rel,
                    "sha256": f.sha256,
                    "size": f.size,
                })
        return pairing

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

    def _read_manifest_safe(self, unit_dir: Path) -> Optional[BackupManifest]:
        """统一安全清单读取入口：清单文件经逐级路径校验后再读取 / 解析。

        先复用 `_safe_entry_path` 校验 manifest.json 本身及其逐级组件不是
        symlink、resolve 后落在 unit_dir 解析目录内；随后才 exists / read_text /
        json 解析。manifest.json 被替换为指向 paths.root 外部的 symlink、junction
        或路径重定向时 fail-closed，不读取外部清单。路径不安全按清单不可用处理。
        """
        try:
            path = self._safe_entry_path(unit_dir, MANIFEST_NAME, unit_label="清单")
        except SnapshotError:
            return None
        if not path.exists():
            return None
        try:
            return BackupManifest.from_legacy(
                json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _parse_manifest_raw(self, unit_dir: Path) -> Optional[BackupManifest]:
        """解析清单 JSON 结构，不做自哈希 / 条目完整性校验（走统一安全入口）。"""
        return self._read_manifest_safe(unit_dir)

    def _read_manifest_raw(self, unit_dir: Path) -> Optional[BackupManifest]:
        """只解析清单原始结构，不执行条目大小 / 哈希 / DB 打开校验（走统一安全入口）。

        用于先核对目录身份、再做完整性校验的顺序场景，避免别名目录在身份
        核对前先读取其全部正文文件。
        """
        return self._read_manifest_safe(unit_dir)

    def _load_manifest(self, unit_dir: Path, *, require_files: bool = True) -> Optional[BackupManifest]:
        manifest = self._read_manifest_raw(unit_dir)
        if manifest is None:
            return None
        try:
            self._verify_manifest(unit_dir, manifest, require_files=require_files)
        except SnapshotError:
            return None
        return manifest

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
            # 逐级校验父目录组件与最终文件，归属 unit_dir 内；后续 stat /
            # 哈希读取全部使用该安全路径，不先读文件再做归属校验。
            path = self._safe_entry_path(unit_dir, entry.rel, unit_label="备份")
            if not path.exists():
                raise RestoreVerificationError(f"条目缺失: {entry.rel}")
            if path.stat().st_size != entry.size:
                raise RestoreVerificationError(f"条目大小不符: {entry.rel}")
            digest = self._hash.hash_file(path)
            if digest != entry.sha256:
                raise RestoreVerificationError(f"条目哈希不符: {entry.rel}")

        # DB 快照同样逐级验证（db 父目录符号链接不得忽略）；必须能重新打开并查关键表。
        db_path = self._safe_entry_path(unit_dir, DB_REL, unit_label="备份")
        if require_files and db_path.exists():
            self._open_key_tables(db_path)

    def _expand_and_verify(self, source_dir: Path, stage_dir: Path,
                           manifest: BackupManifest) -> None:
        for entry in manifest.entries:
            self._safe_rel(entry.rel)
            # 源条目逐级校验父目录组件与最终文件，不得只检查最终文件 is_symlink()。
            src = self._safe_entry_path(source_dir, entry.rel, unit_label="源")
            dst = stage_dir / entry.rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not src.exists():
                raise RestoreVerificationError(f"源条目缺失: {entry.rel}")
            shutil.copy2(src, dst)
            # 展开副本同样逐级校验后再比对大小与哈希。
            dst_safe = self._safe_entry_path(stage_dir, entry.rel, unit_label="展开")
            if dst_safe.stat().st_size != entry.size:
                raise RestoreVerificationError(f"展开大小不符: {entry.rel}")
            if self._hash.hash_file(dst_safe) != entry.sha256:
                raise RestoreVerificationError(f"展开哈希不符: {entry.rel}")
        self._open_key_tables(
            self._safe_entry_path(stage_dir, DB_REL, unit_label="展开"))

    # ------------------------------------------------------------------ #
    # 内部：保护副本 / 切换 / 回退 / 重新打开核对
    # ------------------------------------------------------------------ #

    def _make_protect_copy(self, *, restore_body: bool = True) -> Path:
        protect_dir = Path(self._paths.temp) / f"protect-{uuid.uuid4().hex}"
        protect_dir.mkdir(parents=True, exist_ok=True)
        try:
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
            # 当前 Library 复制进保护副本（仅完整批次；软件独立回滚正文不参与回退）。
            if restore_body:
                lib_root = Path(self._paths.library)
                if lib_root.exists():
                    shutil.copytree(lib_root, protect_dir / "library", symlinks=False)
            # 保护副本可读校验。
            self._open_key_tables(p_db)
        except Exception:
            # 保护副本创建中途失败：清理不完整的保护目录，不留半成品供误用。
            shutil.rmtree(protect_dir, ignore_errors=True)
            raise
        return protect_dir

    def _reopen_and_check(self, manifest: BackupManifest,
                          *, restore_body: bool = True,
                          protect_summary: Optional[dict[str, Any]] = None,
                          stage_dir: Optional[Path] = None) -> Any:
        """重新打开恢复后的库，核对关键表可查、身份摘要、记录数量与备份一致。

        核对通过后再做一次关键读写自检（写一条探针行 → 读回 → 删除，不留残留）；
        返回重开的数据库入口交由调用方重绑；核对失败时关闭并抛错。

        完整批次（``restore_body=True``）：按快照摘要核对书籍身份 / 数量，并核对
        正文 ↔ DB 配对清单与实际文件、指纹逐项一致。

        软件独立回滚（``restore_body=False``）：资料表与操作记录表保留当前，
        不按快照摘要回退书籍身份；改为核对：① 软件状态表与快照一致；② 软件
        回滚必须保留的用户资料 / 操作记录表数量未减少；③ 以当前 DB 现算配对
        清单，双向核对 DB 记录 ↔ 当前 Library 正文（存在性、大小、哈希、文件名），
        不允许 DB 指向的正文缺失或留下无记录的静默孤儿。
        """
        db_path = Path(self._paths.db_path)
        self._open_key_tables(db_path)
        # 重新走 SQLAlchemy 会话核对摘要。
        from ..db.database import Database
        check_db = Database(db_path)
        try:
            from sqlalchemy import select
            from ..library.orm import BookRow
            with check_db.session() as s:
                books = [
                    {"book_id": b.book_id, "title": b.title, "author": b.author}
                    for b in s.scalars(select(BookRow)).all()
                ]
            if restore_body:
                if books != manifest.summary.get("books", []):
                    raise RestoreVerificationError("恢复后书籍身份摘要与备份不一致")
                self._check_counts(check_db, manifest.summary)
                if manifest.pairing:
                    self._verify_pairing(check_db, manifest.pairing)
            else:
                stage_db = stage_dir / DB_REL if stage_dir else None
                self._check_software_rollback(
                    check_db, stage_db, protect_summary)
            self._post_restore_io_check(check_db)
        except Exception:
            self._close_entry(check_db)
            raise
        return check_db

    def _check_software_rollback(
        self, db_entry: Any, stage_db: Path,
        protect_summary: Optional[dict[str, Any]]) -> None:
        """软件独立回滚后的核对：软件状态表对齐快照、保留表未减少、双向配对一致。"""
        # 1. 软件状态表与快照一致（模式状态等可回滚状态）。
        self._check_software_state_against_snapshot(stage_db)
        # 2. 必须保留的用户资料 / 操作记录表数量不得少于切换前。
        if protect_summary is not None:
            self._check_preserved_counts(db_entry, protect_summary)
        # 3. 以当前 DB 现算配对清单，双向核对当前 Library 正文。
        pairing = self._collect_pairing(db_entry)
        self._verify_pairing(db_entry, pairing)
        # 4. 反向扫描：Library 实际正文必须都有对应 DB 记录，不留孤儿正文。
        self._verify_body_orphans(db_entry)

    def _verify_body_orphans(self, db_entry: Any) -> None:
        """扫描 Library 实际文件，比对 DB 资料记录；多出的正文 fail-closed。

        软件回滚保留当前用户资料：若某正文文件在 Library 存在但 DB 已无对应
        记录（孤儿正文），说明 DB 与正文脱节，必须阻断，不留下静默孤儿。
        """
        from sqlalchemy import select
        from ..library.orm import BookFileRow

        lib_root = Path(self._paths.library)
        live_rel: set[str] = set()
        with db_entry.session() as s:
            for f in s.scalars(select(BookFileRow)).all():
                try:
                    live_rel.add(Path(f.source_path).relative_to(lib_root).as_posix())
                except ValueError:
                    live_rel.add(f.original_name)
        actual = self._library_inventory(lib_root)
        orphan = sorted(set(actual) - live_rel)
        if orphan:
            raise RestoreVerificationError(
                f"Library 存在无 DB 记录的孤儿正文: {orphan}，fail-closed")

    def _check_software_state_against_snapshot(self, stage_db: Path) -> None:
        """核对软件状态表内容与快照一致。快照库已在展开阶段校验可打开。"""
        target_path = Path(self._paths.db_path)
        for table in SOFTWARE_STATE_TABLES:
            expected = self._table_rows_sqlite(stage_db, table)
            actual = self._table_rows_sqlite(target_path, table)
            if expected != actual:
                raise RestoreVerificationError(
                    f"软件状态表 {table} 与快照不一致，回滚 fail-closed")

    @staticmethod
    def _table_rows_sqlite(db_path: Path, table: str) -> list[tuple[Any, ...]]:
        """按列名排序读取单表全部行；表缺失返回空列表。表名取自模块白名单。"""
        if not db_path.exists():
            return []
        conn = sqlite3.connect(str(db_path))
        try:
            cols = [r[1] for r in conn.execute(
                f"PRAGMA table_info({table})").fetchall()]
            if not cols:
                return []
            col_sql = ", ".join(cols)
            rows = conn.execute(
                f"SELECT {col_sql} FROM {table} ORDER BY {col_sql}").fetchall()
            return sorted(tuple(r) for r in rows)
        except sqlite3.Error:
            return []
        finally:
            conn.close()

    def _check_preserved_counts(self, db_entry: Any,
                                protect_summary: dict[str, Any]) -> None:
        """核对软件回滚必须保留的表记录数量未减少。"""
        expected = protect_summary.get("preserved", {})
        target_path = Path(self._paths.db_path)
        for table, before in expected.items():
            after = self._sqlite_count_path(target_path, table)
            if after < before:
                raise RestoreVerificationError(
                    f"软件回滚抹除了保留表 {table} 的记录: 切换前 {before}, "
                    f"回滚后 {after}，fail-closed")

    @staticmethod
    def _sqlite_count_path(db_path: Path, table: str) -> int:
        if not db_path.exists():
            return 0
        conn = sqlite3.connect(str(db_path))
        try:
            return int(conn.execute(
                f"SELECT count(*) FROM {table}").fetchone()[0] or 0)
        except sqlite3.Error:
            return 0
        finally:
            conn.close()

    def _verify_pairing(self, db_entry: Any,
                        pairing: list[dict[str, Any]]) -> None:
        """核对正文 ↔ 数据库元数据关联完整性（完整灾难恢复后）。

        逐条核对：DB 中对应 ``book_files`` 记录仍存在；Library 下关联正文文件
        存在、非符号链接；大小与 SHA-256 与清单记录一致。反向核对 DB 内每条
        ``book_files`` 都在配对清单内。任一不符 fail-closed，不允许出现 DB 指向
        的正文缺失、或正文版本与 DB 记录不一致。
        """
        from sqlalchemy import select
        from ..library.orm import BookFileRow
        lib_root = Path(self._paths.library)
        staged: dict[str, dict[str, Any]] = {p["file_id"]: p for p in pairing}
        with db_entry.session() as s:
            live = {f.file_id: f for f in s.scalars(select(BookFileRow)).all()}

        missing_db = sorted(set(staged) - set(live))
        extra_db = sorted(set(live) - set(staged))
        if missing_db or extra_db:
            raise RestoreVerificationError(
                f"正文关联清单与 DB 记录不一致: 清单有 DB 缺 {missing_db}, "
                f"DB 有清单缺 {extra_db}")

        for file_id, rec in staged.items():
            entry = live[file_id]
            rel = rec.get("library_rel") or ""
            body_path = lib_root / rel if rel else None
            if body_path is None or not body_path.exists() or body_path.is_symlink():
                raise RestoreVerificationError(
                    f"DB 指向的正文文件缺失或为符号链接: {file_id} {rel}")
            actual_size = body_path.stat().st_size
            actual_hash = self._hash.hash_file(body_path)
            if rec.get("size") is not None and actual_size != rec["size"]:
                raise RestoreVerificationError(
                    f"正文大小不符: {rel} 期望 {rec['size']} 实际 {actual_size}")
            if rec.get("sha256") and actual_hash != rec["sha256"]:
                raise RestoreVerificationError(
                    f"正文哈希不符: {rel}")
            if entry.original_name and rec.get("original_name") and \
                    entry.original_name != rec["original_name"]:
                raise RestoreVerificationError(
                    f"正文文件名与 DB 记录不一致: {rel}")

    def _check_counts(self, db_entry: Any, summary: dict[str, Any]) -> None:
        """比对关键表记录数量与备份摘要；不一致 fail-closed。"""
        expected = summary.get("counts")
        if not expected:
            return
        from sqlalchemy import select
        from ..library.orm import BookFileRow, BookRow
        actual: dict[str, int] = {}
        with db_entry.session() as s:
            actual["books"] = len(s.scalars(select(BookRow)).all())
            actual["book_files"] = len(s.scalars(select(BookFileRow)).all())
            actual["book_versions"] = self._count_table(s, "book_versions")
            actual["auth_grants"] = self._count_table(s, "auth_grants")
            actual["mode_state"] = self._count_table(s, "mode_state")
        for key, want in expected.items():
            if actual.get(key) != want:
                raise RestoreVerificationError(
                    f"恢复后记录数量不符: {key} 期望 {want} 实际 {actual.get(key)}"
                )

    def _post_restore_io_check(self, db_entry: Any) -> None:
        """恢复 / 回滚后关键读写自检：探针行写入库 → 新会话读回 → 删除，不留残留。

        探针在独立事务内闭环；任一读写环节失败抛 :class:`SnapshotError` fail-closed，
        不把只读可达误判为读写可用。探针固定主键，finally 兜底清理。
        """
        from ..library.orm import BookRow
        probe_id = "f5-io-probe"
        try:
            with db_entry.session() as s:
                s.add(BookRow(book_id=probe_id, title="F5_IO_PROBE",
                              author="__f5_selfcheck__"))
            with db_entry.session() as s:
                row = s.get(BookRow, probe_id)
                if row is None or row.title != "F5_IO_PROBE":
                    raise RestoreVerificationError("F5 恢复后读写自检：探针读回失败")
            with db_entry.session() as s:
                probe = s.get(BookRow, probe_id)
                if probe is not None:
                    s.delete(probe)
        except SnapshotError:
            raise
        except Exception as exc:
            raise SnapshotError(f"恢复后关键读写自检失败: {exc}") from exc
        finally:
            self._purge_io_probe(db_entry, probe_id)

    @staticmethod
    def _purge_io_probe(db_entry: Any, probe_id: str) -> None:
        """兜底删除探针行；清理自身异常不掩盖原始失败原因。"""
        from ..library.orm import BookRow
        try:
            with db_entry.session() as s:
                probe = s.get(BookRow, probe_id)
                if probe is not None:
                    s.delete(probe)
        except Exception:
            pass

    def _reopen_untouched_current(self, protect_summary: Optional[dict[str, Any]]) -> Any:
        """DB 替换前失败（受控位置文件未变更）后重开当前库并核对切换前身份。

        活动连接可能已被关闭；这里用原 ``db_path`` 新建入口，核对关键表、切换前
        书籍摘要与 Library 逐文件清单，返回重开入口交调用方重绑。核对失败关闭
        入口并抛 :class:`SnapshotError`，由调用方保留保护副本 fail-closed。
        """
        db_path = Path(self._paths.db_path)
        check_db: Any = None
        try:
            # 1. 关键表预检（sqlite3 连接 + 关键表计数）纳入同一异常范围。
            self._open_key_tables(db_path)
            # 2. 新建 SQLAlchemy 入口。
            from ..db.database import Database
            check_db = Database(db_path)
            # 3. 会话查询书籍身份摘要。
            from sqlalchemy import select
            from ..library.orm import BookRow
            with check_db.session() as s:
                books = [
                    {"book_id": b.book_id, "title": b.title, "author": b.author}
                    for b in s.scalars(select(BookRow)).all()
                ]
            # 4. 书籍身份摘要比对（按 book_id 排序，口径为逻辑身份摘要，非 DB 文件字节指纹）。
            if protect_summary is not None:
                books_sorted = sorted(books, key=lambda b: b["book_id"])
                expected_books = sorted(
                    protect_summary["books"], key=lambda b: b["book_id"])
                if books_sorted != expected_books:
                    raise RestoreVerificationError("重开后书籍身份与切换前摘要不一致")
            # 5. Library 逐文件清单核验（相对路径 / 大小 / SHA-256）。
            if protect_summary is not None:
                self._verify_library_inventory(
                    Path(self._paths.library), protect_summary.get("library", {}))
        except (RestoreVerificationError, SnapshotError):
            # 已是明确的快照类错误：关闭已建入口后直接重抛，不重复包装。
            if check_db is not None:
                self._close_entry(check_db)
            raise
        except Exception as exc:
            # sqlite3.Error / SQLAlchemyError / OSError / 其他普通运行异常一律
            # 转换为 SnapshotError 并保留原始异常作为 cause，避免绕过外层
            # except SnapshotError 直接裸抛；已建入口必须关闭。
            self._close_entry(check_db)
            raise SnapshotError(
                f"DB 替换前失败后重开当前库失败，需人工核查: {exc}") from exc
        return check_db

    @staticmethod
    def _close_entry(check_db: Any) -> None:
        """尽力关闭重开入口；关闭自身异常不掩盖原始失败原因。"""
        if check_db is None:
            return
        try:
            check_db.close()
        except Exception:
            pass

    def _library_inventory(self, lib_root: Path) -> dict[str, dict[str, Any]]:
        """扫描资料目录，返回 {相对路径: {size, sha256}} 逐文件清单（跳过符号链接）。"""
        inventory: dict[str, dict[str, Any]] = {}
        if not lib_root.exists():
            return inventory
        for abs_path in sorted(lib_root.rglob("*")):
            if abs_path.is_symlink() or not abs_path.is_file():
                continue
            rel = abs_path.relative_to(lib_root).as_posix()
            inventory[rel] = {
                "size": abs_path.stat().st_size,
                "sha256": self._hash.hash_file(abs_path),
            }
        return inventory

    def _verify_library_inventory(self, target_lib: Path,
                                  expected: dict[str, dict[str, Any]]) -> None:
        """逐文件核对目标 Library：相对路径集合、大小、SHA-256 全量一致。"""
        actual = self._library_inventory(target_lib)
        missing = sorted(set(expected) - set(actual))
        extra = sorted(set(actual) - set(expected))
        if missing or extra:
            raise RestoreVerificationError(
                f"Library 文件清单不一致: 缺 {missing}, 多 {extra}")
        for rel, meta in expected.items():
            file_meta = actual[rel]
            if (file_meta["size"] != meta["size"]
                    or file_meta["sha256"] != meta["sha256"]):
                raise RestoreVerificationError(f"Library 文件校验不符: {rel}")

    def _summary_from_protect(self, protect_dir: Path) -> dict[str, Any]:
        """从保护副本 DB 文件读取切换前身份摘要、记录数量 + Library 逐文件清单。"""
        p_db = protect_dir / "ncm2.db"
        conn = sqlite3.connect(str(p_db))
        try:
            rows = conn.execute(
                "SELECT book_id, title, author FROM books ORDER BY book_id"
            ).fetchall()
            books = [{"book_id": r[0], "title": r[1], "author": r[2]} for r in rows]
            file_count = conn.execute("SELECT count(*) FROM book_files").fetchone()[0]
            counts = {
                "books": len(books),
                "book_files": file_count,
                "book_versions": self._sqlite_count(conn, "book_versions"),
                "auth_grants": self._sqlite_count(conn, "auth_grants"),
                "mode_state": self._sqlite_count(conn, "mode_state"),
            }
            # 软件回滚必须保留的用户资料 / 操作记录表切换前数量，供回滚后核对
            # 不得被抹除或减少。
            preserved = {table: self._sqlite_count(conn, table)
                         for table in PRESERVED_ON_SOFTWARE_ROLLBACK}
        finally:
            conn.close()
        return {"books": books, "book_files": file_count, "counts": counts,
                "preserved": preserved,
                "library": self._library_inventory(protect_dir / "library")}

    @staticmethod
    def _sqlite_count(conn: sqlite3.Connection, table: str) -> int:
        try:
            return int(conn.execute(
                f"SELECT count(*) FROM {table}").fetchone()[0] or 0)
        except sqlite3.Error:
            return 0

    def _rollback_from_protect(self, protect_dir: Path,
                               protect_summary: Optional[dict[str, Any]],
                               *, restore_body: bool = True) -> Any:
        """从保护副本回退 DB（完整批次含 Library）；成功后重开 DB 核对关键表与摘要。

        回退采用**复制**而非移动：保护副本内的 DB 与 Library 文件在回退过程中
        始终保留在保护目录内；任一回退步骤失败，保护目录仍含完整 DB + Library
        供人工处理。仅在 DB、Library 都恢复成功、重开库、关键身份与 Library
        逐文件清单全部核验通过后，才由调用方清理保护副本。返回重开的数据库入口。

        ``restore_body=False``（软件独立回滚）：仅回退 DB，Library 正文保持
        当前用户数据不变，不复制、不核对 Library。
        """
        try:
            self._db.close()
            p_db = protect_dir / "ncm2.db"
            target_db = Path(self._paths.db_path)
            # DB：清掉当前已被替换的库文件（含 WAL/SHM），从保护副本复制回退；
            # 不 os.replace 移动保护 DB，保护目录内 DB 保持完整。
            for suffix in ("", "-wal", "-shm"):
                sidecar = target_db.with_name(target_db.name + suffix)
                if sidecar.exists():
                    sidecar.unlink()
            if p_db.exists():
                shutil.copy2(p_db, target_db)
            # Library：清空目标后从保护副本复制（copytree 为复制，不消耗保护文件）。
            if restore_body:
                p_lib = protect_dir / "library"
                target_lib = Path(self._paths.library)
                if target_lib.exists():
                    shutil.rmtree(target_lib)
                if p_lib.exists():
                    shutil.copytree(p_lib, target_lib, symlinks=False)
        except OSError as exc:
            raise SnapshotError(f"保护副本回退失败，当前数据需人工核查: {exc}") from exc

        # 回退后重新打开核对关键表、身份摘要与 Library 逐文件清单。
        from ..db.database import Database
        check_db = Database(Path(self._paths.db_path))
        try:
            self._open_key_tables(Path(self._paths.db_path))
            from sqlalchemy import select
            from ..library.orm import BookRow
            with check_db.session() as s:
                rows = s.scalars(
                    select(BookRow).order_by(BookRow.book_id)).all()
                books = [
                    {"book_id": b.book_id, "title": b.title, "author": b.author}
                    for b in rows
                ]
            if protect_summary is not None and books != protect_summary["books"]:
                raise RestoreVerificationError(
                    "回退后书籍身份摘要与保护副本不一致")
            # 记录数量核对 + 关键读写自检。
            self._check_counts(check_db, protect_summary or {})
            self._post_restore_io_check(check_db)
            # Library 逐文件核对：相对路径 / 大小 / SHA-256 全量一致，且无多余文件。
            if restore_body and protect_summary is not None:
                self._verify_library_inventory(
                    Path(self._paths.library), protect_summary.get("library", {}))
        except (RestoreVerificationError, sqlite3.Error, OSError) as exc:
            check_db.close()
            raise SnapshotError(
                f"保护副本回退后核对失败，当前数据需人工核查: {exc}") from exc
        return check_db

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

    # 盘符前缀（Windows 驱动器，如 C: / D:）；隔离语义下一律拒绝。
    _DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")
    # POSIX 与 Windows 两类分隔符都作为分段依据。
    _SEG_SPLIT = re.compile(r"[/\\]")

    @classmethod
    def _safe_rel_name(cls, name: str) -> str:
        raw = name
        name = (name or "").strip()
        if not name or "\x00" in name:
            raise RestoreVerificationError("条目名称为空或含 NUL")
        # 绝对路径、UNC（\\server\share）、Windows 根（\）一律拒绝。
        if name.startswith("/") or name.startswith("\\"):
            raise RestoreVerificationError(f"拒绝绝对 / UNC 路径: {raw!r}")
        # 盘符路径（C:/x、C:\x、C:x）一律拒绝。
        if cls._DRIVE_PREFIX.match(name):
            raise RestoreVerificationError(f"拒绝盘符路径: {raw!r}")
        parts = [p for p in cls._SEG_SPLIT.split(name) if p != ""]
        if not parts:
            raise RestoreVerificationError(f"拒绝空路径: {raw!r}")
        for part in parts:
            if part in (".", ".."):
                raise RestoreVerificationError(f"拒绝路径穿越段: {raw!r}")
        return name

    @classmethod
    def _safe_id(cls, name: str) -> str:
        r"""外部标识专用校验：必须是单个文件名组件，不含任何路径层级。

        与允许 ``library/`` 层级的清单条目相对路径 ``_safe_rel_name`` 区分：
        backup_id / source_backup_id / version_id / previous_version_id 一律
        不得含 ``/`` 或 ``\``，拒绝穿越段、盘符、UNC、绝对路径、NUL 与空值。
        """
        raw = name
        name = (name or "").strip()
        if not name or "\x00" in name:
            raise RestoreVerificationError("标识为空或含 NUL")
        if "/" in name or "\\" in name:
            raise RestoreVerificationError(f"标识不得含路径分隔符: {raw!r}")
        if cls._DRIVE_PREFIX.match(name):
            raise RestoreVerificationError(f"拒绝盘符路径: {raw!r}")
        if name in (".", ".."):
            raise RestoreVerificationError(f"拒绝路径标识: {raw!r}")
        return name

    def _safe_rel(self, rel: str) -> str:
        self._safe_rel_name(rel)
        return rel

    def _safe_entry_path(self, unit_dir: Path, rel: str, *,
                         unit_label: str = "备份") -> Path:
        """逐级校验清单条目相对路径的安全路径。

        先经 `_safe_rel` 做相对路径 / 穿越段校验；再从 unit_dir 到最终文件
        逐级遍历每个路径组件，任意中间组件或最终文件为符号链接即拒绝；
        resolve 后最终路径必须位于 unit_dir 解析目录之内。

        说明：Windows junction / reparse point 的识别依赖 OS 层，本 VM 为
        Linux，未做实机验收；Windows 实机行为继续挂账（D-WIN 1C-R1）。
        """
        self._safe_rel(rel)
        parts = [p for p in self._SEG_SPLIT.split(rel) if p != ""]
        cur = unit_dir
        for part in parts:
            cur = cur / part
            if cur.is_symlink():
                raise RestoreVerificationError(
                    f"{unit_label}条目含符号链接组件: {rel!r}")
        unit_resolved = unit_dir.resolve(strict=False)
        final = cur.resolve(strict=False)
        if not final.is_relative_to(unit_resolved):
            raise RestoreVerificationError(f"{unit_label}条目路径逃逸: {rel!r}")
        return final

    def _ensure_root_within_paths_root(self) -> None:
        """校验 Backup / Releases 根目录解析后仍位于 paths.root 解析根内。

        根目录自身被符号链接 / junction / reparse point / 路径重定向带出
        paths.root 时 fail-closed；不能只约束子目录候选。基准为规范化解析后的
        paths.root，而非未解析的 ``Path(paths.root)``。
        """
        for root, label in (
            (self._backup_root, "备份"), (self._release_root, "发布")):
            root_resolved = root.resolve(strict=False)
            if not root_resolved.is_relative_to(self._paths_root):
                raise RestoreVerificationError(
                    f"{label}根目录已被重定向到资料根目录之外: {root!r}")

    def _resolve_within(self, root: Path, name: str, *, root_label: str) -> Path:
        """校验外部标识为安全单组件，并把解析结果约束在指定根目录内。

        入口先复核根目录归属（防根目录被重定向出 paths.root）；再做单组件
        字符串校验；最后对最终 ``resolve`` 结果做根目录归属复核，避免符号
        链接或路径规范化造成根目录逃逸。
        """
        self._ensure_root_within_paths_root()
        self._safe_id(name)
        root_resolved = root.resolve(strict=False)
        candidate = (root / name).resolve(strict=False)
        if not candidate.is_relative_to(root_resolved):
            raise RestoreVerificationError(f"拒绝{root_label}目录逃逸: {name!r}")
        return candidate

    def _backup_dir(self, backup_id: str) -> Path:
        return self._resolve_within(self._backup_root, backup_id, root_label="备份")

    def _release_dir(self, version_id: str) -> Path:
        return self._resolve_within(self._release_root, version_id, root_label="发布")

    def _safe_release_cleanup_dir(self, version_id: str) -> Optional[Path]:
        """失败清理兜底：仅当标识可约束在 Releases 根内时返回安全目录；非法返回 None。"""
        try:
            return self._resolve_within(self._release_root, version_id, root_label="发布")
        except SnapshotError:
            return None

    @staticmethod
    def _verify_unit_identity(manifest: BackupManifest, expected_id: str) -> None:
        """目录标识必须与清单内 backup_id 一致，拒绝借目录别名加载其他单元。"""
        if manifest.backup_id != expected_id:
            raise RestoreVerificationError(
                f"目录标识与清单身份不符: 目录 {expected_id!r} / 清单 {manifest.backup_id!r}")

    def _record_from_manifest(self, manifest: BackupManifest) -> dict[str, Any]:
        return {
            "backup_id": manifest.backup_id,
            "label": manifest.label,
            "created_at": manifest.created_at,
            "app_version": manifest.app_version,
            "schema_version": manifest.schema_version,
            "entries": [e.to_dict() for e in manifest.entries],
            "summary": manifest.summary,
            "snapshot_id": manifest.snapshot_id,
            "unit": manifest.unit,
            "pairing": manifest.pairing,
            "manifest_sha256": manifest.manifest_sha256,
        }

    def _require_audit(self) -> None:
        """危险操作入口前置校验：必须装配可靠审计服务，否则在任何副作用前阻断。

        审计入口缺失（``None``）不允许进入备份 / 恢复 / 发布失败标记 / 发布
        回滚等破坏性操作；不得用内存日志或返回值冒充持久化审计。
        """
        if self._audit is None:
            raise SnapshotError(
                "危险操作要求可靠审计服务：审计入口缺失，阻断副作用")

    def _audit_ready(self, handle: Any) -> None:
        """执行前审计未可靠持久化时 fail-closed，拒绝进入任何破坏性操作。"""
        self._require_audit()
        if handle is None:
            raise SnapshotError("执行前审计意图句柄缺失，拒绝进入破坏性操作")
        if not getattr(handle, "persisted", False):
            raise SnapshotError("执行前审计未可靠持久化，拒绝进入破坏性操作")

    def _begin_audit(self, *, action: str, label: str, ref: str) -> Any:
        self._require_audit()
        try:
            handle = self._audit.begin_intent(
                source="snapshot_backup", action=action, category="F5",
                object_summary={"label": label, "ref": ref},
            )
        except Exception as exc:  # noqa: BLE001 - 审计登记不可用按 fail-closed 收口
            raise SnapshotError(
                f"执行前审计登记失败，阻断副作用: {type(exc).__name__}: {exc}") from exc
        # 库与 journal 均不可靠时返回 persisted=False / 空 intent_id；此时必须
        # 在副作用发生前阻断，不留伪造的已持久化意图。
        if handle is None or not getattr(handle, "persisted", False):
            raise SnapshotError(
                "执行前审计未可靠持久化，拒绝进入破坏性操作")
        return handle

    def _mark_started(self, handle: Any) -> bool:
        self._require_audit()
        if handle is None:
            raise SnapshotError("审计意图句柄缺失，拒绝推进 STARTED")
        if not self._audit.mark_started(handle.intent_id):
            raise SnapshotError("STARTED 未可靠持久化，拒绝进入副作用阶段")
        return True

    def _complete_audit(self, handle: Any, *, success: bool, action: str,
                        ref: str, detail: Any = None, reason: str = "") -> str:
        """闭环执行意图，返回审计落库维度（``recorded`` / ``pending_repair`` / ``missing``）。

        - 成功业务动作：只有 ``RECORDED`` 才视为审计闭环成功；结果事件落库失败
          （``PENDING_REPAIR``）或意图缺失（``MISSING``）时，业务动作虽已落地，
          也不得谎报成功——按 fail-closed 抛出，意图保留待受控核对后幂等补写，
          不自动重复执行副作用。
        - 失败业务动作：闭环本身未可靠落库时不叠加新异常掩盖原始失败原因，
          返回状态交由调用方 / 兜底闭环留痕，待 D6 恢复核对补写。
        """
        self._require_audit()
        if handle is None:
            raise SnapshotError("审计意图句柄缺失，无法闭环审计记录")
        from ..security.result import Outcome
        state = self._audit.complete_intent(
            handle.intent_id,
            Outcome.SUCCESS if success else Outcome.FAILED,
            detail=detail, reason=reason,
        )
        if success and state != _AUDIT_STATE_RECORDED:
            raise SnapshotError(
                f"业务动作已完成但审计未闭环（audit_state={state}），待受控核对后"
                "幂等补写，不自动重复执行副作用")
        return state

    def _intent_exists(self, intent_id: str) -> bool:
        """在当前绑定库只读核对某意图是否仍存在（完整批次整库替换后用于跨库对账）。"""
        if not intent_id or self._db is None:
            return False
        from ..library.orm import AuditIntentRow
        with self._db.session() as s:
            return s.get(AuditIntentRow, intent_id) is not None

    def _reconcile_after_switch(self, handle: Any, action: str, ref: str,
                                restore_body: bool) -> Any:
        """切换后确定闭环用意图句柄。

        软件回滚（``restore_body=False``）未替换 DB，原始意图仍在当前库，直接复用。
        完整灾难恢复整库替换 DB 后，原始意图可能已随快照库回滚而不在重开库；
        此时在重开库补记一条可追溯的闭环意图（引用原始 ``intent_id``），避免
        本次恢复执行意图被静默丢弃。
        """
        if not restore_body:
            return handle
        if self._intent_exists(handle.intent_id):
            return handle
        reconciled = self._begin_audit(action=action, label=ref, ref=ref)
        self._audit_ready(reconciled)
        self._mark_started(reconciled)
        return reconciled

    def _close_failed_audit_loop(self, handle: Any, action: str, ref: str,
                                 reason: str) -> None:
        """重开失败后兜底完成失败审计闭环。

        state==none 时受控位置 DB 文件未变更；活动入口已关闭。这里新建一个
        临时独立入口打开原库，临时复用 ``AuditService`` 既有闭环（D6 机制，
        不绕过持久化判定，也不把内存日志当作持久化成功）：事件落库成功则
        intent 置 FAILED / RECORDED 并落 EXEC_FAILURE；临时库不可用或写入
        失败则不伪造成功，intent 保留 STARTED（或 D6 既有 REPAIR_PENDING）
        待人工核对。临时入口用完即关闭；审计入口恢复为进入前对象，不错绑
        到不可用连接。
        """
        if self._audit is None or handle is None:
            return
        saved_audit_db = self._audit._db
        temp_db: Any = None
        try:
            from ..db.database import Database
            temp_db = Database(Path(self._paths.db_path))
            self._audit._db = temp_db
            # 复用 D6 complete_intent：内部 record_event 成功 → recorded/FAILED；
            # 失败 → repair_pending，不把内存状态当作持久化成功。
            self._complete_audit(handle, success=False, action=action,
                                 ref=ref, reason=reason)
        except Exception:
            # 临时库也不可用：审计无法可靠持久化；不伪造成功，保留 STARTED 与
            # 完整保护副本供人工处理。原始失败原因已由外层 SnapshotError 保留。
            pass
        finally:
            if temp_db is not None:
                self._close_entry(temp_db)
            # 恢复审计入口为进入前对象，不把临时 / 不可用连接留在服务上。
            self._audit._db = saved_audit_db

    def _audit_event(self, *, handle: Any = None, action: str, ref: str,
                     success: bool, detail: Any = None) -> None:
        self._require_audit()
        from ..security.result import Outcome
        intent_id = getattr(handle, "intent_id", "") if handle is not None else ""
        _event_id, persisted = self._audit.record_event(
            "EXEC_SUCCESS" if success else "EXEC_FAILURE",
            action=action, target=ref, result=Outcome.SUCCESS.value if success
            else Outcome.FAILED.value, detail=detail,
            intent_id=intent_id,
        )
        if not persisted:
            raise SnapshotError(
                "审计结果事件未可靠持久化，按 fail-closed 拒绝继续")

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
