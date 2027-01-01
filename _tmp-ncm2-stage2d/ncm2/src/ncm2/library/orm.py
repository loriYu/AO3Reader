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

from datetime import datetime, timezone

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
    # 版本比较展示线索：清洗后正文字数（去空白字符数）、章节数、末章标题原文。
    # 均为入库时只读统计留痕；不据此自动定版，版本选择由人工在待整理页决定。
    chars: Mapped[int] = mapped_column(Integer, default=0)
    chapter_count: Mapped[int] = mapped_column(Integer, default=0)
    last_chapter: Mapped[str] = mapped_column(String(400), default="")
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
    # 版本比较展示线索：清洗后正文字数（去空白）、章节数、末章标题原文。
    chars: Mapped[int] = mapped_column(Integer, default=0)
    chapter_count: Mapped[int] = mapped_column(Integer, default=0)
    last_chapter: Mapped[str] = mapped_column(String(400), default="")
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
    # 覆盖式上传：预检发现远端同名对象，需经 ConfirmService 云端覆盖语境人工确认；
    # 普通新增（远端缺失）为 False，不发覆盖确认凭证。
    is_overwrite: Mapped[bool] = mapped_column(Boolean, default=False)
    # 覆盖确认凭证留痕（ConfirmService 签发）；普通新增上传为空。
    credential_id: Mapped[str] = mapped_column(String(64), default="")
    # 失败 / 超限副本导出到隔离目录的本地路径；未导出为空。
    exported_path: Mapped[str] = mapped_column(Text, default="")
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


# ---- E4 · 凭据 Vault：隔离条目与 plain→encrypted 迁移演练记录 ----

# 凭据条目状态：active 生效；revoked 已吊销；expired 已过期；rotated 被轮换替代。
# revoked / expired / rotated 均为终态，不得被异常重试或自动重新启用。
CRED_STATUS_ACTIVE = "active"
CRED_STATUS_REVOKED = "revoked"
CRED_STATUS_EXPIRED = "expired"
CRED_STATUS_ROTATED = "rotated"

CRED_TERMINAL_STATUSES = frozenset({
    CRED_STATUS_REVOKED,
    CRED_STATUS_EXPIRED,
    CRED_STATUS_ROTATED,
})

# 凭据用途（隔离维度；不参与云端准入判定，准入仍由 PolicyGate / GrantService 负责）。
CRED_PURPOSE_READ = "read"
CRED_PURPOSE_UPLOAD = "upload"
CRED_PURPOSE_SYNC = "sync"
CRED_PURPOSE_DELETE = "delete"


class VaultMetaRow(Base):
    """``vault_meta`` Vault 口令验证材料（单例；E4-R1）。

    只存单向 PBKDF2 派生摘要（salt / it / verifier 三个 base64 字段），不存口令
    明文、不持久化派生密钥。行不存在即表示 Vault 尚未初始化；验证材料缺失 / 损坏
    时解锁 fail-closed，不降级为任意口令可解锁。
    """

    __tablename__ = "vault_meta"

    meta_id: Mapped[str] = mapped_column(String(16), primary_key=True, default="default")
    salt_b64: Mapped[str] = mapped_column(Text, default="")
    iterations: Mapped[int] = mapped_column(Integer, default=0)
    verifier_b64: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(), onupdate=lambda: datetime.now(),
    )


class CredentialEntryRow(Base):
    """``credential_entries`` 受控凭据条目（E4 Vault，隔离库）。

    凭据按后端 + 账户 + 用途隔离，唯一约束防止同名配置互相覆盖。新条目只持久化
    PBKDF2+Fernet 加密后的 ``encrypted_payload``；``plain_payload`` 仅保留给旧版
    plain 条目迁移演练形态，迁移完成后清空，不允许在新条目上写入明文落库。

    边界：本表不缓存解密后的明文；明文只在受控 ``read_secret`` 取用瞬间从密文
    解密返回。条目不连接真实云盘、不使用真实凭据（隔离测试均为专门生成的假凭据）。
    """

    __tablename__ = "credential_entries"
    __table_args__ = (
        # 活跃唯一性由服务层保证（同后端+账户+用途至多一条 active）；唯一约束纳入
        # version_no，使轮换 / 终态历史条目可共存，不被条件唯一约束卡住。
        UniqueConstraint("backend", "account", "purpose", "version_no", name="uq_credential_scope"),
    )

    credential_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    backend: Mapped[str] = mapped_column(String(20), index=True)
    account: Mapped[str] = mapped_column(String(128), index=True)
    purpose: Mapped[str] = mapped_column(String(24), index=True)
    scheme: Mapped[str] = mapped_column(String(20), default="token")
    # 非敏感展示名（账户标识 / 登录名提示）；不存放密钥本身。
    username_hint: Mapped[str] = mapped_column(String(255), default="")
    encrypted_payload: Mapped[str] = mapped_column(Text, default="")
    # 仅旧版 plain 迁移演练遗留；迁移后必须为空。
    plain_payload: Mapped[str] = mapped_column(Text, default="")
    iterations: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(
        String(16), index=True, default=CRED_STATUS_ACTIVE,
    )
    version_no: Mapped[int] = mapped_column(Integer, default=1)
    prev_credential_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(), onupdate=lambda: datetime.now(),
    )


# 迁移演练运行状态：备份完成 → 迁移中 → 中断待恢复 / 完成 / 失败 / 已回滚。
MIGRATION_STATUS_BACKUP = "backup_created"
MIGRATION_STATUS_MIGRATING = "migrating"
MIGRATION_STATUS_INTERRUPTED = "interrupted"
MIGRATION_STATUS_COMPLETED = "completed"
MIGRATION_STATUS_FAILED = "failed"
MIGRATION_STATUS_ROLLED_BACK = "rolled_back"


class ZipPasswordEntryRow(Base):
    """``zip_password_entries`` ZIP 解压密码库（S3-R1 B-2，隔离库）。

  与云盘凭据表 `credential_entries` 隔离：本表只存解压口令，不复用后端/账户/用途
  语义。新条目只持久化 Vault 会话密钥加密后的 ``encrypted_payload``；明文不落库、
  不在行内缓存。条目供用户在导入链路按勾选顺序选用，不代表自动遍历全库。

  边界：本表不缓存解密明文；明文只在受控取用瞬间从密文解密返回。隔离测试只使用
  专门生成的假口令，不使用真实凭据。
  """

    __tablename__ = "zip_password_entries"

    entry_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    encrypted_payload: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(String(255), default="")
    source: Mapped[str] = mapped_column(String(255), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, index=True, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    try_count: Mapped[int] = mapped_column(Integer, default=0)
    success_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(), onupdate=lambda: datetime.now(),
    )


class CredentialMigrationRunRow(Base):
    """``credential_migration_runs`` plain→encrypted 迁移演练留痕（E4，隔离库）。

    每条运行记录备份文件路径、已处理 / 已加密计数与检查点（已迁移条目清单），
    供中断后从检查点恢复、失败回滚与一致性核对；成功 / 失败 / 中断 / 恢复 / 回滚
    均可追溯。
    """

    __tablename__ = "credential_migration_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_kind: Mapped[str] = mapped_column(String(16), default="plain")
    status: Mapped[str] = mapped_column(String(20), index=True, default=MIGRATION_STATUS_BACKUP)
    total: Mapped[int] = mapped_column(Integer, default=0)
    processed: Mapped[int] = mapped_column(Integer, default=0)
    encrypted_count: Mapped[int] = mapped_column(Integer, default=0)
    backup_path: Mapped[str] = mapped_column(Text, default="")
    checkpoint_json: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

# ---- E4 · 远端对象身份可选关联快照（本地清洗不联网；不伪造远端身份）----


# ---- E4-R1.2 · 本地版本 ↔ 远端对象关联快照核验状态（隔离库）----
REMOTE_LINK_UNVERIFIED = "unverified"
REMOTE_LINK_MATCHED = "matched"
REMOTE_LINK_MISMATCH = "mismatch"
REMOTE_LINK_MISSING = "missing"
REMOTE_LINK_READ_FAILED = "read_failed"
REMOTE_LINK_FAILED = "failed"


class RemoteIdentityLinkRow(Base):
    """``remote_identity_links`` 本地版本 ↔ 远端对象身份关联快照（E4，隔离库）。

    可选关联：记录某本地版本身份在某时刻对齐的远端对象身份。``present=False``
    对应无远端身份关联的条目；本地清洗闭环不主动联网读取，历史快照不得当作
    当前事实——重传 / 重新核验远端后必须生成新快照并递增 ``snapshot_version``。
    ``link_state`` 记录本快照的核验结论：``matched`` 为远端身份与本地当前版本
    一致；``mismatch`` / ``missing`` / ``read_failed`` / ``failed`` 为 fail-closed
    结论，旧快照不得被冒充为当前事实。
    """

    __tablename__ = "remote_identity_links"

    link_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    book_id: Mapped[str] = mapped_column(String(32), index=True, default="")
    file_id: Mapped[str] = mapped_column(String(32), index=True, default="")
    version_id: Mapped[str] = mapped_column(String(64), index=True, default="")
    backend: Mapped[str] = mapped_column(String(20), index=True, default="")
    object_key: Mapped[str] = mapped_column(Text, default="")
    fingerprint: Mapped[str] = mapped_column(String(64), default="")
    fingerprint_algorithm: Mapped[str] = mapped_column(String(20), default="")
    size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    etag: Mapped[str] = mapped_column(String(200), default="")
    identity_confidence: Mapped[str] = mapped_column(String(16), default="")
    present: Mapped[bool] = mapped_column(Boolean, default=False)
    link_state: Mapped[str] = mapped_column(String(20), default=REMOTE_LINK_UNVERIFIED)
    snapshot_version: Mapped[int] = mapped_column(Integer, default=1)
    captured_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())

# ---- E4 · A06 clean_sync 本地清洗闭环任务（隔离库；默认本地事务，不自动触发云端写）----

CLEAN_TASK_QUEUED = "queued"
CLEAN_TASK_PREVIEWED = "previewed"
CLEAN_TASK_CLEANING = "cleaning"
CLEAN_TASK_COMPLETED = "completed"
CLEAN_TASK_FAILED = "failed"
CLEAN_TASK_ABORTED = "aborted"
CLEAN_TASK_UNKNOWN = "unknown"

CLEAN_VERIFY_UNVERIFIED = "unverified"
CLEAN_VERIFY_MATCHED = "matched"
CLEAN_VERIFY_MISMATCH = "mismatch"
CLEAN_VERIFY_HASH_UNAVAILABLE = "hash_unavailable"

# 清洗后与原始对象的关系。
CLEAN_REL_CLEANED = "cleaned"
CLEAN_REL_CONFLICT = "conflict"


class CleanTaskRow(Base):
    """``clean_tasks`` 本地清洗闭环任务留痕（E4 A06，隔离库）。

    一行对应一个本地对象的一次清洗尝试。身份不由路径单独判定：幂等键 = 后端本地
    来源 + 原始 SHA-256 + 原始大小 + 规则版本；同身份同规则重复执行不产生新版本 /
    重复写入。清洗默认本地事务，不自动触发云端上传 / 删除 / 覆盖；云端重传 / 备份盘
    写入须单独经 CLOUD_* 授权、确认与审计（本轮隔离 Mock，不接真实传输）。

    硬约束：不覆盖唯一原始对象；不因清洗失败删除原始对象；清洗后大小 / SHA-256 /
    必要身份字段不一致即停止；规则版本变化不得沿用旧预览；多候选冲突不自动选择。
    """

    __tablename__ = "clean_tasks"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_clean_idempotency"),
    )

    task_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), index=True)
    book_id: Mapped[str] = mapped_column(String(32), index=True, default="")
    file_id: Mapped[str] = mapped_column(String(32), default="")
    source_path: Mapped[str] = mapped_column(Text)
    source_sha256: Mapped[str] = mapped_column(String(64), index=True, default="")
    source_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rule_version: Mapped[str] = mapped_column(String(32), default="")
    rule_digest: Mapped[str] = mapped_column(String(64), default="")
    cleaned_sha256: Mapped[str] = mapped_column(String(64), default="")
    cleaned_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    before_snapshot_json: Mapped[str] = mapped_column(Text, default="")
    after_snapshot_json: Mapped[str] = mapped_column(Text, default="")
    relation: Mapped[str] = mapped_column(String(20), default=CLEAN_REL_CLEANED)
    status: Mapped[str] = mapped_column(
        String(20), index=True, default=CLEAN_TASK_QUEUED,
    )
    phase: Mapped[str] = mapped_column(String(20), default="")
    verify_state: Mapped[str] = mapped_column(
        String(20), default=CLEAN_VERIFY_UNVERIFIED,
    )
    conflict_detail: Mapped[str] = mapped_column(Text, default="")
    grant_id: Mapped[str] = mapped_column(String(64), default="")
    intent_id: Mapped[str] = mapped_column(String(64), default="")
    fail_reason: Mapped[str] = mapped_column(Text, default="")
    error_kind: Mapped[str] = mapped_column(String(32), default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(), onupdate=lambda: datetime.now(),
    )


# ---- E4 · A07 body_review 人工复核服务层（隔离库；不接 UI，写回只走隔离 Mock Adapter）----

REVIEW_PENDING = "pending"            # 候选已登记，待人工逐项勾选
REVIEW_CHECKED = "checked"            # 已有勾选，待提交结论
REVIEW_CONFIRMED = "confirmed"        # 人工结论：通过
REVIEW_REJECTED = "rejected"          # 人工结论：不通过
REVIEW_WRITTEN = "written"            # 经隔离 Adapter 写回正本
REVIEW_ARCHIVED = "archived"          # 旧本已记入清单（默认不自动删）

ITEM_PENDING = "pending"
ITEM_APPROVED = "approved"
ITEM_CHANGED = "changed"
ITEM_REJECTED = "rejected"


class ReviewTaskRow(Base):
    """``review_tasks`` 人工复核主记录（E4 A07，隔离库）。

    候选 → 待复核 → 人工逐项勾选 → 复核结论 → 隔离写回 → 旧本清单。结论落库并记录
    操作者 / 时间 / 对象身份 / 前后快照；不自动替用户下结论，不默认自动删除旧本。
    """

    __tablename__ = "review_tasks"

    review_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    book_id: Mapped[str] = mapped_column(String(32), index=True, default="")
    file_id: Mapped[str] = mapped_column(String(32), default="")
    source_sha256: Mapped[str] = mapped_column(String(64), default="")
    source_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    before_snapshot_json: Mapped[str] = mapped_column(Text, default="")
    after_snapshot_json: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), index=True, default=REVIEW_PENDING)
    conclusion: Mapped[str] = mapped_column(String(20), default="")
    actor: Mapped[str] = mapped_column(String(64), default="")
    old_copy_list_json: Mapped[str] = mapped_column(Text, default="[]")
    intent_id: Mapped[str] = mapped_column(String(64), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    written_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(), onupdate=lambda: datetime.now(),
    )


class ReviewItemRow(Base):
    """``review_items`` 复核逐项明细（一对多；逐项勾选可单独追溯）。"""

    __tablename__ = "review_items"

    item_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    review_id: Mapped[str] = mapped_column(String(64), index=True)
    target_ref: Mapped[str] = mapped_column(String(255), default="")
    decision: Mapped[str] = mapped_column(String(20), index=True, default=ITEM_PENDING)
    note: Mapped[str] = mapped_column(Text, default="")
    actor: Mapped[str] = mapped_column(String(64), default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


# ---- 动态广告规则词库（C1 批次，隔离库持久化）----
# 规则类型：keyword=关键词 / 短语（子串包含、忽略大小写）；regex=正则表达式。
AD_RULE_TYPE_KEYWORD = "keyword"
AD_RULE_TYPE_REGEX = "regex"
_AD_RULE_TYPES = frozenset({AD_RULE_TYPE_KEYWORD, AD_RULE_TYPE_REGEX})

# 适用范围（诊断链路当前对全量文本生效；范围字段预留，供后续按位细分）。
AD_RULE_TARGET_ALL = "all"
AD_RULE_TARGET_BODY = "body"
AD_RULE_TARGET_HEAD = "head"
AD_RULE_TARGET_SUMMARY = "summary"
_AD_RULE_TARGETS = frozenset({
    AD_RULE_TARGET_ALL, AD_RULE_TARGET_BODY,
    AD_RULE_TARGET_HEAD, AD_RULE_TARGET_SUMMARY,
})


class AdRuleRow(Base):
    """``ad_rules`` 用户动态广告规则持久化行（C1，隔离库）。

    一行对应一条用户可维护的广告规则。规则只参与只读诊断 / 扫描，不自动改写任何
    已入库资料；新增 / 修改 / 启停 / 删除均落本库，重启后继续有效。

    字段口径：
    - ``rule_type``：keyword（子串忽略大小写包含）或 regex（``search``，忽略大小写）；
    - ``pattern``：关键词文本或正则表达式；
    - ``target``：适用范围，默认 ``all``；
    - ``enabled``：停用规则不进入诊断上下文；
    - ``priority``：稳定排序键（与 NCM1 一致，``(priority, id)`` 次序）；
    - ``source``：规则来源（手动录入 / 导入等）；
    - ``version``：规则版本，每次修改递增；
    - ``feedback``：误判反馈备注（本批只留字段，不接回流闭环）；
    - ``created_at`` / ``updated_at``：创建与最近修改时间（UTC）。
    """

    __tablename__ = "ad_rules"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    rule_type: Mapped[str] = mapped_column(String(16), index=True, default=AD_RULE_TYPE_KEYWORD)
    pattern: Mapped[str] = mapped_column(Text)
    target: Mapped[str] = mapped_column(String(16), default=AD_RULE_TARGET_ALL)
    enabled: Mapped[bool] = mapped_column(Boolean, index=True, default=True)
    priority: Mapped[int] = mapped_column(Integer, default=100)
    source: Mapped[str] = mapped_column(String(32), default="manual")
    version: Mapped[int] = mapped_column(Integer, default=1)
    feedback: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


# ---- C2-C5 广告扫描 / 人工确认清洗留痕状态（隔离库）----
# 扫描阶段只读：不修改原文与数据库正文；只有人工确认后才允许受控写回。
AD_SCAN_PREVIEWED = "previewed"      # 扫描 / 诊断完成，待人工确认
AD_SCAN_REJECTED = "rejected"        # 已取消 / 拒绝，不写入任何清洗结果
AD_SCAN_WRITTEN = "written"          # 已确认清洗并持久化
AD_SCAN_FAILED = "failed"             # 写回尝试失败（未成功，正本未被替换或已还原）
AD_SCAN_RESTORED = "restored"         # 已按备份原件还原


class AdScanRow(Base):
    """``ad_scan_results`` 广告扫描诊断与受控清洗留痕（C2-C5，隔离库）。

    一行对应一本资料在某一规则集版本下的一次扫描 / 确认闭环：

    - 扫描（C2）：只读诊断正文 / 简介疑点，落本留痕；不写正文、不回写简介；
    - 预览（C3）：本留痕的原始摘要、清洗候选、命中片段与规则供差异预览；
    - 确认清洗（C4）：人工确认后受控写回，备份 / 指纹 / 裁决落本留痕；
    - 保护恢复（C5）：原件备份在盘上核验，失败按备份还原；本记状态与备份引用可追溯。

    正文原件不进库（避免长文本在库内冗余膨胀）：原件字节以盘上备份为准，本记只存
    原件 / 清洗后 / 备份的 SHA-256 与大小、备份路径。
    """

    __tablename__ = "ad_scan_results"

    scan_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    book_id: Mapped[str] = mapped_column(String(32), index=True)
    file_id: Mapped[str] = mapped_column(String(32), default="")
    source_path: Mapped[str] = mapped_column(Text, default="")
    rule_set_version: Mapped[str] = mapped_column(String(64), default="")
    rule_digest: Mapped[str] = mapped_column(String(64), index=True, default="")
    status: Mapped[str] = mapped_column(String(16), index=True, default=AD_SCAN_PREVIEWED)

    body_issues_json: Mapped[str] = mapped_column(Text, default="[]")
    summary_diagnosis_json: Mapped[str] = mapped_column(Text, default="{}")
    original_summary: Mapped[str] = mapped_column(Text, default="")
    cleaned_summary: Mapped[str] = mapped_column(Text, default="")
    summary_changed: Mapped[bool] = mapped_column(Boolean, default=False)
    # 扫描时刻的简介 ``updated_at`` 快照：确认时用它做乐观并发核验，不得在确认时
    # 重读当前 ``updated_at`` 冒充预览快照；扫描后简介被其他操作修改即拒绝覆盖。
    summary_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 扫描时刻的 ``body_cleaned`` 快照：恢复原件后按此还原，不得无条件置 True。
    original_body_cleaned: Mapped[bool] = mapped_column(Boolean, default=False)

    original_sha256: Mapped[str] = mapped_column(String(64), default="")
    original_size: Mapped[int] = mapped_column(Integer, default=0)
    cleaned_sha256: Mapped[str] = mapped_column(String(64), default="")
    cleaned_size: Mapped[int] = mapped_column(Integer, default=0)

    removed_lines: Mapped[int] = mapped_column(Integer, default=0)
    spans: Mapped[int] = mapped_column(Integer, default=0)
    dropped_json: Mapped[str] = mapped_column(Text, default="[]")
    decision_json: Mapped[str] = mapped_column(Text, default="{}")

    backup_path: Mapped[str] = mapped_column(Text, default="")
    backup_sha256: Mapped[str] = mapped_column(String(64), default="")
    backup_size: Mapped[int] = mapped_column(Integer, default=0)

    note: Mapped[str] = mapped_column(Text, default="")
    actor: Mapped[str] = mapped_column(String(32), default="")

    scanned_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc),
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    written_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    restored_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
