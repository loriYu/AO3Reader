"""只读展示记录（数据层对外传输对象）。

本模块不依赖 Qt，纯数据结构；字段子集对齐旧版 v0.4.207 ``books`` 表
（``novelcloud/db/models.py`` 的 ``Book``），仅取批次 A 本地只读浏览所需字段。

口径：
- 这些对象只用于把隔离库读取到的台账信息交给 UI 展示；不提供任何写回方法；
- 不关联旧版回收站 / 归档 / 云端位置等写操作或后续专题字段；
- 字段含义以旧版源码注释为准，未纳入的字段不在这里凭空补全。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


# 完结状态枚举（对齐旧版 constants.py：FINISHED / UNFINISHED / UNKNOWN）。
COMPLETION_FINISHED = "已完结"
COMPLETION_UNFINISHED = "未完结"
COMPLETION_UNKNOWN = "未知"
COMPLETION_VALUES: tuple[str, ...] = (
    COMPLETION_FINISHED,
    COMPLETION_UNFINISHED,
    COMPLETION_UNKNOWN,
)

# 分级打星取值（对齐旧版 models.py Book.rating 注释）：
# 0=未评/待铺底，1=待删候选，2=普通，3=重点。
RATING_UNRATED = 0
RATING_CANDIDATE = 1
RATING_NORMAL = 2
RATING_FOCUS = 3
RATING_VALUES: tuple[int, ...] = (
    RATING_UNRATED,
    RATING_CANDIDATE,
    RATING_NORMAL,
    RATING_FOCUS,
)
RATING_LABELS: dict[int, str] = {
    RATING_UNRATED: "未评",
    RATING_CANDIDATE: "待删候选",
    RATING_NORMAL: "普通",
    RATING_FOCUS: "重点",
}


# 资料列表 13 个展示字段（对齐 NCM 1.0 LibraryPage 列顺序，顺序不可随意调换）。
# key 为内部字段名，label 为表头文案，kind 标注取值类型（文本 / 数值 / 状态 / 星级）。
LIBRARY_COLUMNS: tuple[dict[str, str], ...] = (
    {"key": "title", "label": "名称", "kind": "text"},
    {"key": "author", "label": "来源", "kind": "text"},
    {"key": "completion", "label": "完成状态", "kind": "choice"},
    {"key": "tag", "label": "分类", "kind": "text"},
    {"key": "chars", "label": "字符数", "kind": "number"},
    {"key": "size", "label": "文件大小", "kind": "number"},
    {"key": "seq", "label": "版本", "kind": "number"},
    {"key": "chapters", "label": "条目数", "kind": "number"},
    {"key": "sync_status", "label": "同步状态", "kind": "choice"},
    {"key": "created_at", "label": "导入日期", "kind": "date"},
    {"key": "file_format", "label": "格式", "kind": "text"},
    {"key": "rating", "label": "星级", "kind": "choice"},
    {"key": "body_cleaned", "label": "已清理", "kind": "choice"},
)


@dataclass(frozen=True)
class BookSummary:
    """列表行：资料列表所需的只读字段。

    D8-2 补齐 NCM 1.0 十三列展示线索；聚合列（字符数 / 大小 / 条目数 / 版本 /
    格式 / 同步状态）由既有版本 / 文件留痕派生，缺来源时以空 / 未知呈现，不伪造
    看似真实的业务默认值。
    """

    book_id: str
    title: str
    author: str
    series: str
    completion: str
    rating: int
    source_platform: str
    body_cleaned: bool
    confirmed: bool
    needs_confirm: bool
    title_flagged: bool
    author_pending: bool
    tags: str
    created_at: datetime | None
    updated_at: datetime | None
    # D8-2 派生展示字段（缺省安全值，不代表真实业务值）。
    tag_text: str = ""
    chars: int = 0
    size: int = 0
    seq: int = 0
    chapters: int = 0
    sync_status: str = "未知"
    file_format: str = ""


@dataclass(frozen=True)
class BookDetail:
    """详情页：在列表字段之外补充只读汇总信息。"""

    summary: str
    sort_title: str
    sort_author: str
    base: BookSummary

    @property
    def book_id(self) -> str:
        return self.base.book_id

    @property
    def title(self) -> str:
        return self.base.title


@dataclass(frozen=True)
class BookPreview:
    """详情页正文只读预览结果：只读取本地当前版本文件的首尾样例，不写库、不动文件。

    ``ok`` 仅表示本地样例是否成功读出；``reliable`` 反映解码可信度，两者分开表达。
    """

    ok: bool
    book_id: str
    path: str
    encoding: str
    size: int
    head: str
    tail: str
    note: str
    reliable: bool


@dataclass(frozen=True)
class TaskView:
    """任务中心只读行：由 M6 ``TaskRepository`` 记录映射，供 UI 展示。"""

    task_id: str
    name: str
    task_type: str
    status: str
    source: str
    priority: int
    stage: str
    progress_done: int
    progress_total: int
    message: str
    error_code: str
    error_message: str
    result_summary: str
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    attempts: int = 0


@dataclass(frozen=True)
class LibraryStatistics:
    """列表页基本统计：总数与各筛选维度计数。"""

    total: int
    by_completion: dict[str, int] = field(default_factory=dict)
    by_rating: dict[int, int] = field(default_factory=dict)
    by_platform: dict[str, int] = field(default_factory=dict)


# ---- 批次 B：整理预览 / 写回 / 操作记录 ----

# 操作类型：单条编辑、批量改完结、批量改分级、批量加 / 移除标签、撤销。
OP_EDIT_SINGLE = "edit_single"
OP_BATCH_COMPLETION = "batch_completion"
OP_BATCH_RATING = "batch_rating"
OP_BATCH_TAGS = "batch_tags"
OP_UNDO = "undo"
# A26-R3：历史标题标签受控回填（标签置简介首行，原简介保留）。
OP_TAG_RECOVERY = "tag_recovery"
# C2-C5：广告清洗受控写回（正文 / 简介经人工确认后受控落库）。
OP_AD_CLEAN = "ad_clean"
# B2-b/2：识别命名建议受控批量写回（书名 / 作者经人工勾选后落库）。
OP_IDENTIFY_BATCH = "identify_batch"
# B2-b/2：简介重提取受控回填（经广告残留判定与人工勾选后落库）。
OP_SUMMARY_REEXTRACT = "summary_reextract"

# 单条变更在预览 / 执行后的状态。
CHANGE_OK = "ok"
CHANGE_INVALID = "invalid"
CHANGE_NOT_FOUND = "not_found"
CHANGE_CONFLICT = "conflict"
CHANGE_SKIPPED = "skipped"


@dataclass(frozen=True)
class FieldChange:
    """单个字段的修改前后取值（展示用；标签以文本回填比较）。"""

    field: str
    before: Any
    after: Any

    @property
    def changed(self) -> bool:
        return self.before != self.after


@dataclass(frozen=True)
class BookChange:
    """一本资料在一次整理操作中的变更条目（预览与执行复用）。"""

    book_id: str
    title: str
    changes: tuple[FieldChange, ...] = ()
    status: str = CHANGE_OK
    reason: str = ""
    # 执行时用于乐观并发核验的更新时间快照（预览时取自当前库）。
    expected_updated_at: datetime | None = None

    @property
    def has_change(self) -> bool:
        return any(c.changed for c in self.changes)


@dataclass(frozen=True)
class PreviewResult:
    """整理操作预览结果：只描述将要发生的变更，不落库。"""

    op_type: str
    entries: tuple[BookChange, ...] = ()
    message: str = ""

    @property
    def total(self) -> int:
        return len(self.entries)

    @property
    def ok_count(self) -> int:
        return sum(1 for e in self.entries if e.status == CHANGE_OK)

    @property
    def invalid_count(self) -> int:
        return sum(1 for e in self.entries if e.status == CHANGE_INVALID)

    @property
    def conflict_count(self) -> int:
        return sum(1 for e in self.entries if e.status == CHANGE_CONFLICT)

    @property
    def not_found_count(self) -> int:
        return sum(1 for e in self.entries if e.status == CHANGE_NOT_FOUND)


@dataclass(frozen=True)
class OpRecordView:
    """操作记录只读视图：供操作记录页与撤销入口展示。"""

    op_id: str
    op_type: str
    book_id: str
    title: str
    status: str
    reason: str
    field_changes: str
    task_id: str | None
    created_at: datetime | None
    undone_at: datetime | None

    @property
    def can_undo(self) -> bool:
        return self.status == CHANGE_OK and self.undone_at is None


def _norm(value: Any) -> str:
    return "" if value is None else str(value)


# ---- 批次 C：归档预览 / 版本留痕 ----

# 归档预览状态：ok 可归档；not_found 台账无资料；invalid 路径越界 / 目录 / 不可读；
# missing 源文件缺失；mismatch 哈希核验不一致。
ARCHIVE_PREVIEW_OK = "ok"
ARCHIVE_PREVIEW_NOT_FOUND = "not_found"
ARCHIVE_PREVIEW_INVALID = "invalid"
ARCHIVE_PREVIEW_MISSING = "missing"
ARCHIVE_PREVIEW_MISMATCH = "mismatch"

# ---- 只读归档核验：本次观察状态（区别于数据库历史记录状态）----
# 这些状态是运行时对当前文件的只读检查结论，不回写、不替代库里的 ``status``。
OBS_OK = "ok"
OBS_MISSING = "missing"
OBS_SIZE_MISMATCH = "size_mismatch"
OBS_HASH_MISMATCH = "hash_mismatch"
OBS_PATH_INVALID = "path_invalid"
OBS_INACCESSIBLE = "inaccessible"
OBS_LINK_MISSING = "link_missing"
OBS_VERSION_MISSING = "version_missing"
OBS_LINK_CONFLICT = "link_conflict"


@dataclass(frozen=True)
class ArchiveChange:
    """一次归档动作的预览 / 结果条目（只读视图，不落副本）。"""

    book_id: str
    source_path: str
    status: str = ARCHIVE_PREVIEW_OK
    sha256: str = ""
    size: int = 0
    kind: str = ""            # initial / changed / duplicate
    version_no: int = 0
    baseline_sha256: str = ""
    archive_path: str = ""
    reason: str = ""


@dataclass(frozen=True)
class ArchiveEntryView:
    """归档 / 版本记录只读视图：供历史版本查询与核验结果展示。"""

    entry_id: str
    book_id: str
    version_id: str
    version_no: int
    archive_path: str
    source_sha256: str
    archive_sha256: str
    size: int
    kind: str
    status: str
    parent_entry_id: str
    task_id: str | None
    note: str
    created_at: datetime | None


@dataclass(frozen=True)
class ArchiveProbeResult:
    """单条归档副本的只读核验结果（C-2 R1）。

    同时保留两类状态：
    - ``recorded_status``：数据库历史记录里的 ``status``（只读回读，不修改）；
    - ``observed``：本次对当前文件做存在性 / 大小 / 哈希 / 关联只读检查的结论。
    ``conflict`` 表示记录称已核验、但本次观察未通过；二者不得混为一谈。
    """

    entry: ArchiveEntryView
    observed: str
    recorded_status: str
    conflict: bool
    detail: str
    actual_size: int | None
    actual_sha256: str | None


@dataclass(frozen=True)
class VersionView:
    """版本历史只读视图：供详情页版本历史展示（C-2）。

    字段对齐 C-1 ``book_versions`` 留痕记录；只读取回，不提供恢复 / 替换 / 删除入口。
    缺省字段以空串 / ``None`` 表示，展示层明确标“未知”，不猜测补造。
    """

    version_id: str
    book_id: str
    source_path: str
    sha256: str
    size: int
    status: str
    relation: str
    basis: str
    parent_version_id: str
    original_name: str
    task_id: str | None
    created_at: datetime | None


# ---- 第一批：待整理（Pending）只读视图 ----

# 待确认原因类别（由既有标记 / 候选记录推导，不新增 confirm_reason 文本列）。
PENDING_REASON_CANDIDATE = "重复/版本候选"
PENDING_REASON_AUTHOR = "作者待补"
PENDING_REASON_COMPLETION = "完结状态待核"
PENDING_REASON_TITLE = "书名待定"
PENDING_REASON_OTHER = "其他"

# 候选人工决议取值（对齐 orm.CANDIDATE_STATUS_*）。
CANDIDATE_DECISION_SAME = "confirmed_same"
CANDIDATE_DECISION_DIFFERENT = "confirmed_different"
CANDIDATE_DECISIONS: tuple[str, ...] = (
    CANDIDATE_DECISION_SAME,
    CANDIDATE_DECISION_DIFFERENT,
)


@dataclass(frozen=True)
class CandidateSummary:
    """查重候选只读摘要：供待整理页区分「重复文件 / 版本更新」候选。"""

    candidate_id: str
    new_book_id: str
    existing_book_id: str
    match_basis: str
    status: str
    reason: str
    sha256: str
    title_norm: str
    author_norm: str


@dataclass(frozen=True)
class PendingFileEntry:
    """来源文件身份与版本比较统计线索（只读）。"""

    file_id: str
    source_path: str
    sha256: str
    size: int
    chars: int
    chapter_count: int
    last_chapter: str
    original_name: str


@dataclass(frozen=True)
class PendingVersionEntry:
    """版本留痕条目；字数 / 章节数 / 末章为入库时只读统计，不据此自动定版。"""

    version_id: str
    book_id: str
    source_path: str
    sha256: str
    size: int
    chars: int
    chapter_count: int
    last_chapter: str
    status: str
    relation: str
    basis: str
    original_name: str
    created_at: datetime | None


@dataclass(frozen=True)
class PendingItem:
    """待整理条目：一本待确认资料及其候选、文件、版本分组的只读汇总。"""

    book_id: str
    title: str
    author: str
    completion: str
    source_platform: str
    needs_confirm: bool
    confirmed: bool
    title_flagged: bool
    author_pending: bool
    reasons: tuple[str, ...]
    # 由 ``reasons`` 结构化标记派生的 NCM1 九类归类（只读，不落库、不改原始标记）。
    reason_categories: tuple[str, ...]
    candidate: CandidateSummary | None
    files: tuple[PendingFileEntry, ...]
    versions: tuple[PendingVersionEntry, ...]
    updated_at: datetime | None


# ---- B1 完结扫描只读建议（不写回 books.completion）----

# 三值建议口径（复用 ingest/completion.py 的 detect_completion）；未知之外的细粒度
# NCM1 档位只留痕，不据此自动改完结状态。
SCAN_SUGGEST_FINISHED = "已完结"
SCAN_SUGGEST_UNFINISHED = "未完结"
SCAN_SUGGEST_UNKNOWN = "未知"


@dataclass(frozen=True)
class CompletionScanResult:
    """单本完结扫描只读建议：证据位置、命中信号与未知原因留痕；不写回任何元数据。"""

    book_id: str
    title: str
    author: str
    current_completion: str
    # 三值建议：已完结 / 未完结 / 未知（判定口径复用 detect_completion，不另造冲突判断）。
    suggestion: str
    # NCM1 classify 细粒度档位原文（疑似已完结 / 疑似残缺 / 疑似截断 …），仅作线索留痕。
    ncm1_suggestion: str
    matched_signal: str
    evidence_location: str
    reason: str
    chars: int
    chapter_count: int
    last_chapter: str
    tail_excerpt: str
    tail_source: str
    readable: bool

# ---- A26-R1 历史标题标签恢复：只读候选提取与预览 ----

# 候选版本归属（保守口径）：
# current    已核对到该书当前版本留痕；
# historical 匹配到历史版本留痕；
# unverified 版本身份无法核对（无 current 留痕 / relation=uncertain / 指纹路径都匹配不上），
#            候选不自动挂到当前版，交人工确认。
TAG_VERSION_CURRENT = "current"
TAG_VERSION_HISTORICAL = "historical"
TAG_VERSION_UNVERIFIED = "unverified"

# 词表分类（对齐 NCM1 固定 SHA eaa36658 rules.DEFAULT_LEXICON）；未命中=unclassified。
TAG_CATEGORY_VERSION = "version"
TAG_CATEGORY_STATUS = "status"
TAG_CATEGORY_QUALITY = "quality"
TAG_CATEGORY_UNCLASSIFIED = "unclassified"

# 复核状态：民间写法 / 未命中词表 / 歧义项一律人工确认，不自动定性。
TAG_REVIEW_MANUAL = "manual"

# ---- A26-R8 外部历史来源（内存只读，不落库）----

# 来源类型：归档包内索引条目 / 历史版本台账 CSV / 备份库 original_name / 各类改名记录。
# imported.json 以路径|大小|mtime 为键、无 book_id，属弱关联，不提供读取器、不作可靠书籍关联。
SRC_ARCHIVE_ENTRY = "archive_entry"
SRC_ARCHIVE_LEDGER = "archive_ledger"
SRC_BACKUP_ORIGINAL = "backup_original_name"
SRC_RENAME_USER = "rename_user_title"
SRC_RENAME_GAP = "rename_gap"
SRC_RENAME_BRACKET = "rename_bracket"
SRC_RENAME_ALIGN = "rename_align"

# 来源记录与库内资料的关联依据（保守口径，复用 R1 指纹优先 / 路径降级规则）：
# fingerprint    双方 SHA 非空且一致；
# path_fallback  至少一方 SHA 缺失，且双方非空路径完全一致；
# conflict       双方 SHA 非空但不一致，指纹冲突，路径 / 题名 / 作者不得覆盖；
# auxiliary      仅题名 / 作者 / 大小等辅助线索，不足以可靠归并；
# unmatched      指纹与路径都无法可靠关联。
MATCH_FINGERPRINT = "fingerprint"
MATCH_PATH_FALLBACK = "path_fallback"
MATCH_CONFLICT = "conflict"
MATCH_AUXILIARY = "auxiliary"
MATCH_UNMATCHED = "unmatched"

# 归档核验层级（对齐 R7 五层口径）：L1 外部索引有记录 / L2 ZIP 存在 / L3 可打开 /
# L4 包内条目存在 / L5 正文 SHA 与索引一致。来源记录只保留其已达层级，不得把 L3/L4 冒充 L5。
LEVEL_L1 = "L1"
LEVEL_L2 = "L2"
LEVEL_L3 = "L3"
LEVEL_L4 = "L4"
LEVEL_L5 = "L5"

# 预览条目状态：ok / not_found / error（error 为单本异常，不拖垮整批）。
TAG_PREVIEW_OK = "ok"
TAG_PREVIEW_NOT_FOUND = "not_found"
TAG_PREVIEW_ERROR = "error"


@dataclass(frozen=True)
class TagCandidate:
    """一条从原始文件名抽出的标签候选（只读，不回填、不写库）。

    保留来源证据与版本归属：``file_id`` / ``original_name`` / ``version``；
    ``category`` 仅记录词表命中分桶结果，未命中为 ``unclassified``；
    所有候选 ``review`` 均为 ``manual``，须人工确认后才可进入后续回填。
    """

    tag: str
    book_id: str
    file_id: str
    original_name: str
    version: str
    category: str
    review: str
    ambiguous: bool
    ambiguity_reason: str
    evidence: str = "original_name"
    # R8 外部历史来源证据字段（仅 original_name 来源时为空）：
    # source_record_id 来源记录 ID；source_sha256 来源文件指纹；match_basis 关联依据；
    # source_level 归档核验层级；source_locator 来源定位（归档包 / 文件 / 行号等）。
    source_record_id: str = ""
    source_sha256: str = ""
    match_basis: str = ""
    source_level: str = ""
    source_locator: str = ""


@dataclass(frozen=True)
class TagRecoveryPreview:
    """单本书的标签恢复只读预览：原简介、候选、来源文件、版本归属与拟恢复简介。

    字段区分：
    - ``candidates``：全部候选明细（current / historical / unverified，含歧义项），
      保留来源文件与版本归属，仅作只读展示，不代表可进入当前简介。
    - ``preview_tags``：**可进入当前简介预览**的标签，须同时满足
      版本归属明确为 ``current`` 且非歧义；去重保序。historical / unverified /
      歧义项一律不进入此列，避免 UI 把候选明细误当成确定恢复结果。
    - ``proposed_summary``：由 ``preview_tags`` 拼装的拟恢复简介字符串；标签置首行，
      原简介正文逐字节保留。本对象不落库，不修改 ``title / author / summary / tags``。
    """

    book_id: str
    title: str
    author: str
    original_summary: str
    candidates: tuple[TagCandidate, ...]
    proposed_summary: str
    version_note: str
    preview_tags: tuple[str, ...] = ()
    updated_at: str | None = None
    status: str = TAG_PREVIEW_OK
    error: str = ""


@dataclass(frozen=True)
class TagRecoveryBatchResult:
    """批次只读预览结果：逐本独立展示，单本异常不伪装整批成功。"""

    entries: tuple[TagRecoveryPreview, ...] = ()

    @property
    def total(self) -> int:
        return len(self.entries)

    @property
    def ok_count(self) -> int:
        return sum(1 for e in self.entries if e.status == TAG_PREVIEW_OK)

    @property
    def not_found_count(self) -> int:
        return sum(1 for e in self.entries if e.status == TAG_PREVIEW_NOT_FOUND)

    @property
    def error_count(self) -> int:
        return sum(1 for e in self.entries if e.status == TAG_PREVIEW_ERROR)

    @property
    def candidate_count(self) -> int:
        return sum(len(e.candidates) for e in self.entries)

    @property
    def ambiguous_count(self) -> int:
        return sum(1 for e in self.entries for c in e.candidates if c.ambiguous)


@dataclass(frozen=True)
class RecoverySnapshot:
    """一次已确认预览的稳定快照（R3-R1），供回填前强制比对。

    回填必须绑定用户实际确认过的那次预览：调用方先由只读服务取得预览，
    再用本快照对象把「预览时原简介、预览时更新时间、当时允许回填的候选标签
    集合」一并交给回填编排层。编排层不得用当前库内容反推冒充预览快照，
    也不得重新预览后把新的当前状态当作此前确认过的预览。

    字段：
    - ``book_id``：资料标识；
    - ``original_summary``：预览时原简介（逐字节，空串为合法空简介，``None`` 表示缺失）；
    - ``updated_at``：预览时 ``books.updated_at`` 的 ISO 串；
    - ``allowed_tags``：预览时允许回填的候选标签（current 且非歧义），保序去重。
    """

    book_id: str
    original_summary: str | None
    updated_at: str | None
    allowed_tags: tuple[str, ...] = ()


# ---- 分级打星只读扫描（dry-run，不写库、不写文件、不触云端）----

#: 处置去向：存疑挂人工批；命中硬损坏 / 过短 / 重复副本进待删候选；两星普通。
RATING_DISP_SUSPECT = "suspect"
RATING_DISP_AUTO_DELETE = "auto_delete"
RATING_DISP_NORMAL = "normal"

#: 两星内部复核分层：review 清洗前人工瞄一眼；auto 自动洗 + 抽检。不改三档定级。
RATING_TIER_REVIEW = "review"
RATING_TIER_AUTO = "auto"

#: 重复副本分组标记：keep 留正本；copy 副本；空串表示单本 / 无哈希。
DUP_KEEP = "keep"
DUP_COPY = "copy"


@dataclass(frozen=True)
class RatingScanResult:
    """单本分级打星只读建议：定级、原因、风险信号与证据位置留痕；不回填任何元数据。

    口径对齐 NCM1 ``rating_scan.assess``：处置与评级分开；三星重点由人工抬，
    程序结果不产生 ``RATING_FOCUS``；元数据不全（作者空、无标签）不压档；
    编码换码救回不压档；来源平台只作画像标签，不作定级 / 清洗 / 删除依据。
    """

    book_id: str
    title: str
    author: str
    completion: str
    tags: str
    chars: int
    chapter_count: int
    size: int
    sha256: str
    rating: int
    reasons: tuple[str, ...]
    risk_signals: tuple[str, ...]
    disposition: str
    tier: str
    platform: str
    author_pending: bool
    title_flagged: bool
    dup: str
    encoding: str
    encoding_recovered: bool
    readable: bool
    evidence_location: str


