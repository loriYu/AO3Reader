"""分级打星只读扫描服务（dry-run，清洗前置；不写库、不写文件、不触云端）。

迁移对齐 NCM1 ``modules/rating_scan.py`` 的铺底定级口径，按 NCM2 当前数据模型适配：

- 处置与评级分开：待删是程序判定的处置标记，不占人工星级；留存书才评星级。
- ``3`` 三星重点：人工标重点 / 阅读记录抬，**程序不给**，本服务结果不产生该档。
- ``2`` 两星普通：程序铺底默认；``1`` 待删候选：程序判出的硬损坏 / 过短 / 乱码 /
  填零 / 重复副本；``0`` 未评 / 存疑：书名对不上、缺名单独挂批，暂不定级。
- 元数据不全（作者空、无标签）不压档；编码换码救回不压档；来源平台只作画像标签，
  不作为定级 / 清洗 / 删除 / 上传依据。

边界（对齐任务书与五态总表 §10.2）：
- 只读取册当前版本台账字段 + 按需只读本地正文做编码 / 样本判定；
- 不构造 Writer，不写 ``books.rating`` 及任何元数据，不触发归档 / 清洗 / 覆盖 / 删除 /
  云端操作；扫描前后数据库字段、文件字节与数量保持不变；
- 归档包内条目、云端位置在当前模型下无可核验凭据，安全跳过并在证据位置留痕；
- 本批为只读扫描子集：正文广告密度 / 排版破碎等需通读正文的判据留作后续钩子，
  不在本批硬压档；``apply`` 回填后置到受控写回批次，复用既有 Writer + 审计闸门。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import select

from ..core.path_guard import PathGuard, PathGuardError
from . import models
from .ingest.encoding import DecodedText, EncodingError, decode_bytes
from .ingest.source_platform import detect_source
from .ingest.source_policy import SourcePolicyError
from .orm import BookFileRow, BookRow, BookVersionRow, VERSION_STATUS_CURRENT

#: 残篇过短阈值：正文字数低于此值按残篇候选挂待删（对齐 NCM1 1500）。
SHORT_CHARS = 1500
#: 无章节结构且字数偏低：解析没切出目录又偏短，疑似残篇 / 排版破碎（仅风险信号）。
_NO_CHAPTER_SHORT = 10_000
#: 开头 / 结尾分段只读预算（字节）；大文件分两段读取，不把整本载入内存。
_HEAD_BYTES = 64 * 1024
_TAIL_BYTES = 16 * 1024
#: 全零判定分块预算（字节）；流式逐块扫描整份文件，遇首个非零字节即返回。
_ZERO_BLOCK = 64 * 1024
#: 交付风险信号的样本字符数。
_SAMPLE_CHARS = 200

_CN_RE = re.compile(r"[一-鿿]")
_RE_URL = re.compile(r"https?://|www\.|\.cc/|\.com/|\.net/|\.cn/|\.org/", re.I)
_RE_WORKSNO = re.compile(r"作品编号[:：]?\s*\d{3,}")
_RE_SHAREUP = re.compile(
    r"共享平台|书友上传|此文件由|本书由.{0,10}上传|小说下载尽在|书包CC|书包", re.I)

#: 自动删判据前缀（对齐 NCM1）：命中即落待删候选档。
_AUTO_DELETE_PREFIXES = (
    "解析失败", "过短残篇", "乱码不可救", "正文填零损坏", "重复副本",
)


def _head_zh_ratio(text: str) -> float:
    """开头样本中文占比；空样本按正常处理，不据此判乱码。"""
    text = text or ""
    if not text.strip():
        return 1.0
    return len(_CN_RE.findall(text)) / max(1, len(text))


class RatingScanService:
    """分级打星只读编排：取在册正本 → 台账字段定级 + 按需编码判定 → 副本聚合 → 结果留痕。"""

    def __init__(self, db: Any, paths: Any, *, read_policy: Any = None) -> None:
        self._db = db
        self._guard = PathGuard([paths.library, paths.archive, paths.temp])
        # 试用 wide 口径下已登记来源路径可回读；strict 口径仍走既有守卫根。
        self._read_policy = read_policy

    # ------------------------------------------------------------------
    # 只读入口
    # ------------------------------------------------------------------

    def scan(
        self,
        book_ids: Optional[list[str]] = None,
        cancel_check: Optional[Any] = None,
        progress: Optional[Any] = None,
    ) -> list[models.RatingScanResult]:
        """批量铺底定级；返回每本的只读建议（不落库、不改文件）。"""
        wanted = set(book_ids or [])
        books = self._all_ledgers()

        results: list[models.RatingScanResult] = []
        total = len(books)
        for index, book in enumerate(books, 1):
            if cancel_check and cancel_check():
                break
            if wanted and book["book_id"] not in wanted:
                continue
            results.append(self._assess(book))
            if progress and (index % 10 == 0 or index == total):
                progress(index, total)
        return results

    def scan_one(self, book_id: str) -> models.RatingScanResult:
        """扫描单本；副本识别基于全库同 SHA256 聚合，规则与批量一致。

        三种状态清楚区分：真实不存在 / 存在但待确认 / 正常可扫描。待确认资料
        不参与定级扫描，返回明确待确认状态；批量扫描仍按既有规则排除待确认资料。
        任何读取 / 判定失败都保守留痕，不抛断整批、不压档。
        """
        row = self._row_by_id(book_id)
        if row is None:
            return models.RatingScanResult(
                book_id=book_id, title="", author="", completion="", tags="",
                chars=0, chapter_count=0, size=0, sha256="",
                rating=models.RATING_UNRATED, reasons=("资料不存在",),
                risk_signals=(), disposition=models.RATING_DISP_SUSPECT,
                tier="", platform="", author_pending=False, title_flagged=False,
                dup="", encoding="", encoding_recovered=False, readable=False,
                evidence_location="资料不存在",
            )
        if row.needs_confirm:
            return models.RatingScanResult(
                book_id=book_id, title=row.title or "", author=row.author or "",
                completion=row.completion or "", tags=row.tags or "",
                chars=0, chapter_count=0, size=0, sha256="",
                rating=models.RATING_UNRATED,
                reasons=("待确认资料(不参与定级扫描)",),
                risk_signals=(), disposition=models.RATING_DISP_SUSPECT,
                tier=models.RATING_TIER_REVIEW, platform="",
                author_pending=False, title_flagged=False,
                dup="", encoding="", encoding_recovered=False, readable=False,
                evidence_location="待确认资料，人工确认后再纳入定级扫描",
            )
        books = self._all_ledgers()
        book = next((b for b in books if b["book_id"] == book_id), None)
        if book is None:
            # 在册且非待确认应在候选内；理论不可达，保守按不存在留痕。
            return models.RatingScanResult(
                book_id=book_id, title="", author="", completion="", tags="",
                chars=0, chapter_count=0, size=0, sha256="",
                rating=models.RATING_UNRATED, reasons=("资料不存在",),
                risk_signals=(), disposition=models.RATING_DISP_SUSPECT,
                tier="", platform="", author_pending=False, title_flagged=False,
                dup="", encoding="", encoding_recovered=False, readable=False,
                evidence_location="资料不存在",
            )
        return self._assess(book)

    def _row_by_id(self, book_id: str) -> Optional[BookRow]:
        """按 book_id 直查台账行（含待确认），供单本区分不存在 / 待确认状态。"""
        with self._db.session() as s:
            return s.get(BookRow, book_id)

    def _all_ledgers(self) -> list[dict[str, Any]]:
        """全库在册候选台账 + 同哈希副本聚合；单本 / 批量共用同一套正本选择规则。"""
        rows = self._candidate_rows()
        books = [self._ledger(row) for row in rows]
        self._pick_duplicate_keeps(books)
        return books

    @staticmethod
    def summarize(results: list[models.RatingScanResult]) -> dict[str, Any]:
        """汇总各档 / 各原因 / 复核分层 / 待补存疑计数，供复核清单与报表使用。"""
        by_rating: dict[int, int] = {
            models.RATING_UNRATED: 0, models.RATING_CANDIDATE: 0,
            models.RATING_NORMAL: 0, models.RATING_FOCUS: 0,
        }
        reason_count: dict[str, int] = {}
        tier_count: dict[str, int] = {
            models.RATING_TIER_REVIEW: 0, models.RATING_TIER_AUTO: 0,
        }
        author_pending = title_flagged = 0
        for r in results:
            by_rating[r.rating] = by_rating.get(r.rating, 0) + 1
            author_pending += int(r.author_pending)
            title_flagged += int(r.title_flagged)
            if r.rating == models.RATING_NORMAL:
                tier_count[r.tier or models.RATING_TIER_AUTO] = (
                    tier_count.get(r.tier or models.RATING_TIER_AUTO, 0) + 1)
            for why in r.reasons:
                key = why.split("(")[0]
                reason_count[key] = reason_count.get(key, 0) + 1
        return {
            "total": len(results),
            "by_rating": by_rating,
            "reason_count": reason_count,
            "tier_count": tier_count,
            "author_pending": author_pending,
            "title_flagged": title_flagged,
        }

    # ------------------------------------------------------------------
    # 内部：台账抽取
    # ------------------------------------------------------------------

    def _candidate_rows(self) -> list[BookRow]:
        """在册候选：排除待确认（对齐 NCM1 ``needs_confirm = 0``）；一本一行，按 book_id 序。"""
        with self._db.session() as s:
            stmt = select(BookRow).where(BookRow.needs_confirm == False)  # noqa: E712
            return list(s.scalars(stmt.order_by(BookRow.book_id)).all())

    def _ledger(self, row: BookRow) -> dict[str, Any]:
        with self._db.session() as s:
            stats, source_path, original_name, sha256 = self._stats_for(s, row.book_id)
        return {
            "book_id": row.book_id,
            "title": row.title or "",
            "author": row.author or "",
            "completion": row.completion or "",
            "tags": row.tags or "",
            "chars": stats["chars"],
            "chapter_count": stats["chapter_count"],
            "size": stats["size"],
            "sha256": sha256,
            "source_path": source_path,
            "original_name": original_name,
            "dup": "",
        }

    def _stats_for(self, s: Any, book_id: str) -> tuple[dict[str, int], str, str, str]:
        version = self._current_version(s, book_id)
        if version is not None:
            return (
                {"chars": version.chars or 0, "chapter_count": version.chapter_count or 0,
                 "size": version.size or 0},
                version.source_path or "", version.original_name or "", version.sha256 or "",
            )
        file_row = s.scalars(
            select(BookFileRow).where(BookFileRow.book_id == book_id)
        ).first()
        if file_row is not None:
            return (
                {"chars": file_row.chars or 0, "chapter_count": file_row.chapter_count or 0,
                 "size": file_row.size or 0},
                file_row.source_path or "", file_row.original_name or "", file_row.sha256 or "",
            )
        return {"chars": 0, "chapter_count": 0, "size": 0}, "", "", ""

    @staticmethod
    def _current_version(s: Any, book_id: str) -> Optional[BookVersionRow]:
        versions = list(s.scalars(
            select(BookVersionRow)
            .where(BookVersionRow.book_id == book_id)
            .order_by(BookVersionRow.created_at.desc(), BookVersionRow.version_id.asc())
        ).all())
        if not versions:
            return None
        return next((v for v in versions if v.status == VERSION_STATUS_CURRENT), versions[0])

    # ------------------------------------------------------------------
    # 内部：重复副本聚合
    # ------------------------------------------------------------------

    @staticmethod
    def _pick_duplicate_keeps(books: list[dict[str, Any]]) -> None:
        """同 sha256 分组：组内留一本正本，其余标副本；空哈希不计。

        保留优先级：有本地当前版本路径者优先，其次 book_id 字典序稳定取一。
        副本进待删候选，正本不压档（对齐 NCM1 ``_pick_duplicate_keeps``）。
        """
        groups: dict[str, list[dict[str, Any]]] = {}
        for b in books:
            if not b["sha256"]:
                continue
            groups.setdefault(b["sha256"], []).append(b)

        for members in groups.values():
            if len(members) <= 1:
                continue
            members.sort(key=lambda b: (0 if b["source_path"] else 1, b["book_id"]))
            members[0]["dup"] = models.DUP_KEEP
            for b in members[1:]:
                b["dup"] = models.DUP_COPY

    # ------------------------------------------------------------------
    # 内部：定级
    # ------------------------------------------------------------------

    def _resolve_path(self, source_path: str) -> Path:
        if self._read_policy is not None:
            try:
                return self._read_policy.resolve_read(source_path)
            except SourcePolicyError as exc:
                raise PathGuardError(str(exc)) from exc
        return self._guard.resolve(source_path)

    @staticmethod
    def _read_bounded(p: Path) -> tuple[bytes, bytes]:
        """分段只读开头与结尾样本；大文件不一次性载入内存。

        文件不超过开头预算时返回全文、空结尾；否则 head 取开头预算，tail 取末尾预算。
        """
        size = p.stat().st_size
        with p.open("rb") as f:
            head = f.read(_HEAD_BYTES)
            if size <= _HEAD_BYTES:
                return head, b""
            f.seek(max(0, size - _TAIL_BYTES))
            tail = f.read(_TAIL_BYTES)
            return head, tail

    @staticmethod
    def _is_all_zero(p: Path) -> bool:
        """分块流式判断整份文件是否全零；不整本载入内存，遇首个非零字节即返回 False。

        只有确认整份文件都是 0x00 才判填零损坏；开头样本全零但后续存在正文时，
        不能仅凭开头样本判定全书填零。
        """
        with p.open("rb") as f:
            while True:
                chunk = f.read(_ZERO_BLOCK)
                if not chunk:
                    return True
                if any(chunk):
                    return False

    @staticmethod
    def _decode_with_tail_retry(data: bytes) -> "DecodedText":
        """样本可能被预算在多字节边界截断：decode_bytes 不可靠时剥尾部至多 3 字节重试。

        不猜测具体编码边界；真正乱码剥尾后仍不可靠，不会被误救回。
        """
        decoded = decode_bytes(data)
        probe = data
        for _ in range(3):
            if decoded.reliable:
                return decoded
            probe = probe[:-1]
            if not probe:
                break
            try:
                decoded = decode_bytes(probe)
            except EncodingError:
                break
        return decoded

    @staticmethod
    def _decode_tail(tail: bytes, encoding: str) -> str:
        """尾部样本按开头探测出的编码解码；编码不可用时回退 UTF-8，保留末尾字符。"""
        if not tail:
            return ""
        try:
            text = tail.decode(encoding, errors="replace")
        except LookupError:
            text = tail.decode("utf-8", errors="replace")
        return text[-_SAMPLE_CHARS:]

    def _assess(self, book: dict[str, Any]) -> models.RatingScanResult:
        reasons: list[str] = []
        author_pending = not book["author"].strip()
        title_flagged = not book["title"].strip()

        # 书名存疑：空名 / 纯空白，单独挂批，暂不定级。
        if title_flagged:
            reasons.append("书名存疑待核")
            return models.RatingScanResult(
                book_id=book["book_id"], title=book["title"], author=book["author"],
                completion=book["completion"], tags=book["tags"],
                chars=book["chars"], chapter_count=book["chapter_count"], size=book["size"],
                sha256=book["sha256"], rating=models.RATING_UNRATED,
                reasons=tuple(reasons), risk_signals=(),
                disposition=models.RATING_DISP_SUSPECT, tier="", platform="",
                author_pending=author_pending, title_flagged=True, dup=book["dup"],
                encoding="", encoding_recovered=False, readable=False,
                evidence_location="书名存疑，待人工核对",
            )

        # 按需只读本地正文做编码 / 填零 / 样本判定；读不到则跳过编码判据，
        # 缺正文证据时保守进人工复核，不铺两星普通、不标自动洗。
        encoding = ""
        encoding_recovered = False
        readable = False
        head_text = ""
        tail_text = ""
        evidence = ""
        source_path = book["source_path"]
        missing_reason = ""
        # 正文证据是否已确认成立：head 读到非空只是初步信号，必须等整份完整性
        # 检查（全零判定）完成后才置 True；检查未完成 / 读取失败时保持 False，
        # 不凭不完整证据按 chars 判过短或自动待删。
        body_confirmed = False

        if not source_path:
            missing_reason = "无本地当前版本文件记录（归档 / 云端位置本批不扫描）"
        else:
            try:
                p = self._resolve_path(source_path)
                if not p.exists():
                    missing_reason = "本地文件缺失"
                elif p.is_dir():
                    missing_reason = "路径是目录，不是正文文件"
                else:
                    head_bytes, tail_bytes = self._read_bounded(p)
                    if not head_bytes:
                        # 零字节空文件：独立记录原因，不按填零损坏压档，也不凭
                        # 可能过期 / 不可靠的 chars 元数据进入过短自动待删档。
                        missing_reason = "空文件(无正文)"
                        reasons.append("空文件(无正文)")
                    else:
                        all_zero: Optional[bool]
                        try:
                            all_zero = self._is_all_zero(p)
                        except (OSError, RuntimeError) as exc:
                            # 完整性检查中途失败：整份正文是否全零 / 非空均未知，
                            # 保守进人工复核，不凭不完整证据自动待删。
                            missing_reason = f"正文完整性检查失败: {exc}"
                            all_zero = None
                        if all_zero is True:
                            reasons.append("正文填零损坏")
                        elif all_zero is False:
                            body_confirmed = True
                            try:
                                decoded = self._decode_with_tail_retry(head_bytes)
                                encoding = decoded.encoding
                                readable = True
                                head_text = decoded.text[:_SAMPLE_CHARS]
                                tail_text = self._decode_tail(tail_bytes, decoded.encoding)
                                if decoded.reliable:
                                    if decoded.resolved:
                                        encoding_recovered = True
                                        reasons.append(f"编码可重探({decoded.encoding})，不压档")
                                else:
                                    reasons.append("乱码不可救")
                            except EncodingError as exc:
                                reasons.append("乱码不可救")
                                missing_reason = f"编码 / 读取失败: {exc}"
            except PathGuardError as exc:
                missing_reason = f"路径复核拒绝: {exc}"
            except (OSError, RuntimeError) as exc:
                missing_reason = f"本地正文读取跳过: {exc}"

        # 过短残篇：仅在正文非空且完整性证据已确认时按 chars 判定；空文件 /
        # 缺正文 / 完整性检查未完成，不凭不可靠的 chars 元数据进入自动待删档。
        if body_confirmed and book["chars"] < SHORT_CHARS:
            reasons.append(f"过短残篇({book['chars']}字)")

        # 重复副本（同哈希）。
        if book["dup"] == models.DUP_COPY:
            reasons.append("重复副本(同哈希)")

        bad = any(r.startswith(_AUTO_DELETE_PREFIXES) for r in reasons)

        # 缺正文且无硬损坏证据：保守存疑 / 人工复核层，不铺两星普通、不标 auto。
        if not readable and not bad:
            rating = models.RATING_UNRATED
            disposition = models.RATING_DISP_SUSPECT
            tier = models.RATING_TIER_REVIEW
            risk_signals: list[str] = []
        else:
            rating = models.RATING_CANDIDATE if bad else models.RATING_NORMAL
            if bad:
                disposition = models.RATING_DISP_AUTO_DELETE
            else:
                disposition = models.RATING_DISP_NORMAL
            risk_signals = (
                self._risk_signals(book, head_text, tail_text)
                if rating == models.RATING_NORMAL else [])
            tier = models.RATING_TIER_REVIEW if risk_signals else models.RATING_TIER_AUTO

        if not reasons:
            reasons.append("普通铺底")

        platform = detect_source(
            filename=book["original_name"], head=head_text, tail=tail_text)

        if missing_reason:
            evidence = missing_reason
        elif source_path:
            evidence = f"本地当前版本：{source_path}"

        return models.RatingScanResult(
            book_id=book["book_id"], title=book["title"], author=book["author"],
            completion=book["completion"], tags=book["tags"],
            chars=book["chars"], chapter_count=book["chapter_count"], size=book["size"],
            sha256=book["sha256"], rating=rating, reasons=tuple(reasons),
            risk_signals=tuple(risk_signals), disposition=disposition, tier=tier,
            platform=platform, author_pending=author_pending, title_flagged=False,
            dup=book["dup"], encoding=encoding, encoding_recovered=encoding_recovered,
            readable=readable, evidence_location=evidence,
        )

    @staticmethod
    def _risk_signals(book: dict[str, Any], head: str, tail: str) -> list[str]:
        """两星内部风险信号（不改档位，只标清洗排队优先级）。元数据缺失只作复核提醒。"""
        signals: list[str] = []
        sample = f"{head}\n{tail}"
        if _RE_URL.search(sample):
            signals.append("头尾含水印网址")
        if _RE_WORKSNO.search(sample):
            signals.append("头尾含作品编号")
        if _RE_SHAREUP.search(sample):
            signals.append("头尾含共享上传标识")
        if (book["chapter_count"] or 0) == 0 and (book["chars"] or 0) < _NO_CHAPTER_SHORT:
            signals.append("无章节且偏短")
        if (book["chapter_count"] or 0) == 0 and _head_zh_ratio(head) >= 0.15:
            signals.append("目录未切出(正文正常)")
        if not book["author"].strip() and not book["tags"].strip("[] "):
            signals.append("作者标签双缺")
        return signals
