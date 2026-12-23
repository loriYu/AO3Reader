"""批次 A 只读台账映射（最小子集）。

仅映射本地只读浏览所需的 ``books`` 主表字段，列名与旧版 v0.4.207
``novelcloud/db/models.py`` 的 ``Book`` 保持一致，便于后续 02 专题迁移对齐。

口径：
- 本映射只供 ``library.reader`` 读取；不在此处提供写入 / 更新 / 删除方法；
- 不建立旧版 contents / files / locations 等完整关系映射（归后续专题）；
- 不挂旧版 before_insert / before_update 拼音排序键事件；排序键缺省时由
  reader 回退到原始标题 / 作者列。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..db.base import Base

# 批次 B 操作记录落库状态值（与 models.CHANGE_* 对齐）。
OP_STATUS_OK = "ok"
OP_STATUS_FAILED = "failed"
OP_STATUS_SKIPPED = "skipped"

# 批次 C 归档 / 版本条目种类与核验状态。
ARCHIVE_KIND_INITIAL = "initial"
ARCHIVE_KIND_CHANGED = "changed"
ARCHIVE_KIND_DUPLICATE = "duplicate"

ARCHIVE_STATUS_VERIFIED = "verified"
ARCHIVE_STATUS_PENDING = "pending"
ARCHIVE_STATUS_MISMATCH = "mismatch"
ARCHIVE_STATUS_MISSING = "missing"
ARCHIVE_STATUS_REJECTED = "rejected"

# ---- E2 云端上传任务阶段（隔离库留痕；状态机见 cloud.upload_model）----
UPLOAD_TASK_QUEUED = "queued"                  # 候选入队，待授权 / 前置核验
UPLOAD_TASK_PREVIEWED = "previewed"            # 本地快照已固化，待二次确认
UPLOAD_TASK_AUTHORIZED = "authorized"          # 授权已签发并核验通过
UPLOAD_TASK_UPLOADING = "uploading"            # 分块 / 流式上传中（带检查点）
UPLOAD_TASK_VERIFYING = "verifying"            # 远端元数据 / 指纹核验中
UPLOAD_TASK_COMPLETED = "completed"             # 上传 + 完整性核验通过
UPLOAD_TASK_FAILED = "failed"                  # 可恢复失败（可重试 / 待核验）
UPLOAD_TASK_ABORTED = "aborted"                # 拒绝 / 取消 / 冲突 / 不确定，停止待核验
UPLOAD_TASK_UNKNOWN = "unknown"                # 崩溃后不确定，重启先远端核验再定

# 完整性核验结论。
UPLOAD_VERIFY_UNVERIFIED = "unverified"
UPLOAD_VERIFY_MATCHED = "matched"              # 远端指纹与本地 SHA-256 一致
UPLOAD_VERIFY_HASH_UNAVAILABLE = "hash_unavailable"  # 远端无可用哈希，无法内容级验证
UPLOAD_VERIFY_MISMATCH = "mismatch"             # 指纹 / 大小矛盾

# ---- E3 云端删除任务阶段（隔离库留痕；状态机见 cloud.delete_model）----
DELETE_TASK_QUEUED = "queued"                  # 候选入队，待远端现状核验
DELETE_TASK_PREVIEWED = "previewed"            # 预览快照已固化，待授权 / 二次确认
DELETE_TASK_AUTHORIZED = "authorized"         # 授权签发 + 一次性确认凭证已签发
DELETE_TASK_DELETING = "deleting"              # 删除传输调用中（带检查点）
DELETE_TASK_VERIFYING = "verifying"            # 删除后远端复核中
DELETE_TASK_COMPLETED = "completed"            # 远端复核确认对象已不存在
DELETE_TASK_FAILED = "failed"                  # 可恢复失败 / 待核验（不自动重复删）
DELETE_TASK_ABORTED = "aborted"                # 拒绝 / 取消 / 身份冲突 / 不确定，停止
DELETE_TASK_UNKNOWN = "unknown"                # 崩溃后不确定，重启先远端核验再定

# 删除后远端复核结论。
DELETE_VERIFY_UNVERIFIED = "unverified"
DELETE_VERIFY_GONE = "gone"                    # 复核确认对象已不存在
DELETE_VERIFY_PRESENT = "present"              # 复核对象仍存在，删除未完成
DELETE_VERIFY_UNCERTAIN = "uncertain"          # 复核读取失败 / 身份不确定，待核验


class BookRow(Base):
    """books 主表只读映射（批次 A 子集）。"""

    __tablename__ = "books"

    book_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    title: Mapped[str] = mapped_column(String(255), default="")
    author: Mapped[str] = mapped_column(String(255), default="")
    sort_title: Mapped[str] = mapped_column(String(512), default="", index=True)
    sort_author: Mapped[str] = mapped_column(String(512), default="", index=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[str] = mapped_column(Text, default="")
    series: Mapped[str] = mapped_column(String(255), default="")
    completion: Mapped[str] = mapped_column(String(20), default="未知")
    rating: Mapped[int] = mapped_column(Integer, default=0, index=True)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    needs_confirm: Mapped[bool] = mapped_column(Boolean, default=False)
    source_platform: Mapped[str] = mapped_column(String(40), default="")
    body_cleaned: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    title_flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    author_pending: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class MetadataOpRecord(Base):
    """本地元数据整理操作记录（批次 B4）。

    与 ``books`` 的写回在同一事务内落库，保证记录与真实结果一致；
    ``before_json`` 为整行快照，供受控撤销比对。仅在隔离库建表。
    """

    __tablename__ = "metadata_op_records"

    op_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    op_type: Mapped[str] = mapped_column(String(32), index=True)
    book_id: Mapped[str] = mapped_column(String(32), index=True)
    title: Mapped[str] = mapped_column(String(255), default="")
    field_changes: Mapped[str] = mapped_column(Text, default="")
    before_json: Mapped[str] = mapped_column(Text, default="")
    after_json: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), index=True, default=OP_STATUS_OK)
    reason: Mapped[str] = mapped_column(Text, default="")
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    expected_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    undone_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())


class BookFileRow(Base):
    """批次 C：资料文件身份与当前文件指纹。

    只记录隔离 Library 内源文件的身份与内容指纹；一致性判定只认 SHA256
    原始字节，不凭文件名、扩展名或 mtime。
    """

    __tablename__ = "book_files"
    __table_args__ = (UniqueConstraint("book_id", "source_path", name="uq_book_file_path"),)

    file_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    book_id: Mapped[str] = mapped_column(String(32), index=True)
    source_path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size: Mapped[int] = mapped_column(Integer, default=0)
    original_name: Mapped[str] = mapped_column(String(400), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())


class ArchiveEntryRow(Base):
    """批次 C：归档副本身份与版本留痕。

    每条记录对应一次归档动作；``duplicate`` 复用既有已核验副本，不新建副本。
    版本关联经 ``parent_entry_id`` 指向上一版本条目，历史版本可沿链追溯。
    """

    __tablename__ = "book_archive_entries"

    entry_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    book_id: Mapped[str] = mapped_column(String(32), index=True)
    file_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    version_id: Mapped[str] = mapped_column(String(64), index=True)
    version_no: Mapped[int] = mapped_column(Integer, default=1)
    archive_path: Mapped[str] = mapped_column(Text, default="")
    source_sha256: Mapped[str] = mapped_column(String(64), default="", index=True)
    archive_sha256: Mapped[str] = mapped_column(String(64), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    kind: Mapped[str] = mapped_column(String(20), index=True)
    status: Mapped[str] = mapped_column(String(20), index=True)
    parent_entry_id: Mapped[str] = mapped_column(String(64), default="")
    task_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())


# ---- 批次 D · D3：受控例外授权记录（设计稿 §5.2 / §5.3）----

# 授权侧状态机（设计稿 §4.3，不含 EXECUTED）。任务执行结果 SUCCESS / FAILED /
# UNCERTAIN 记于任务结果表，不回写本字段、不产生授权侧成功态。
GRANT_STATUS_REQUESTED = "requested"
GRANT_STATUS_PENDING_CONFIRM = "pending_confirm"
GRANT_STATUS_ISSUED = "issued"
GRANT_STATUS_CONSUMED = "consumed"
GRANT_STATUS_REJECTED = "rejected"
GRANT_STATUS_REVOKED = "revoked"
GRANT_STATUS_EXPIRED = "expired"
GRANT_STATUS_MISMATCH = "mismatch"

# 一次性授权：max_uses=1，副作用前原子占用，CONSUMED 永久终态。
GRANT_LIFECYCLE_ONCE = "once"

# 终态：不可被静默改写，非法转换拒绝。
GRANT_TERMINAL_STATUSES = frozenset({
    GRANT_STATUS_CONSUMED,
    GRANT_STATUS_REJECTED,
    GRANT_STATUS_REVOKED,
    GRANT_STATUS_EXPIRED,
    GRANT_STATUS_MISMATCH,
})


class AuthGrantRow(Base):
    """``auth_grants`` 授权记录主表（D3 持久化，隔离库）。

    授权记录是"授权意图与范围"的留痕与核验依据；当场执行许可（``Permit``）仍由
    签发器在执行前核验通过后签发，授权记录不替代许可凭证（设计稿 §5.5）。
    """

    __tablename__ = "auth_grants"

    grant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    mode_snapshot: Mapped[str] = mapped_column(String(16), default="")
    category: Mapped[str] = mapped_column(String(16), default="")
    action: Mapped[str] = mapped_column(String(32), default="")
    scope_kind: Mapped[str] = mapped_column(String(16), default="")
    source: Mapped[str] = mapped_column(String(16), default="")
    lifecycle: Mapped[str] = mapped_column(String(16), default=GRANT_LIFECYCLE_ONCE)
    target_drive: Mapped[str] = mapped_column(String(32), default="")
    target_path: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), index=True, default=GRANT_STATUS_REQUESTED)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    max_uses: Mapped[int] = mapped_column(Integer, default=1)
    uses_remaining: Mapped[int] = mapped_column(Integer, default=1)
    preview_digest: Mapped[str] = mapped_column(String(64), default="")
    param_digest: Mapped[str] = mapped_column(String(64), default="")
    snapshot_json: Mapped[str] = mapped_column(Text, default="")
    issuer_ref: Mapped[str] = mapped_column(String(64), default="")
    integrity_tag: Mapped[str] = mapped_column(String(64), default="")
    reject_reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())


class AuthGrantObjectRow(Base):
    """``auth_grant_objects`` 授权绑定对象明细（一对多，D3）。

    ``SINGLE / SELECTED`` 必须有非空明细行；``ALL`` 不展开明细（仅 HOME 常规批量，
    OFFICE 例外禁止 ALL）。明细集合与任务参数对象集合在签发前与执行前逐一对齐。
    """

    __tablename__ = "auth_grant_objects"

    row_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    grant_id: Mapped[str] = mapped_column(String(64), index=True)
    book_id: Mapped[str] = mapped_column(String(32), index=True)
    file_id: Mapped[str] = mapped_column(String(32), default="")
    object_hash: Mapped[str] = mapped_column(String(64), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    version_snapshot: Mapped[str] = mapped_column(String(64), default="")
    matched: Mapped[bool] = mapped_column(Boolean, default=True)


class SecurityAuditEventRow(Base):
    """``security_audit_events`` 安全审计 / 拦截事件表（D3 仅建表结构）。

    按设计稿 §5.4 落表；**写入、脱敏、受控审计视图归 D6**（``audit_service``），
    本批不提供任何审计事件写入路径。敏感凭据不得进入本表任何字段。
    """

    __tablename__ = "security_audit_events"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(32), index=True, default="")
    mode: Mapped[str] = mapped_column(String(16), default="")
    actor: Mapped[str] = mapped_column(String(64), default="")
    grant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    subject: Mapped[str] = mapped_column(String(64), default="")
    category: Mapped[str] = mapped_column(String(16), default="")
    action: Mapped[str] = mapped_column(String(32), default="")
    target: Mapped[str] = mapped_column(Text, default="")
    scope_ref: Mapped[str] = mapped_column(Text, default="")
    snapshot_digest: Mapped[str] = mapped_column(String(64), default="")
    result: Mapped[str] = mapped_column(String(16), default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    detail_json: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, index=True, default=lambda: datetime.now())


# ---- 批次 D · D6：审计执行意图 / outbox 持久化记录 ----

# 意图记录生命周期（状态字段承接"执行中 / 待补写"，不新增审计事件类型）。
# STATED：执行意图已可靠持久化，副作用尚未启动；
# STARTED：已取得本次动作启动资格（不等于物理副作用落地，见 R4-3）；
# RECORDED：结果审计已落库，闭环；
# REPAIR_PENDING：结果回写失败，持久层保留待补写记录（不依赖内存标记）；
# UNCERTAIN：无法确认副作用是否落地，转安全核查，不自动重跑。
AUDIT_INTENT_STATED = "stated"
AUDIT_INTENT_STARTED = "started"
AUDIT_INTENT_RECORDED = "recorded"
AUDIT_INTENT_REPAIR_PENDING = "repair_pending"
AUDIT_INTENT_UNCERTAIN = "uncertain"

# 审计落库维度（与业务结果四态独立记账，互不改写；R4 §3.3）。
AUDIT_STATE_RECORDED = "recorded"
AUDIT_STATE_MISSING = "missing"
AUDIT_STATE_PENDING_REPAIR = "pending_repair"

# 执行前审计可靠持久化来源（R4-1 三档等效关系）。
AUDIT_MEDIUM_DB = "db"
AUDIT_MEDIUM_JOURNAL = "journal"
AUDIT_MEDIUM_UNAVAILABLE = "unavailable"


class AuditIntentRow(Base):
    """``audit_intents`` 执行意图 / outbox 记录（D6 审计补写恢复来源）。

    副作用启动前先落一条可靠持久化意图记录，承载任务、授权、动作、对象摘要、
    预览摘要、模式与版本快照等补写 / 受控核对要素；业务结果回写失败时记录
    仍保留在持久层（``REPAIR_PENDING``），进程退出后不丢失，重启扫描后按
    任务 / 对象 / 实际副作用痕迹受控核对、幂等补写，补写不重执行业务副作用。

    本记录的 ``outcome``（业务结果）与 ``audit_state``（审计落库维度）为两个
    独立维度，分别记录、分别断言，不得互相改写。
    """

    __tablename__ = "audit_intents"

    intent_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    grant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(16), default="")
    action: Mapped[str] = mapped_column(String(32), default="")
    category: Mapped[str] = mapped_column(String(16), default="")
    mode_snapshot: Mapped[str] = mapped_column(String(16), default="")
    mode_version: Mapped[str] = mapped_column(String(16), default="")
    object_summary: Mapped[str] = mapped_column(Text, default="")
    preview_digest: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(20), index=True, default=AUDIT_INTENT_STATED)
    outcome: Mapped[str] = mapped_column(String(16), default="")
    audit_state: Mapped[str] = mapped_column(String(16), index=True, default=AUDIT_STATE_MISSING)
    event_id: Mapped[str] = mapped_column(String(64), default="")
    medium: Mapped[str] = mapped_column(String(16), default="")
    detail_json: Mapped[str] = mapped_column(Text, default="")
    recovery_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, index=True, default=lambda: datetime.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())


# ---- 批次 D · D6-C：高风险动作一次性确认凭证 ----

CONFIRM_STATUS_ISSUED = "issued"
CONFIRM_STATUS_CONSUMED = "consumed"


class ConfirmCredentialRow(Base):
    """``confirm_credentials`` 高风险动作一次性确认凭证（D6-C，隔离库）。

    确认凭证绑定本次确认的具体任务 / 授权 / 操作类型 / 范围 / 对象集合摘要 /
    预览摘要 / 目标，一次性使用；核验与占用在受控存储内条件更新原子完成，并发
    重复提交最多一个取得执行资格。凭证不替代执行层当场授权核验，两者分别记账、
    分别核验（R4 §5.3）。
    """

    __tablename__ = "confirm_credentials"

    credential_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    grant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(32), default="")
    scope_kind: Mapped[str] = mapped_column(String(16), default="")
    target_drive: Mapped[str] = mapped_column(String(32), default="")
    target_path: Mapped[str] = mapped_column(Text, default="")
    object_digest: Mapped[str] = mapped_column(String(64), default="")
    preview_digest: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(16), index=True, default=CONFIRM_STATUS_ISSUED)
    uses_remaining: Mapped[int] = mapped_column(Integer, default=1)
    issuer_ref: Mapped[str] = mapped_column(String(64), default="")
    integrity_tag: Mapped[str] = mapped_column(String(64), default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())


# ---- 批次 B · IN-next-A：查重候选记录与人工免查重对 ----

# 候选记录状态：待人工对照 → 人工确认同书 / 不同书。
# 本批只登记候选与对照线索，不自动合并、不自动删除、不覆盖既有资料。
CANDIDATE_STATUS_PENDING = "pending"
CANDIDATE_STATUS_SAME = "confirmed_same"
CANDIDATE_STATUS_DIFFERENT = "confirmed_different"

# 免查重对状态：生效中 / 已撤销。
DISTINCT_STATUS_ACTIVE = "active"
DISTINCT_STATUS_REVOKED = "revoked"


class CandidateRow(Base):
    """``candidates`` 查重候选记录（IN-next-A，隔离库）。

    一条记录对应「新入库主体 ↔ 既有台账书」一次候选命中：保留命中的既有
    ``existing_book_id``、归一标题/作者快照、判定依据（哈希 / 题名作者 / 题名）、
    原因、内容指纹与时间。候选状态流转只经人工对照确认；本批不据此自动合并。
    """

    __tablename__ = "candidates"
    __table_args__ = (
        UniqueConstraint("new_book_id", "existing_book_id", name="uq_candidate_pair"),
    )

    candidate_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    new_book_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("books.book_id"), index=True,
    )
    existing_book_id: Mapped[str] = mapped_column(String(32), index=True)
    title_norm: Mapped[str] = mapped_column(String(512), default="")
    author_norm: Mapped[str] = mapped_column(String(512), default="")
    match_basis: Mapped[str] = mapped_column(String(32), index=True, default="")
    status: Mapped[str] = mapped_column(
        String(20), index=True, default=CANDIDATE_STATUS_PENDING,
    )
    reason: Mapped[str] = mapped_column(Text, default="")
    sha256: Mapped[str] = mapped_column(String(64), default="", index=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolved_by: Mapped[str] = mapped_column(String(64), default="")
    note: Mapped[str] = mapped_column(Text, default="")


class DistinctPairRow(Base):
    """``book_distinct_pairs`` 人工登记的「不同书」免查重对（IN-next-A，隔离库）。

    人工在候选对照中确认两本既有书为不同书后登记排除对；后续查重尊重该排除
    关系，不再把这两本互相列为候选。``book_a`` / ``book_b`` 由应用层按 id 排序
    后落库，唯一约束作用于无序对。撤销只置 ``revoked``，不物理删除留痕。
    """

    __tablename__ = "book_distinct_pairs"
    __table_args__ = (
        UniqueConstraint("book_a", "book_b", name="uq_distinct_pair"),
    )

    pair_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    book_a: Mapped[str] = mapped_column(
        String(32), ForeignKey("books.book_id"), index=True,
    )
    book_b: Mapped[str] = mapped_column(
        String(32), ForeignKey("books.book_id"), index=True,
    )
    status: Mapped[str] = mapped_column(
        String(20), index=True, default=DISTINCT_STATUS_ACTIVE,
    )
    reason: Mapped[str] = mapped_column(Text, default="")
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


# ---- 批次 C-1：本地最小版本留痕与同版识别（入库侧，隔离库）----

# 版本状态：当前有效版本 / 历史版本。同一本书至多一条 current；历史版本不物理删除。
VERSION_STATUS_CURRENT = "current"
VERSION_STATUS_HISTORICAL = "historical"

# 版本关系（与既有版本 / 来源路径的关系）：
# initial            首次入库版本；
# same_content_other_path 不同路径、内容哈希相同（同书多来源，不重复造内容实体）；
# same_path_changed  同一路径、内容发生变化（新版本，旧版本转历史）；
# uncertain          身份尚待确认，版本关系留待人工，不武断切换当前版本。
REL_INITIAL = "initial"
REL_OTHER_PATH = "same_content_other_path"
REL_CHANGED = "same_path_changed"
REL_UNCERTAIN = "uncertain"


class BookVersionRow(Base):
    """``book_versions`` 入库侧版本身份留痕（C-1，隔离库）。

    一行对应某本书一次观测到的内容版本：记录 SHA256、大小、来源路径、观测时间、
    当前 / 历史状态、与既有版本的关系及判定依据。同书同内容（哈希 + 大小一致）
    不重复建行；旧版本只置 ``historical``，不物理删除、不被新版本覆盖内容。
    """

    __tablename__ = "book_versions"
    __table_args__ = (
        # 同书同内容版本唯一：同版跳过，不重复制造内容版本记录。
        UniqueConstraint("book_id", "sha256", "size", name="uq_version_content"),
    )

    version_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    book_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("books.book_id"), index=True,
    )
    source_path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(
        String(20), index=True, default=VERSION_STATUS_CURRENT,
    )
    relation: Mapped[str] = mapped_column(String(32), index=True, default=REL_INITIAL)
    basis: Mapped[str] = mapped_column(Text, default="")
    parent_version_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    original_name: Mapped[str] = mapped_column(String(400), default="")
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())


class ModeStateRow(Base):
    """``mode_state`` 当前权威运行模式状态单行记录（D7 批次 D · D-1，隔离库）。

    生产上下文的唯一本地权威来源：模式 / 授权等级 / 模式代际由本表承载，
    启动时从此恢复；缺失 / 损坏 / 不可读时上层按保守拒绝处理，不回落
    office/rw、home/rw 等宽松默认值。仅单行（主键固定 ``current``）。

    边界：本表只承载本地单进程权威状态；跨进程 / 跨机器分布式并发定序不在本轮。
    """

    __tablename__ = "mode_state"

    key: Mapped[str] = mapped_column(String(16), primary_key=True)
    mode: Mapped[str] = mapped_column(String(16), default="")
    authorization: Mapped[str] = mapped_column(String(8), default="")
    mode_version: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())


class UploadTaskRow(Base):
    """``upload_tasks`` 云端上传 / 补缺任务留痕（D7 批次 E2，隔离库）。

    一行对应一个本地对象向某一后端目标路径的一次上传尝试。身份不由路径单独
    判定：幂等键 = 后端 + 规范化目标路径 + 本地 SHA-256 + 本地大小；路径相同但
    身份不同不视为同一任务。

    边界：本表只承载任务阶段、检查点与核验结论；本轮全部经隔离 mock 传输，
    不连真实云盘、不持真实凭据。崩溃 / 中断后不确定任务停留 ``unknown``，
    重启先远端核验现状再决定，不盲目重放或覆盖远端对象。
    """

    __tablename__ = "upload_tasks"
    __table_args__ = (
        # 幂等键唯一：重复提交同身份对象不新建任务。
        UniqueConstraint("idempotency_key", name="uq_upload_idempotency"),
    )

    task_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), index=True)
    backend: Mapped[str] = mapped_column(String(20), index=True)
    target_path: Mapped[str] = mapped_column(Text)
    source_path: Mapped[str] = mapped_column(Text, default="")
    book_id: Mapped[str] = mapped_column(String(32), index=True, default="")
    file_id: Mapped[str] = mapped_column(String(32), default="")
    local_sha256: Mapped[str] = mapped_column(String(64), index=True, default="")
    # None 表示大小未知（与远端元数据口径一致）；0 是合法零字节大小，不得压成未知。
    local_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    version_snapshot: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(20), index=True, default=UPLOAD_TASK_QUEUED)
    phase: Mapped[str] = mapped_column(String(20), default="")
    checkpoint_bytes: Mapped[int] = mapped_column(Integer, default=0)
    remote_etag: Mapped[str] = mapped_column(String(200), default="")
    remote_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    remote_fingerprint: Mapped[str] = mapped_column(String(64), default="")
    fingerprint_algorithm: Mapped[str] = mapped_column(String(20), default="")
    verify_state: Mapped[str] = mapped_column(
        String(20), default=UPLOAD_VERIFY_UNVERIFIED,
    )
    grant_id: Mapped[str] = mapped_column(String(64), default="")
    intent_id: Mapped[str] = mapped_column(String(64), default="")
    fail_reason: Mapped[str] = mapped_column(Text, default="")
    error_kind: Mapped[str] = mapped_column(String(32), default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(), onupdate=lambda: datetime.now(),
    )


class DeleteTaskRow(Base):
    """``delete_tasks`` 云端删除任务留痕（D7 批次 E3，隔离库）。

    一行对应一次对某后端远端对象的明确选定删除尝试。身份不由路径单独判定：
    幂等键 = 后端 + 规范化远端键 + 远端身份指纹（哈希 / 大小 / 版本快照）；路径相同
    身份不同不视为同一任务。

    边界：本表只承载删除任务阶段、检查点与复核结论；本轮全部经隔离 mock 传输，
    不连真实云盘、不持真实凭据。删除回执成功不等于已核实：崩溃 / 中断 / 结果不确定
    任务停留 ``unknown`` / ``failed``，重启先远端核验现状再决定，不自动重复删除。
    """

    __tablename__ = "delete_tasks"
    __table_args__ = (
        # 幂等键唯一：重复提交同身份对象不新建删除任务。
        UniqueConstraint("idempotency_key", name="uq_delete_idempotency"),
    )

    task_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), index=True)
    backend: Mapped[str] = mapped_column(String(20), index=True)
    target_key: Mapped[str] = mapped_column(Text)
    book_id: Mapped[str] = mapped_column(String(32), index=True, default="")
    file_id: Mapped[str] = mapped_column(String(32), default="")
    remote_fingerprint: Mapped[str] = mapped_column(String(64), default="")
    fingerprint_algorithm: Mapped[str] = mapped_column(String(20), default="")
    # None 表示大小未知（与远端元数据口径一致）；0 是合法零字节大小，不得压成未知。
    remote_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    etag: Mapped[str] = mapped_column(String(200), default="")
    version_snapshot: Mapped[str] = mapped_column(String(64), default="")
    scope: Mapped[str] = mapped_column(String(16), default="")
    object_count: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(
        String(20), index=True, default=DELETE_TASK_QUEUED,
    )
    phase: Mapped[str] = mapped_column(String(20), default="")
    verify_state: Mapped[str] = mapped_column(
        String(20), default=DELETE_VERIFY_UNVERIFIED,
    )
    grant_id: Mapped[str] = mapped_column(String(64), default="")
    credential_id: Mapped[str] = mapped_column(String(64), default="")
    intent_id: Mapped[str] = mapped_column(String(64), default="")
    preview_digest: Mapped[str] = mapped_column(String(64), default="")
    fail_reason: Mapped[str] = mapped_column(Text, default="")
    error_kind: Mapped[str] = mapped_column(String(32), default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(), onupdate=lambda: datetime.now(),
    )

