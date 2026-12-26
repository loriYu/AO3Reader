"""A26-R1 历史标题标签恢复 · 生产只读候选提取与预览隔离测试。

装配说明：使用 ``tmp_path`` 隔离 SQLite + 虚构夹具，调用**真实生产服务**
``TagRecoveryService``（非测试内模拟函数）。全程只读：不写回任何 title/author/
summary/tags，不连正式库 / 正式资料目录 / 云端。

覆盖：9 种括号正反例、《》内括号排除与独立〈〉保留、歧义标点、空括号 / 嵌套 /
重复标签、缺名与不完整文件名、多文件多版本旧版隔离、多来源冲突与错误关联、
简介空白换行特殊字符保留、预览不落库、批次单本异常不拖垮整批。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.library import models, orm
from ncm2.library.orm import BookFileRow, BookRow, BookVersionRow
from ncm2.library.tag_recovery_service import TagRecoveryService, extract_candidates


def _make_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "tag_recovery.db")
    db.create_all()
    return db


def _add_book(s, *, book_id: str, title: str, author: str = "佚名",
              summary: str = "", tags: str = "") -> None:
    s.add(BookRow(
        book_id=book_id, title=title, author=author, sort_title=title,
        sort_author=author, summary=summary, tags=tags, series="",
        completion="未知", rating=0, confirmed=True, needs_confirm=False,
        source_platform="测试", body_cleaned=False, title_flagged=False,
        author_pending=False, created_at=datetime.now(), updated_at=datetime.now(),
    ))


def _add_file(s, *, book_id: str, file_id: str, original_name: str,
              sha: str = "a" * 64, size: int = 2048, source_path: str = "") -> None:
    s.add(BookFileRow(
        file_id=file_id, book_id=book_id,
        source_path=source_path or f"/lib/{file_id}.txt",
        sha256=sha, size=size, original_name=original_name,
        chars=1200, chapter_count=5, last_chapter="第五章",
        created_at=datetime.now(), updated_at=datetime.now(),
    ))


def _add_version(s, *, book_id: str, version_id: str, sha: str,
                 status: str = orm.VERSION_STATUS_CURRENT,
                 relation: str = orm.REL_INITIAL, size: int = 2048,
                 source_path: str = "") -> None:
    s.add(BookVersionRow(
        version_id=version_id, book_id=book_id,
        source_path=source_path or f"/lib/{version_id}.txt",
        sha256=sha, size=size, status=status, relation=relation,
        basis="测试版本留痕", parent_version_id="", original_name=f"{version_id}.txt",
        task_id=None, chars=1200, chapter_count=5, last_chapter="第五章",
        created_at=datetime.now(),
    ))


# ---------------------------------------------------------------------------
# 纯函数：括号 / 歧义 / 词表分桶
# ---------------------------------------------------------------------------

def test_nine_bracket_positive_examples():
    """9 种成对括号均抽出标签；标签与顺序保留。"""
    name = "（甲）(乙)【丙】[丁]［戊］〈己〉『庚』「辛」〔壬〕书名 - 作者.txt"
    tags = [c["tag"] for c in extract_candidates(name)]
    assert tags == ["甲", "乙", "丙", "丁", "戊", "己", "庚", "辛", "壬"]


def test_book_title_bracket_excluded_angle_bracket_kept():
    """《》内括号属书名正文被排除；独立〈〉是标签括号予以保留。"""
    assert extract_candidates("《浮生六记（补注本）》- 佚名.txt") == []
    kept = [c["tag"] for c in extract_candidates("〈瓶邪〉独立标签书 - 佚名.txt")]
    assert kept == ["瓶邪"]
    # 《》内即便用〈〉也属书名正文，不抽。
    assert extract_candidates("《浮生六记〈补注本〉》- 佚名.txt") == []


def test_ambiguous_punctuation_and_length_marked():
    """超长 / 句末标点 / 普通逗号顿号均标歧义，不自动定性。"""
    long_name = "【" + "文" * 30 + "】书名 - 作者.txt"
    assert extract_candidates(long_name)[0]["ambiguous"] == "true"

    for punct_name in ["【完结，番外全】书名.txt", "【攻、受配对】书名.txt", "【正文。说明】书名.txt"]:
        cands = extract_candidates(punct_name)
        assert cands and all(c["ambiguous"] == "true" for c in cands)


def test_empty_nested_duplicate_brackets():
    """空括号丢弃；嵌套括号剥壳去重；同文件重复标签去重。"""
    assert extract_candidates("【】书名.txt") == []
    assert extract_candidates("（　）书名.txt") == []

    nested = [c["tag"] for c in extract_candidates("【[瓶邪]】书名 - 作者.txt")]
    assert nested == ["瓶邪"]

    dup = extract_candidates("[瓶邪][瓶邪]书名 - 作者.txt")
    assert [c["tag"] for c in dup] == ["瓶邪"]


def test_lexicon_bucket_vs_unclassified():
    """词表命中分桶；民间写法未命中落 unclassified，不自动定性。"""
    status_cands = extract_candidates("【完结】书名.txt")
    assert status_cands[0]["category"] == models.TAG_CATEGORY_STATUS
    quality_cands = extract_candidates("【无广告】书名.txt")
    assert quality_cands[0]["category"] == models.TAG_CATEGORY_QUALITY

    folk = extract_candidates("[H1][缓读][高效文][重填文]书名.txt")
    assert {c["tag"] for c in folk} == {"H1", "缓读", "高效文", "重填文"}
    assert all(c["category"] == models.TAG_CATEGORY_UNCLASSIFIED for c in folk)


def test_missing_or_incomplete_name_no_guess():
    """缺原始文件名 / 空名 / 不完整文件名不臆造候选、不崩。"""
    assert extract_candidates("") == []
    assert extract_candidates(None) == []  # type: ignore[arg-type]
    assert extract_candidates("纯文本无括号.txt") == []
    assert extract_candidates("【") == []


# ---------------------------------------------------------------------------
# 生产服务装配：书籍关联、版本归属、预览
# ---------------------------------------------------------------------------

def _seed(db: Database) -> None:
    with db.session() as s:
        # B1：当前版 F1（sha=aa），历史版 F2（sha=bb）
        _add_book(s, book_id="b1", title="当前版书名", author="文九",
                  summary="一段围绕快递展开的故事。")
        _add_file(s, book_id="b1", file_id="f1", original_name="【瓶邪】当前版书名 - 文九.txt",
                  sha="a" * 64)
        _add_file(s, book_id="b1", file_id="f2", original_name="[H1][重填文] 旧版书名 - 文九.txt",
                  sha="b" * 64)
        _add_version(s, book_id="b1", version_id="v1", sha="a" * 64,
                     status=orm.VERSION_STATUS_CURRENT, relation=orm.REL_INITIAL)
        _add_version(s, book_id="b1", version_id="v2", sha="b" * 64,
                     status=orm.VERSION_STATUS_HISTORICAL, relation=orm.REL_CHANGED)

        # B2：无任何版本留痕 → 文件候选归属 unverified
        _add_book(s, book_id="b2", title="无版本书名", author="佚名", summary="")
        _add_file(s, book_id="b2", file_id="f3", original_name="【缓读】无版本书名.txt",
                  sha="c" * 64)

        # B3：当前版本关系 uncertain → 候选归属待核实
        _add_book(s, book_id="b3", title="待核版本书名", author="佚名", summary="")
        _add_file(s, book_id="b3", file_id="f4", original_name="【高效文】待核版本书名.txt",
                  sha="d" * 64)
        _add_version(s, book_id="b3", version_id="v3", sha="d" * 64,
                     status=orm.VERSION_STATUS_CURRENT, relation=orm.REL_UNCERTAIN)

        # B4：多来源冲突 + 特殊简介
        _add_book(s, book_id="b4", title="多来源书名", author="佚名",
                  summary="  首行带前导空格\n\n第二段换行后， 尾部留两行换行。\n\n")
        _add_file(s, book_id="b4", file_id="f5", original_name="【黑花】多来源书名.txt",
                  sha="e" * 64)
        _add_file(s, book_id="b4", file_id="f6", original_name="〔黑花〕另一来源同名书.txt",
                  sha="f" * 64)
        _add_version(s, book_id="b4", version_id="v4", sha="e" * 64,
                     status=orm.VERSION_STATUS_CURRENT, relation=orm.REL_INITIAL)
        _add_version(s, book_id="b4", version_id="v9", sha="f" * 64,
                     status=orm.VERSION_STATUS_HISTORICAL, relation=orm.REL_CHANGED)

        # B5：有 current 留痕，但文件指纹/路径都不匹配，且无历史版本留痕 → unverified
        _add_book(s, book_id="b5", title="身份待核书名", author="佚名", summary="")
        _add_file(s, book_id="b5", file_id="f7", original_name="【CP向】身份待核书名.txt",
                  sha="h" * 64)
        _add_version(s, book_id="b5", version_id="v5", sha="g" * 64,
                     status=orm.VERSION_STATUS_CURRENT, relation=orm.REL_INITIAL)

        # B6：当前版文件无候选，历史版文件有候选 → 拟恢复简介保持原简介不变
        _add_book(s, book_id="b6", title="历史版独有标签书名", author="佚名",
                  summary="原有一段简介，保持不动。")
        _add_file(s, book_id="b6", file_id="f8", original_name="历史版独有标签书名 - 佚名.txt",
                  sha="j" * 64)
        _add_file(s, book_id="b6", file_id="f9", original_name="【旧标签】历史版旧书名.txt",
                  sha="k" * 64)
        _add_version(s, book_id="b6", version_id="v6", sha="j" * 64,
                     status=orm.VERSION_STATUS_CURRENT, relation=orm.REL_INITIAL)
        _add_version(s, book_id="b6", version_id="v7", sha="k" * 64,
                     status=orm.VERSION_STATUS_HISTORICAL, relation=orm.REL_CHANGED)

        # B7：当前版文件含歧义标签（逗号）→ 留明细带原因，不进当前预览
        _add_book(s, book_id="b7", title="歧义标签书名", author="佚名", summary="")
        _add_file(s, book_id="b7", file_id="f10", original_name="【完结，番外全】歧义标签书名.txt",
                  sha="l" * 64)
        _add_version(s, book_id="b7", version_id="v8", sha="l" * 64,
                     status=orm.VERSION_STATUS_CURRENT, relation=orm.REL_INITIAL)

        # B8：current 留痕与文件路径相同、但 SHA 不同（同路径被替换、指纹已变）
        # → 指纹冲突为准，路径不能覆盖；无历史留痕 → unverified，不进预览。
        _add_book(s, book_id="b8", title="指纹冲突书名", author="佚名", summary="")
        _add_file(s, book_id="b8", file_id="f11", original_name="【冲突标】指纹冲突书名.txt",
                  sha="h" * 64, source_path="/lib/b8.txt")
        _add_version(s, book_id="b8", version_id="v10", sha="g" * 64,
                     status=orm.VERSION_STATUS_CURRENT, relation=orm.REL_INITIAL,
                     source_path="/lib/b8.txt")

        # B9：historical 留痕与文件路径相同、但 SHA 不同 → 不得误判 historical → unverified。
        _add_book(s, book_id="b9", title="历史指纹冲突书名", author="佚名", summary="")
        _add_file(s, book_id="b9", file_id="f12", original_name="【旧版冲突】历史指纹冲突书名.txt",
                  sha="i" * 64, source_path="/lib/b9.txt")
        _add_version(s, book_id="b9", version_id="v11", sha="j" * 64,
                     status=orm.VERSION_STATUS_CURRENT, relation=orm.REL_INITIAL,
                     source_path="/lib/v11.txt")
        _add_version(s, book_id="b9", version_id="v11h", sha="k" * 64,
                     status=orm.VERSION_STATUS_HISTORICAL, relation=orm.REL_CHANGED,
                     source_path="/lib/b9.txt")

        # B10：一方 SHA 缺失、路径相同 → 降级路径匹配，归 current。
        _add_book(s, book_id="b10", title="缺指纹路径书名", author="佚名", summary="")
        _add_file(s, book_id="b10", file_id="f13", original_name="【路径标】缺指纹路径书名.txt",
                  sha="m" * 64, source_path="/lib/b10.txt")
        _add_version(s, book_id="b10", version_id="v12", sha="",
                     status=orm.VERSION_STATUS_CURRENT, relation=orm.REL_INITIAL,
                     source_path="/lib/b10.txt")

        # B11：双方 SHA 均缺失、路径不同 → 无法可靠匹配 → unverified。
        _add_book(s, book_id="b11", title="双缺指纹书名", author="佚名", summary="")
        _add_file(s, book_id="b11", file_id="f14", original_name="【双缺标】双缺指纹书名.txt",
                  sha="", source_path="/lib/f14.txt")
        _add_version(s, book_id="b11", version_id="v13", sha="",
                     status=orm.VERSION_STATUS_CURRENT, relation=orm.REL_INITIAL,
                     source_path="/lib/v13.txt")


def test_service_links_candidates_to_real_book_and_file(tmp_path: Path):
    """生产服务装配真实库；候选关联到正确 book_id / file_id，不错配。"""
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)
    preview = svc.preview_for_book("b1")

    assert preview.status == models.TAG_PREVIEW_OK
    by_file: dict[str, list[models.TagCandidate]] = {}
    for c in preview.candidates:
        by_file.setdefault(c.file_id, []).append(c)
    assert set(by_file) == {"f1", "f2"}

    f1 = by_file["f1"][0]
    assert f1.book_id == "b1" and f1.tag == "瓶邪"
    assert f1.version == models.TAG_VERSION_CURRENT
    assert f1.original_name == "【瓶邪】当前版书名 - 文九.txt"
    assert f1.review == models.TAG_REVIEW_MANUAL

    f2_tags = {c.tag for c in by_file["f2"]}
    assert f2_tags == {"H1", "重填文"}
    assert all(c.version == models.TAG_VERSION_HISTORICAL for c in by_file["f2"])

    # 只有当前版瓶邪进入当前预览；历史版 H1/重填文不进拟恢复简介
    assert preview.preview_tags == ("瓶邪",)
    assert "H1" not in preview.proposed_summary
    assert "重填文" not in preview.proposed_summary
    assert preview.proposed_summary.startswith("瓶邪")

    # 不错配到其他书
    b2 = svc.preview_for_book("b2")
    assert {c.book_id for c in b2.candidates} == {"b2"}


def test_old_version_tags_not_attached_to_current(tmp_path: Path):
    """多版本：当前版文件候选 current；历史版文件候选 historical，不挂当前版。"""
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)
    preview = svc.preview_for_book("b1")
    by_file: dict[str, list[models.TagCandidate]] = {}
    for c in preview.candidates:
        by_file.setdefault(c.file_id, []).append(c)
    assert all(c.version == models.TAG_VERSION_CURRENT for c in by_file["f1"])
    assert all(c.version == models.TAG_VERSION_HISTORICAL for c in by_file["f2"])

    # 无版本留痕 / uncertain → unverified，候选留明细但不进当前预览
    b2 = svc.preview_for_book("b2")
    assert all(c.version == models.TAG_VERSION_UNVERIFIED for c in b2.candidates)
    assert {c.tag for c in b2.candidates} == {"缓读"}
    assert b2.preview_tags == ()
    assert "缓读" not in b2.proposed_summary

    b3 = svc.preview_for_book("b3")
    assert all(c.version == models.TAG_VERSION_UNVERIFIED for c in b3.candidates)
    assert {c.tag for c in b3.candidates} == {"高效文"}
    assert b3.preview_tags == ()
    assert "高效文" not in b3.proposed_summary
    assert "uncertain" in b3.version_note or "待核实" in b3.version_note

    # 有 current 留痕但指纹/路径都不匹配、且无历史留痕 → unverified，不挂当前版、不进预览
    b5 = svc.preview_for_book("b5")
    assert all(c.version == models.TAG_VERSION_UNVERIFIED for c in b5.candidates)
    assert {c.tag for c in b5.candidates} == {"CP向"}
    assert b5.preview_tags == ()
    assert "CP向" not in b5.proposed_summary


def test_multi_source_conflict_kept_separate(tmp_path: Path):
    """两个来源文件标签分别保留 file_id；同标签跨文件不改变当前版归属。"""
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)
    preview = svc.preview_for_book("b4")
    by_file = {c.file_id: c for c in preview.candidates}
    assert set(by_file) == {"f5", "f6"}
    assert by_file["f5"].original_name == "【黑花】多来源书名.txt"
    assert by_file["f6"].original_name == "〔黑花〕另一来源同名书.txt"
    # f5 匹配当前版、f6 为历史版；历史来源不改当前版归属，黑花仍归 f5(current)
    assert by_file["f5"].version == models.TAG_VERSION_CURRENT
    assert by_file["f6"].version == models.TAG_VERSION_HISTORICAL
    # 同标签去重后只进一条当前预览；明细保留两条来源归属。
    assert preview.preview_tags == ("黑花",)
    assert preview.proposed_summary.startswith("黑花")


def test_preview_preserves_summary_bytes_and_does_not_mutate(tmp_path: Path):
    """原简介首尾空白 / 换行 / 特殊字符逐字节保留；预览不改库内任何字段。"""
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)

    with db.session() as s:
        before = s.get(BookRow, "b4")
        orig_summary, orig_title, orig_author, orig_tags = (
            before.summary, before.title, before.author, before.tags,
        )

    preview = svc.preview_for_book("b4")
    expected = "黑花\n\n" + orig_summary
    assert preview.preview_tags == ("黑花",)
    assert preview.proposed_summary == expected
    assert preview.proposed_summary.split("\n\n", 1)[1] == orig_summary

    with db.session() as s:
        after = s.get(BookRow, "b4")
        assert after.summary == orig_summary
        assert after.title == orig_title
        assert after.author == orig_author
        assert after.tags == orig_tags


def test_unverified_candidate_kept_out_of_preview(tmp_path: Path):
    """无版本留痕的候选留明细，不进当前预览；原简介为空则拟恢复简介保持空。"""
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)
    preview = svc.preview_for_book("b2")
    assert {c.tag for c in preview.candidates} == {"缓读"}
    assert preview.preview_tags == ()
    assert preview.proposed_summary == ""


def test_history_only_candidate_keeps_original_summary(tmp_path: Path):
    """当前版无候选、历史版有候选时，拟恢复简介保持原简介不变。"""
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)
    preview = svc.preview_for_book("b6")
    hist = [c for c in preview.candidates if c.version == models.TAG_VERSION_HISTORICAL]
    assert {c.tag for c in hist} == {"旧标签"}
    assert all(c.version == models.TAG_VERSION_HISTORICAL for c in preview.candidates)
    assert preview.preview_tags == ()
    # 原简介逐字节保留，不追加标签行
    assert preview.proposed_summary == "原有一段简介，保持不动。"
    assert preview.original_summary == "原有一段简介，保持不动。"


def test_ambiguous_current_tag_kept_out_of_preview(tmp_path: Path):
    """当前版歧义标签留明细并带歧义原因，不自动提升为确定标签、不进预览。"""
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)
    preview = svc.preview_for_book("b7")
    assert len(preview.candidates) == 1
    c = preview.candidates[0]
    assert c.version == models.TAG_VERSION_CURRENT
    assert c.ambiguous is True
    assert c.ambiguity_reason
    assert preview.preview_tags == ()
    assert preview.proposed_summary == ""


def test_batch_independent_entries_not_found_isolated(tmp_path: Path):
    """批次逐本独立：不存在 book_id 记 not_found，其余 ok；不伪装整批成功。"""
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)
    batch = svc.preview_batch(["b1", "missing", "b2"])

    by_id = {e.book_id: e for e in batch.entries}
    assert batch.total == 3
    assert by_id["b1"].status == models.TAG_PREVIEW_OK
    assert by_id["b2"].status == models.TAG_PREVIEW_OK
    assert by_id["missing"].status == models.TAG_PREVIEW_NOT_FOUND
    assert batch.ok_count == 2 and batch.not_found_count == 1 and batch.error_count == 0

    # 全量遍历不报错，且覆盖夹具三本书
    full = svc.preview_batch()
    assert full.total >= 3


def test_service_is_read_only_no_write_back(tmp_path: Path):
    """服务不调用写回：批次预览后库内无 MetadataOpRecord 新增。"""
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)
    svc.preview_batch()
    with db.session() as s:
        records = s.query(orm.MetadataOpRecord).count()
    assert records == 0


def test_batch_isolates_single_book_exception(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """批次容错：单本预览抛异常记 error，其余条目照常，不伪装整批成功。"""
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)

    real = svc.preview_for_book

    def _flaky(book_id: str):
        if book_id == "b1":
            raise RuntimeError("模拟单本预览异常")
        return real(book_id)

    monkeypatch.setattr(svc, "preview_for_book", _flaky)
    batch = svc.preview_batch(["b1", "b2"])

    by_id = {e.book_id: e for e in batch.entries}
    assert by_id["b1"].status == models.TAG_PREVIEW_ERROR
    assert "单本预览异常" in by_id["b1"].error
    assert by_id["b2"].status == models.TAG_PREVIEW_OK
    assert batch.error_count == 1 and batch.ok_count == 1


# ---------------------------------------------------------------------------
# R1-R3：SHA256 与路径冲突时的身份匹配口径
# ---------------------------------------------------------------------------

def test_sha_match_path_diff_still_current(tmp_path: Path):
    """双方 SHA 相同、路径不同：允许内容指纹匹配，归 current。"""
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)
    preview = svc.preview_for_book("b1")
    f1 = next(c for c in preview.candidates if c.file_id == "f1")
    assert f1.version == models.TAG_VERSION_CURRENT
    assert f1.tag == "瓶邪"
    assert preview.preview_tags == ("瓶邪",)


def test_current_same_path_sha_diff_is_unverified(tmp_path: Path):
    """current 留痕与文件路径相同、SHA 不同：指纹冲突为准，不得归 current。"""
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)
    preview = svc.preview_for_book("b8")
    assert {c.tag for c in preview.candidates} == {"冲突标"}
    assert all(c.version == models.TAG_VERSION_UNVERIFIED for c in preview.candidates)
    assert preview.preview_tags == ()
    assert "冲突标" not in preview.proposed_summary


def test_historical_same_path_sha_diff_not_misclassified(tmp_path: Path):
    """historical 留痕与文件路径相同、SHA 不同：不得误判 historical，归 unverified。"""
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)
    preview = svc.preview_for_book("b9")
    assert {c.tag for c in preview.candidates} == {"旧版冲突"}
    versions = {c.version for c in preview.candidates}
    assert versions == {models.TAG_VERSION_UNVERIFIED}
    assert models.TAG_VERSION_HISTORICAL not in versions
    assert preview.preview_tags == ()
    assert "旧版冲突" not in preview.proposed_summary


def test_one_side_sha_missing_same_path_fallback_match(tmp_path: Path):
    """一方 SHA 缺失、路径相同：允许降级路径匹配，归 current 并进预览。"""
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)
    preview = svc.preview_for_book("b10")
    assert {c.tag for c in preview.candidates} == {"路径标"}
    assert all(c.version == models.TAG_VERSION_CURRENT for c in preview.candidates)
    assert preview.preview_tags == ("路径标",)
    assert preview.proposed_summary.startswith("路径标")


def test_both_sha_missing_path_diff_is_unverified(tmp_path: Path):
    """双方 SHA 均缺失、路径不同：无法可靠匹配，归 unverified。"""
    db = _make_db(tmp_path)
    _seed(db)
    svc = TagRecoveryService(db)
    preview = svc.preview_for_book("b11")
    assert {c.tag for c in preview.candidates} == {"双缺标"}
    assert all(c.version == models.TAG_VERSION_UNVERIFIED for c in preview.candidates)
    assert preview.preview_tags == ()
    assert "双缺标" not in preview.proposed_summary
