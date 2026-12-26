"""A26-R1 历史标题标签恢复 · 生产只读候选提取与预览服务。

边界（对齐任务书与 A26 只读调查结论）：

- **只读**：只读取隔离库中的 ``BookRow / BookFileRow / BookVersionRow``，不调用 Writer
  确认写回、不调用撤销写入、不做任何批量回填；不连接正式 NCM1/NCM2 资料库、正式
  资料目录或云端。
- 候选来源仅为 ``BookFileRow.original_name``（导入时留存的原始文件名）；不凭题材、
  作者名或正文猜测标签。
- 版本归属先核对文件与版本身份：匹配到当前版本留痕的文件归 ``current``，匹配到
  历史版本的归 ``historical``，身份无法核对的标 ``unverified``，**不得把旧版标签
  自动挂到当前版**。
- 词表命中 / 未命中分桶：词表取值复制自 NCM1 固定参考 SHA ``eaa36658``
  ``modules/rules.py`` 的 ``DEFAULT_LEXICON``；未命中词表的民间写法一律
  ``unclassified`` 且 ``review=manual``，本服务不自动定性、不自动归类。
- 预览只生成字符串（标签置简介首行，原简介正文逐字节保留），不落库。

本模块不依赖 Qt；纯函数提取部分可直接单测，服务装配使用真实 ``Database`` 隔离库。
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select

from . import models
from .legacy_sources import LegacySourceRecord, hash_archive_file
from .orm import (
    BookFileRow,
    BookRow,
    BookVersionRow,
    REL_UNCERTAIN,
    VERSION_STATUS_CURRENT,
    VERSION_STATUS_HISTORICAL,
)

# ---------------------------------------------------------------------------
# 括号与歧义规则（对齐 NCM1 固定 SHA eaa36658 modules/identify.BRACKETS，9 种）
# ---------------------------------------------------------------------------

# 9 种成对括号：（）、()、【】、[]、［］、〈〉、『』、「」、〔〕。
# 注意：〈〉在 NCM1 是标签括号，不是书名号；书名号兜底只认《》。
_BRACKETS: tuple[re.Pattern[str], ...] = (
    re.compile(r"（([^（）]{0,120})）"),
    re.compile(r"\(([^()]{0,120})\)"),
    re.compile(r"【([^【】]{0,120})】"),
    re.compile(r"\[([^\[\]]{0,120})\]"),
    re.compile(r"［([^［］]{0,120})］"),
    re.compile(r"〈([^〈〉]{0,120})〉"),
    re.compile(r"『([^『』]{0,120})』"),
    re.compile(r"「([^「」]{0,120})」"),
    re.compile(r"〔([^〔〕]{0,120})〕"),
)

# 书名号整体：仅《》内的括号视为书名正文，不参与候选抽取。
_BOOK_TITLE = re.compile(r"《[^《》]*》")

# 歧义触发标点：句末 / 句读 / 分隔 / 省略号。标签通常是词，不含这类句读成分。
_AMBIG_PUNCT = re.compile(r"[。！？!?，,、；;：:…·]")

# 超长括号内容视为正文片段，保守送人工确认（阈值对齐调查口径 24 字）。
_AMBIG_MAX_LEN = 24

# 包裹括号字符：用于剥掉嵌套残留的一层外壳（如 【[瓶邪]】 外层残留方括号）。
_WRAP_BRACKETS = " \t（()【[]［］〈〉『』「」〔〕"

# 词表（复制自 NCM1 eaa36658 modules/rules.py DEFAULT_LEXICON；子串包含、忽略大小写）。
# 仅作只读分桶依据；未命中落 unclassified。
_LEXICON: dict[str, tuple[str, ...]] = {
    models.TAG_CATEGORY_VERSION: (
        "精校版", "精校", "修订版", "校对版", "典藏版", "珍藏版", "完整版", "全集",
        "合集", "未删减", "完整精校", "精排", "精排版", "番外全", "V2", "V3", "V4",
    ),
    models.TAG_CATEGORY_STATUS: (
        "完结", "已完结", "全本", "完本", "连载中", "连载", "未完结", "太监", "TJ",
    ),
    models.TAG_CATEGORY_QUALITY: (
        "无广告", "去水印", "无弹窗", "纯净版", "无水印", "无乱码",
    ),
}


def _iso(value: Optional[datetime]) -> Optional[str]:
    """数据库 ``datetime`` 转 ISO 串；``None`` 原样返回。"""
    return value.isoformat() if value is not None else None


def classify_lexicon(token: str) -> Optional[str]:
    """子串包含匹配 NCM1 词表（忽略大小写）；命中返回 version/status/quality，否则 None。"""
    if not token:
        return None
    lowered = token.lower()
    for category, values in _LEXICON.items():
        for value in values:
            if value and value.lower() in lowered:
                return category
    return None


def _strip_wrap(inner: str) -> str:
    """剥掉嵌套残留的一层包裹括号与空白。"""
    return inner.strip(_WRAP_BRACKETS).strip()


def _is_ambiguous(inner: str) -> tuple[bool, str]:
    """保守歧义判定：不能确定是标签的片段一律送人工确认。

    判据：超长、含句读/分隔标点、残留书名号。短字符串（如 H1）不因长度被排除。
    """
    if len(inner) > _AMBIG_MAX_LEN:
        return True, "内容超长，疑似书名正文片段"
    if _AMBIG_PUNCT.search(inner):
        return True, "含句读/分隔标点，疑似正文说明"
    if "《" in inner or "》" in inner:
        return True, "残留书名号，疑似书名正文"
    return False, ""


def extract_candidates(original_name: str) -> list[dict[str, str]]:
    """从原始文件名抽取候选标签（纯函数，不含书籍关联）。

    返回 ``[{tag, category, ambiguous, ambiguity_reason}]``；词表未命中为
    ``unclassified``；歧义项保留但标记 ``ambiguous=True``，交人工确认。
    同一次抽取内按标签名去重保序。
    """
    candidates: list[dict[str, str]] = []
    seen: set[str] = set()
    outside = _BOOK_TITLE.sub(" ", original_name or "")
    for pattern in _BRACKETS:
        for raw in pattern.findall(outside):
            inner = _strip_wrap(raw)
            if not inner:
                continue
            category = classify_lexicon(inner) or models.TAG_CATEGORY_UNCLASSIFIED
            ambiguous, reason = _is_ambiguous(inner)
            key = inner.casefold()
            if key in seen:
                continue
            seen.add(key)
            candidates.append({
                "tag": inner,
                "category": category,
                "ambiguous": "true" if ambiguous else "false",
                "ambiguity_reason": reason,
            })
    return candidates


def build_preview_summary(existing_summary: str, tags: list[str]) -> str:
    """拼装预览简介：标签置首行，原简介正文逐字节保留。

    仅生成预览字符串，不落库。标签行与原简介之间空一行；原简介为空时不留空行；
    不做 ``.strip()``，首尾空白与内部换行原样保留。
    """
    clean_tags = [t.strip() for t in (tags or []) if t and t.strip()]
    body = existing_summary or ""
    if not clean_tags:
        return existing_summary or ""
    head = "、".join(clean_tags)
    return f"{head}\n\n{body}" if body else head


class TagRecoveryService:
    """历史标题标签恢复只读服务：候选提取、书籍关联、版本归属与预览。

    参数:
        db: 隔离数据库实例（``ncm2.db.database.Database``）。
    """

    def __init__(self, db: Any, legacy_records: Optional[list[LegacySourceRecord]] = None) -> None:
        self._db = db
        # R8 外部历史来源内存记录（只读，不落库）；为空时行为与 R1–R7 一致。
        self._legacy: list[LegacySourceRecord] = list(legacy_records or [])

    # ------------------------------------------------------------------
    # 批次 / 单本只读预览
    # ------------------------------------------------------------------

    def preview_batch(self, book_ids: Optional[list[str]] = None) -> models.TagRecoveryBatchResult:
        """逐本生成只读预览；单本异常记入该本条目，不影响其他条目。

        ``book_ids`` 为 None 时遍历隔离库全部书籍；否则按给定顺序逐本预览。
        """
        with self._db.session() as s:
            if book_ids is None:
                rows = list(s.scalars(select(BookRow).order_by(BookRow.book_id)).all())
                ids = [row.book_id for row in rows]
            else:
                # 去重保序，避免同一本在批次里重复出现。
                seen: set[str] = set()
                ids = [bid for bid in book_ids if not (bid in seen or seen.add(bid))]

        entries: list[models.TagRecoveryPreview] = []
        for bid in ids:
            try:
                entries.append(self.preview_for_book(bid))
            except Exception as exc:  # noqa: BLE001 - 单本异常隔离，不拖垮整批
                entries.append(models.TagRecoveryPreview(
                    book_id=bid, title="", author="", original_summary="",
                    candidates=(), proposed_summary="", version_note="",
                    status=models.TAG_PREVIEW_ERROR, error=f"单本预览异常：{exc}",
                ))
        return models.TagRecoveryBatchResult(entries=tuple(entries))

    def preview_for_book(self, book_id: str) -> models.TagRecoveryPreview:
        """单本书只读预览：关联文件、核对版本归属、抽取候选并拼装拟恢复简介。"""
        with self._db.session() as s:
            row = s.get(BookRow, book_id)
            if row is None:
                return models.TagRecoveryPreview(
                    book_id=book_id, title="", author="", original_summary="",
                    candidates=(), proposed_summary="", version_note="",
                    status=models.TAG_PREVIEW_NOT_FOUND, error="资料不存在",
                )
            files = list(s.scalars(
                select(BookFileRow).where(BookFileRow.book_id == book_id)
                .order_by(BookFileRow.file_id)
            ).all())
            current = self._current_version(s, book_id)
            candidates: list[models.TagCandidate] = []
            version_notes: list[str] = []
            for f in files:
                version, note = self._resolve_version(s, book_id, f, current)
                if note:
                    version_notes.append(note)
                for item in extract_candidates(f.original_name or ""):
                    candidates.append(models.TagCandidate(
                        tag=item["tag"],
                        book_id=book_id,
                        file_id=f.file_id,
                        original_name=f.original_name or "",
                        version=version,
                        category=item["category"],
                        review=models.TAG_REVIEW_MANUAL,
                        ambiguous=item["ambiguous"] == "true",
                        ambiguity_reason=item["ambiguity_reason"],
                        evidence="original_name",
                    ))

        # R8：外部历史来源候选（归档条目 / 台账 / 备份 original_name / 改名记录）。
        # 关联判定保守：指纹优先，冲突不被路径覆盖；题名 / 作者仅辅助线索。
        # 冲突、历史版、证据不足候选保留在本书明细并标注依据；未关联记录不归属
        # 本书，进独立未关联证据分组（见 legacy_unmatched），不挂到每本书详情。
        for record in self._legacy:
            basis = self._match_legacy(files, record, row)
            if basis == models.MATCH_UNMATCHED:
                continue
            legacy_version = self._legacy_version(record, basis)
            for item in extract_candidates(record.raw_name or ""):
                candidates.append(models.TagCandidate(
                    tag=item["tag"],
                    book_id=book_id,
                    file_id=record.record_id,
                    original_name=record.raw_name,
                    version=legacy_version,
                    category=item["category"],
                    review=models.TAG_REVIEW_MANUAL,
                    ambiguous=item["ambiguous"] == "true",
                    ambiguity_reason=item["ambiguity_reason"],
                    evidence=record.source_type,
                    source_record_id=record.record_id,
                    source_sha256=record.sha256,
                    match_basis=basis,
                    source_level=record.level,
                    source_locator=record.locator,
                ))

        # 可进入当前简介预览的标签：版本归属明确为 current 且非歧义；
        # 去重保序。historical / unverified / 歧义项只留在候选明细，不进预览。
        # R8：外部来源冲突、未关联、历史版候选同样被此过滤排除，不进拟恢复简介。
        preview_tags: list[str] = []
        preview_seen: set[str] = set()
        for c in candidates:
            if c.version != models.TAG_VERSION_CURRENT or c.ambiguous:
                continue
            key = c.tag.casefold()
            if key not in preview_seen:
                preview_seen.add(key)
                preview_tags.append(c.tag)
        proposed = build_preview_summary(row.summary or "", preview_tags)
        version_note = self._version_note(current, files, version_notes)
        # updated_at 在读取 BookRow 的同一会话内取得，与 original_summary /
        # preview_tags 构成同一份预览结果；不在预览结束后再单独查库补填。
        return models.TagRecoveryPreview(
            book_id=book_id,
            title=row.title or "",
            author=row.author or "",
            original_summary=row.summary or "",
            candidates=tuple(candidates),
            proposed_summary=proposed,
            version_note=version_note,
            preview_tags=tuple(preview_tags),
            updated_at=_iso(row.updated_at),
            status=models.TAG_PREVIEW_OK,
        )

    # ------------------------------------------------------------------
    # 版本身份核对
    # ------------------------------------------------------------------

    @staticmethod
    def _current_version(s: Any, book_id: str) -> Optional[BookVersionRow]:
        """取当前有效版本留痕；按 created_at / version_id 降序首条（对齐 reader 口径）。"""
        return s.scalars(
            select(BookVersionRow)
            .where(
                BookVersionRow.book_id == book_id,
                BookVersionRow.status == VERSION_STATUS_CURRENT,
            )
            .order_by(
                BookVersionRow.created_at.desc(),
                BookVersionRow.version_id.desc(),
            )
            .limit(1)
        ).first()

    @staticmethod
    def _matches(version: BookVersionRow, f: BookFileRow) -> bool:
        """文件与版本留痕身份匹配（保守口径，指纹优先于路径）。

        - 双方 SHA256 均非空：以 SHA256 为准，**必须相同才匹配**；指纹不一致时
          即使 ``source_path`` 相同也判不匹配，路径不能覆盖明确的指纹冲突。
        - 至少一方 SHA256 缺失：降级使用双方非空且完全相同的 ``source_path`` 匹配。
        - 指纹与路径都无法可靠匹配时返回 ``False``，由上层归 ``unverified``。
        """
        v_sha = (version.sha256 or "").strip()
        f_sha = (f.sha256 or "").strip()
        if v_sha and f_sha:
            # 双方指纹都在：指纹一致才算同一版本，路径相同不构成覆盖理由。
            return v_sha == f_sha
        v_path = (version.source_path or "").strip()
        f_path = (f.source_path or "").strip()
        if v_path and f_path:
            return v_path == f_path
        return False

    @staticmethod
    def _resolve_version(
        s: Any,
        book_id: str,
        f: BookFileRow,
        current: Optional[BookVersionRow],
    ) -> tuple[str, str]:
        """判定文件归属当前版 / 历史版 / 待核实（保守口径）。

        核对口径：
        - 无当前版本留痕，或当前版本 relation 为 uncertain → ``unverified``；
        - 与当前版本留痕匹配 → ``current``；
        - 不匹配当前版时，再核对历史版本留痕：匹配上才 ``historical``；
        - 当前 / 历史留痕都匹配不上 → ``unverified``，候选不自动挂当前版。
        """
        if current is None:
            return models.TAG_VERSION_UNVERIFIED, "无当前版本留痕，候选归属待核实"
        if current.relation == REL_UNCERTAIN:
            return models.TAG_VERSION_UNVERIFIED, "当前版本关系为 uncertain，候选归属待核实"

        if TagRecoveryService._matches(current, f):
            return models.TAG_VERSION_CURRENT, ""

        historical = list(s.scalars(
            select(BookVersionRow).where(
                BookVersionRow.book_id == book_id,
                BookVersionRow.status == VERSION_STATUS_HISTORICAL,
            )
        ).all())
        for h in historical:
            if TagRecoveryService._matches(h, f):
                return models.TAG_VERSION_HISTORICAL, "文件匹配到历史版本留痕，标签不自动挂当前版"
        return models.TAG_VERSION_UNVERIFIED, "文件未匹配到当前/历史版本留痕，候选归属待核实"

    # ------------------------------------------------------------------
    # R8 外部历史来源关联（复用指纹优先 / 路径降级保守口径）
    # ------------------------------------------------------------------

    @staticmethod
    def _match_legacy(
        files: list[BookFileRow],
        record: LegacySourceRecord,
        row: BookRow,
    ) -> str:
        """外部来源记录与本书库内文件的关联依据（保守，不跨源臆断归并）。

        - 双方 SHA 非空：一致 → ``fingerprint``；不一致 → ``conflict``（路径 / 题名 /
          作者不得覆盖该冲突）。
        - 至少一方 SHA 缺失：双方非空路径完全一致 → ``path_fallback``。
        - 仅题名相同 → ``auxiliary`` 辅助线索，不足以可靠归并。
        - 其余 → ``unmatched``。
        """
        rec_sha = (record.sha256 or "").strip()
        rec_path = (record.path or "").strip()
        file_shas = [(f.sha256 or "").strip() for f in files]
        file_paths = [(f.source_path or "").strip() for f in files]
        nonempty_sha = [s for s in file_shas if s]

        if rec_sha:
            if rec_sha in nonempty_sha:
                return models.MATCH_FINGERPRINT
            if nonempty_sha:
                return models.MATCH_CONFLICT

        if rec_path and rec_path in [p for p in file_paths if p]:
            return models.MATCH_PATH_FALLBACK

        if record.title and row.title and record.title.strip() == (row.title or "").strip():
            return models.MATCH_AUXILIARY
        return models.MATCH_UNMATCHED

    @staticmethod
    def _l5_proof_trusted(record: LegacySourceRecord) -> bool:
        """归档 L5 凭据是否可信（R8-R2-R1-R1）。

        可信凭据只能由受控归档核验器 :class:`ArchiveL5Verifier` 在同一受控调用链中
        实际流读正文、实时回算 SHA 后在模块内部签发；外部手工构造的对象签发标记为
        假，直接判不可信。本边界为进程内调用边界，不防御已拥有本机代码执行权限的
        恶意进程。通过签发校验后，还须同时满足：
        - 核验结果有效（``verified=True``）；
        - 归档包内容身份可核验且凭据包身份与记录包身份一致（拒绝跨包移植）；
        - 凭据条目身份对应记录（``record_id`` / ``book_ref``）；
        - 正文流读回算 SHA 与索引 SHA 一致且非空；
        - 记录指纹与索引 SHA 一致；
        - 凭可靠归档路径重算归档**当前磁盘**内容 SHA，与凭据 / 记录包身份一致；
          路径缺失或计算失败一律 fail-closed，不把内存缓存旧 SHA 当作当前身份。
        任一不满足即返回 False，不凭文件名、数量、题名或手工 L5 字段建立可信关系。
        """
        proof = record.l5_proof
        if proof is None or not proof.verified:
            return False
        # 核验器同一调用链签发标记：外部手工构造对象该标记恒为假，首要闸门。
        if not getattr(proof, "_issued", False):
            return False
        # 归档包内容身份必须可核验且一致；不允许把一个 ZIP 的凭据移植到另一个 ZIP。
        if not record.archive_id or not proof.archive_id:
            return False
        if proof.archive_id != record.archive_id:
            return False
        if not proof.entry_ref or proof.entry_ref not in (
            record.record_id, record.book_ref,
        ):
            return False
        if not proof.index_sha256 or proof.body_sha256 != proof.index_sha256:
            return False
        if record.sha256 != proof.index_sha256:
            return False

        # 当前磁盘身份复核：不能只比对内存中缓存的旧 SHA 字符串。必须凭可靠归档
        # 路径重新流式计算归档当前磁盘内容 SHA；路径缺失 / 计算失败 / 与凭据包身份
        # 不一致，一律 fail-closed，不进入当前版预览。
        archive_path = (record.path or "").strip()
        if not archive_path:
            return False
        current_sha = hash_archive_file(archive_path)
        if not current_sha:
            return False
        if current_sha != proof.archive_id or current_sha != record.archive_id:
            return False
        return True

    @staticmethod
    def _legacy_version(record: LegacySourceRecord, basis: str) -> str:
        """外部来源候选的版本归属（保守闸门）。

        - 指纹冲突 → ``unverified``；
        - 归档条目：旧版条目归 ``historical``；当前版归档条目**必须携带可信 L5
          正文流读核验凭据**（见 ``_l5_proof_trusted``）且指纹一致，才允许
          ``current``。仅 ``level=L5`` 字段、L4 / L3 / L1 / 空层级、路径降级 /
          题名辅助线索，即使索引 SHA 与库内相同也归 ``unverified``；索引中的
          SHA 字段本身不算 L5 核验凭据；
        - 台账 / 备份 / 改名等非归档来源：历史记录（``is_current=False``）归
          ``historical``；当前记录仅在指纹一致或路径降级时归 ``current``；
        - 其余 → ``unverified``。
        """
        if basis == models.MATCH_CONFLICT:
            return models.TAG_VERSION_UNVERIFIED

        if record.source_type == models.SRC_ARCHIVE_ENTRY:
            if not record.is_current:
                return models.TAG_VERSION_HISTORICAL
            if (
                record.level == models.LEVEL_L5
                and basis == models.MATCH_FINGERPRINT
                and TagRecoveryService._l5_proof_trusted(record)
            ):
                return models.TAG_VERSION_CURRENT
            return models.TAG_VERSION_UNVERIFIED

        if not record.is_current:
            return models.TAG_VERSION_HISTORICAL
        if basis in (models.MATCH_FINGERPRINT, models.MATCH_PATH_FALLBACK):
            return models.TAG_VERSION_CURRENT
        return models.TAG_VERSION_UNVERIFIED

    def legacy_unmatched(self) -> tuple[models.TagCandidate, ...]:
        """对库内所有书都未可靠关联的外部记录，归入独立未关联证据分组。

        未关联记录不归属任何单本，明细保留来源类型 / 记录 ID / 原始名 / 指纹 /
        层级 / 定位，仅供人工核实；一律 ``unverified``，不进入拟恢复简介。
        """
        with self._db.session() as s:
            rows = list(s.scalars(select(BookRow).order_by(BookRow.book_id)).all())
            books: list[tuple[BookRow, list[BookFileRow]]] = []
            for row in rows:
                files = list(s.scalars(
                    select(BookFileRow).where(BookFileRow.book_id == row.book_id)
                    .order_by(BookFileRow.file_id)
                ).all())
                books.append((row, files))

        unmatched: list[models.TagCandidate] = []
        for record in self._legacy:
            associated = False
            for row, files in books:
                basis = self._match_legacy(files, record, row)
                if basis != models.MATCH_UNMATCHED:
                    associated = True
                    break
            if associated:
                continue
            for item in extract_candidates(record.raw_name or ""):
                unmatched.append(models.TagCandidate(
                    tag=item["tag"],
                    book_id="",
                    file_id=record.record_id,
                    original_name=record.raw_name,
                    version=models.TAG_VERSION_UNVERIFIED,
                    category=item["category"],
                    review=models.TAG_REVIEW_MANUAL,
                    ambiguous=item["ambiguous"] == "true",
                    ambiguity_reason=item["ambiguity_reason"],
                    evidence=record.source_type,
                    source_record_id=record.record_id,
                    source_sha256=record.sha256,
                    match_basis=models.MATCH_UNMATCHED,
                    source_level=record.level,
                    source_locator=record.locator,
                ))
        return tuple(unmatched)

    @staticmethod
    def _version_note(
        current: Optional[BookVersionRow],
        files: list[BookFileRow],
        notes: list[str],
    ) -> str:
        if not files:
            return "无文件留痕"
        if current is None:
            return "无当前版本留痕"
        if current.relation == REL_UNCERTAIN:
            return "当前版本关系 uncertain，待人工核对"
        # 去重保序合并说明。
        merged: list[str] = []
        for n in notes:
            if n and n not in merged:
                merged.append(n)
        return "；".join(merged)
