"""本地入库流水线：受理条目与结果数据结构（纯数据对象，不依赖 Qt）。

口径：
- 这些结构只在隔离库 / 隔离资料目录内流转；不承载云端、回收站等后续专题字段；
- 条目状态见下方 ``STATE_*`` 常量，与 M6 任务结果的 ``outcome`` 分别记账。
"""

from __future__ import annotations

from dataclasses import dataclass, field

# ---- 条目导入状态 ----

# 新资料正式入库（books + book_files 已落隔离库）。
STATE_INGESTED = "ingested"
# 同 SHA256 内容已存在：幂等跳过，不重复建书。
STATE_DUPLICATE = "duplicate"
# 同名同作者但内容哈希不同：登记为候选，落待确认标记，交人工核对。
STATE_CANDIDATE = "candidate"
# 同 source_path 且哈希已登记：路径级幂等跳过。
STATE_SKIPPED = "skipped"
# 压缩包 / 暂不支持的格式：本轮不受理，留痕待后续批次。
STATE_UNSUPPORTED = "unsupported"
# 编码可信度不足（乱码 / latin-1 兜底可读性不达门槛）：不落正常入库记录，
# 保留原始 SHA256 / 路径 / 原因，交人工复核；不静默丢弃原始字节。
STATE_UNRELIABLE = "unreliable"
# 处理失败（编码不可救、读失败、落库异常等），单条失败不阻断其余条目。
STATE_FAILED = "failed"
# 归档容器记账条目：压缩包本身不建书，仅记录本包解压汇总；不计入正文入库计数。
STATE_ARCHIVE = "archive"

# ---- 拒绝 / 失败原因分类（reject_kind，增量字段，不改既有状态机与计数口径）----

#: 路径边界 / 安全策略拒绝：越界、软链 / junction、目录穿越、UNC、设备路径、
#: 排除根（正式 / 生产目录）、条目级路径安全策略拒绝。
REJECT_PATH_BLOCKED = "path_blocked"
#: 格式不支持：未开放后缀 / 格式、RAR 等后端不可用、条目类型策略拒绝、
#: 不支持的压缩算法。
REJECT_FORMAT_UNSUPPORTED = "format_unsupported"
#: 文件损坏：截断、CRC 错误、实际数据损坏、不可恢复的文本数据。
REJECT_CORRUPT = "corrupt"
#: 权限 / 读取失败：权限不足、文件占用、读取失败、目录枚举失败、文件消失。
REJECT_ACCESS_DENIED = "access_denied"

#: 全部已定义拒绝分类；空串表示成功 / 不适用。
REJECT_KINDS = frozenset({
    REJECT_PATH_BLOCKED,
    REJECT_FORMAT_UNSUPPORTED,
    REJECT_CORRUPT,
    REJECT_ACCESS_DENIED,
})


@dataclass(frozen=True)
class ExtractedMeta:
    """从文件名 / 同名 sidecar JSON / 正文首行提取的元数据。"""

    title: str = ""
    author: str = ""
    series: str = ""
    summary: str = ""
    tags: str = ""
    source_platform: str = ""
    completion: str = "未知"
    author_pending: bool = False
    title_from_filename: bool = False
    # 正文头部规则抽出的标题候选（独立于最终 ``title``，不覆盖文件名 / sidecar 标题）；
    # 仅作可追踪候选线索，供后续识别归组 / 待整理使用。
    meta_title: str = ""
    # A3 归一候选线索（不覆盖上面的原始值）。
    normalized_title: str = ""
    normalized_author: str = ""
    normalized_platform: str = ""
    platform_known: bool = False
    platform_source: str = ""
    platform_hit_alias: str = ""
    # 识别 / 导入期纯抽取得到的标签 / 平台候选（未受 sidecar 覆盖前），留痕可追踪；
    # 最终入库值仍以 ``tags`` / ``source_platform`` 为准。
    tags_extracted: str = ""
    platform_extracted: str = ""


@dataclass(frozen=True)
class IngestItemResult:
    """单个受理文件的导入结果（只读，交任务结果 / 报告汇总）。"""

    source_path: str
    original_name: str
    state: str
    book_id: str = ""
    sha256: str = ""
    size: int = 0
    encoding: str = ""
    title: str = ""
    author: str = ""
    completion: str = "未知"
    reason: str = ""
    # 候选命中的既有 book_id（仅 candidate 状态非空）。
    candidate_of: str = ""
    # 拒绝 / 失败原因分类（REJECT_*）；成功条目留空。增量字段，旧调用方不感知。
    reject_kind: str = ""
    # 编码是否经过换码回收（乱码先换编码重试，救回即 True）。
    encoding_resolved: bool = False
    # 编码可信度是否达标；False 时不得作为正常正文入库。
    encoding_reliable: bool = True
    # 是否需人工复核（候选 / 缺作者 / 完结为关键词推断 / 编码低可信等）。
    needs_confirm: bool = False
    # 完结状态是否来自结尾关键词推断（非 sidecar 显式给定），须人工复核。
    completion_inferred: bool = False
    # A2 章节扫描只读线索（不写正式完结字段）：信号状态 / 原因 / 章节计数 / 证据位置。
    completion_signal: str = ""
    completion_reason: str = ""
    chapter_count: int = 0
    evidence: tuple = ()
    # 导入期保留的正文规则标题候选（同 ExtractedMeta.meta_title）；不覆盖 ``title``。
    meta_title: str = ""
    # 导入期纯抽取得到的标签 / 平台候选留痕（未受 sidecar 覆盖前）；最终入库值以
    # books.tags / books.source_platform 为准。
    tags_extracted: str = ""
    platform_extracted: str = ""


@dataclass(frozen=True)
class IngestReport:
    """一批导入受理的汇总结果。"""

    items: tuple[IngestItemResult, ...] = field(default_factory=tuple)

    def _count(self, state: str) -> int:
        return sum(1 for it in self.items if it.state == state)

    @property
    def total(self) -> int:
        return len(self.items)

    @property
    def ingested(self) -> int:
        return self._count(STATE_INGESTED)

    @property
    def duplicate(self) -> int:
        return self._count(STATE_DUPLICATE)

    @property
    def candidate(self) -> int:
        return self._count(STATE_CANDIDATE)

    @property
    def skipped(self) -> int:
        return self._count(STATE_SKIPPED)

    @property
    def unsupported(self) -> int:
        return self._count(STATE_UNSUPPORTED)

    @property
    def unreliable(self) -> int:
        return self._count(STATE_UNRELIABLE)

    @property
    def failed(self) -> int:
        return self._count(STATE_FAILED)

    def by_state(self, state: str) -> list[IngestItemResult]:
        return [it for it in self.items if it.state == state]

    def summary_text(self) -> str:
        return (
            f"入库 {self.ingested}，候选 {self.candidate}，重复 {self.duplicate}，"
            f"跳过 {self.skipped}，不支持 {self.unsupported}，待复核 {self.unreliable}，"
            f"失败 {self.failed}"
        )
