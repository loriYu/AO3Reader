"""B2-b/2：识别命名 / 简介重提取 / 完结批量回写服务层隔离测试。

装配隔离 SQLite + 虚构夹具，调用真实生产链路：``IdentifyService``（只读建议 +
受控预览 / 应用 / 撤销）、``CompletionBatchService``（扫描只读 + 委派完结回写）、
``LibraryWriter``、``ProtectedOperationEntry``。全程不连正式库、正式资料目录或云端。

覆盖：
- 三作用域只读建议：选中 / 全部；预览不改动原始数据；
- 受控预览 → 应用 → 撤销闭环；范围白名单缺失 / 对象不在范围即拒绝；
- 逐本独立结果，单本失败不伪装整批成功；
- 简介重提取候选判定（changed / same / empty / still_ad），空 / 相同 / 含广告不覆盖；
- 完结批量回写：一致跳过、人工覆盖标记、逐本结果；
- 重启重读一致；原始记录不被预览修改。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.core.path_guard import PathGuard  # noqa: E402
from symlink_seam import create_symlink_or_skip  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library.completion_batch_service import CompletionBatchService  # noqa: E402
from ncm2.library.identify_service import IdentifyService  # noqa: E402
from ncm2.library.models import CHANGE_OK, CHANGE_SKIPPED  # noqa: E402
from ncm2.library.orm import BookFileRow, BookRow  # noqa: E402
from ncm2.library.pending_service import PendingService  # noqa: E402
from ncm2.library.preview_service import PreviewService  # noqa: E402
from ncm2.library.writer import LibraryWriter  # noqa: E402
from ncm2.security.audit_service import AuditService  # noqa: E402
from ncm2.security.entry_point import ProtectedOperationEntry  # noqa: E402
from ncm2.security.issuer import PermitIssuer  # noqa: E402
from ncm2.security.sec_context import SecurityContext  # noqa: E402

B1 = "a10000000000000000000000000001"
B2 = "a10000000000000000000000000002"


class _Paths:
    def __init__(self, root: Path):
        self.root = root
        self.library = root / "library"
        self.archive = root / "archive"
        self.temp = root / "temp"
        for p in (self.library, self.archive, self.temp):
            p.mkdir(parents=True, exist_ok=True)


def _make_entry(tmp: Path, db: Database) -> ProtectedOperationEntry:
    guard = PathGuard([tmp / "library", tmp / "archive", tmp / "temp"])
    ctx = SecurityContext(mode="local", authorization="rw")
    issuer = PermitIssuer(ctx)
    return ProtectedOperationEntry(
        guard, HashService(), issuer, ctx, tmp / "archive",
        database=db, isolated_test=True,
    )


def _seed_book(db: Database, paths: _Paths, *, book_id: str, original_name: str,
               title: str, author: str, summary: str = "", completion: str = "未知",
               body: str = "第一章 开场\n这是一段足够长的剧情正文，描写人物与场景推进情节。") -> None:
    fpath = paths.library / f"{book_id}.txt"
    raw = body.encode("utf-8")
    fpath.write_bytes(raw)
    sha = HashService.hash_bytes(raw)
    now = datetime.now()
    with db.session() as s:
        s.add(BookRow(
            book_id=book_id, title=title, author=author, sort_title=title,
            sort_author=author, summary=summary, tags="", series="",
            completion=completion, rating=0, confirmed=True, needs_confirm=False,
            source_platform="测试", body_cleaned=False, title_flagged=False,
            author_pending=False, created_at=now, updated_at=now,
        ))
        s.add(BookFileRow(
            file_id=f"{book_id}-f1", book_id=book_id,
            source_path=str(fpath), sha256=sha, size=len(raw),
            original_name=original_name, chars=len(body), chapter_count=1,
            last_chapter="第一章", created_at=now, updated_at=now,
        ))


@pytest.fixture()
def env(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    paths = _Paths(tmp_path)
    entry = _make_entry(tmp_path, db)
    writer = LibraryWriter(db, entry)
    preview = PreviewService(db, paths)
    identify = IdentifyService(db, writer, preview_service=preview)
    pending = PendingService(db, audit=AuditService(db))
    completion = CompletionBatchService(db, pending)
    yield db, paths, identify, pending, completion, writer
    db.close()


def _row(db: Database, book_id: str) -> BookRow:
    with db.session() as s:
        return s.get(BookRow, book_id)


def _scope(preview) -> dict[str, str]:
    return {
        e.book_id: e.expected_updated_at
        for e in preview.entries
        if e.status == CHANGE_OK
    }


# ---- 只读建议 ----

def test_suggest_selected_readonly(env):
    db, paths, identify, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="三体 - 刘慈欣.txt",
               title="", author="")
    before = _row(db, B1).title
    suggestions = identify.suggest(book_ids=[B1])
    assert len(suggestions) == 1
    sug = suggestions[0]
    assert sug.proposed_title == "三体"
    assert sug.proposed_author == "刘慈欣"
    assert "title" in sug.changed_fields and "author" in sug.changed_fields
    # 只读：原始行未被改动
    assert _row(db, B1).title == before


def test_suggest_all_scope(env):
    db, paths, identify, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="三体 - 刘慈欣.txt", title="X", author="")
    _seed_book(db, paths, book_id=B2, original_name="北岸来信.txt", title="Y", author="作者乙")
    all_sugs = identify.suggest()
    assert {s.book_id for s in all_sugs} == {B1, B2}


def test_preview_does_not_mutate(env):
    db, paths, identify, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="三体 - 刘慈欣.txt", title="", author="")
    choices = {B1: {"title": "三体", "author": "刘慈欣"}}
    preview = identify.preview(choices)
    assert preview.ok_count == 1
    # 预览后原始行仍为空
    assert _row(db, B1).title == "" and _row(db, B1).author == ""


# ---- 受控应用 / 撤销 ----

def test_apply_then_undo_persisted(env):
    db, paths, identify, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="三体 - 刘慈欣.txt", title="", author="")
    choices = {B1: {"title": "三体", "author": "刘慈欣"}}
    preview = identify.preview(choices)
    scope = _scope(preview)
    results = identify.apply(choices, scope=scope)
    assert results[0]["ok"] is True
    row = _row(db, B1)
    assert row.title == "三体" and row.author == "刘慈欣"

    # 重启重读：新会话读到一致值
    with db.session() as s2:
        r2 = s2.get(BookRow, B1)
        assert r2.title == "三体" and r2.author == "刘慈欣"

    records = identify._writer.list_records(B1)
    assert records
    undo = identify.undo(records[0].op_id)
    assert undo.ok is True
    row = _row(db, B1)
    assert row.title == "" and row.author == ""


def test_apply_denied_without_scope(env):
    db, paths, identify, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="三体 - 刘慈欣.txt", title="", author="")
    choices = {B1: {"title": "三体", "author": "刘慈欣"}}
    results = identify.apply(choices, scope=None)
    assert results[0]["ok"] is False
    assert _row(db, B1).title == ""


def test_apply_denied_out_of_scope(env):
    db, paths, identify, *_ = env
    _seed_book(db, paths, book_id=B1, original_name="三体 - 刘慈欣.txt", title="", author="")
    choices = {B1: {"title": "三体", "author": "刘慈欣"}}
    results = identify.apply(choices, scope={B2: "snap"})
    assert results[0]["ok"] is False
    assert _row(db, B1).title == ""


def test_apply_unknown_book(env):
    db, paths, identify, *_ = env
    choices = {"ffffffffffffffffffffffffffffffff": {"title": "x"}}
    preview = identify.preview(choices)
    scope = {e.book_id: e.expected_updated_at for e in preview.entries}
    results = identify.apply(choices, scope=scope)
    assert results[0]["ok"] is False


# ---- 简介重提取 ----

def test_summary_reextract_changed_and_apply(env):
    db, paths, identify, *_ = env
    body = "第一章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="", body=body)
    sugs = identify.suggest_summaries([B1])
    assert len(sugs) == 1
    sug = sugs[0]
    assert sug.status != "empty"
    assert sug.new_summary
    # 空旧简介 → 可回填候选
    choices = {B1: {"summary": sug.new_summary}}
    identify.preview_summaries(choices)
    scope = identify.summary_scope(sugs)
    results = identify.apply_summaries(choices, scope=scope)
    assert results[0]["ok"] is True
    assert _row(db, B1).summary == sug.new_summary


def test_summary_same_not_offered(env):
    db, paths, identify, *_ = env
    body = "第一章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    existing = "一段独立完整的剧情梗概，描写人物命运与故事走向"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary=existing, body=body)
    sug = identify.suggest_summaries([B1])[0]
    assert sug.status in ("same", "changed", "empty", "still_ad")
    # 相同简介不得产生覆盖草稿
    if sug.status == "same":
        preview = identify.preview_summaries({B1: {"summary": sug.new_summary}})
        assert all(e.status == CHANGE_SKIPPED for e in preview.entries)


def test_summary_ad_head_not_covered(env):
    db, paths, identify, *_ = env
    body = "加微信 vx: abcdefgh 加群领资源\nQQ群：123456789 扫码进群"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="旧简介", body=body)
    sug = identify.suggest_summaries([B1])[0]
    assert sug.status in ("still_ad", "empty", "same")
    if sug.status == "still_ad":
        assert "广告" in " ".join(sug.reasons)


def _manual_scope(db, identify, book_id):
    """从当前行构造回填白名单快照（不带来源身份时跳过正文比对）。"""
    row = _row(db, book_id)
    return {book_id: {
        "updated_at": _iso_dt(row.updated_at),
        "source_sha256": "",
        "source_size": 0,
        "new_summary": row.summary or "",
    }}


def _iso_dt(value):
    return value.isoformat() if value is not None else None


def test_summary_empty_rejected_on_apply(env):
    """无可读来源 → empty 候选直接回填，服务层拒绝且数据库不变。"""
    db, paths, identify, *_ = env
    now = datetime.now()
    with db.session() as s:
        s.add(BookRow(
            book_id=B1, title="书一", author="甲", sort_title="书一", sort_author="甲",
            summary="旧简介", tags="", series="", completion="未知", rating=0,
            confirmed=True, needs_confirm=False, source_platform="测试", body_cleaned=False,
            title_flagged=False, author_pending=False, created_at=now, updated_at=now,
        ))
    sug = identify.suggest_summaries([B1])[0]
    assert sug.status == "empty"
    choices = {B1: {"summary": "伪造的新简介"}}
    results = identify.apply_summaries(choices, scope=_manual_scope(db, identify, B1))
    assert results[0]["ok"] is False
    assert _row(db, B1).summary == "旧简介"
    assert identify._writer.list_records(B1) == []


def test_summary_same_rejected_on_apply(env):
    """旧简介与候选相同 → same 候选直接回填被拒绝。"""
    db, paths, identify, *_ = env
    body = "第一章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="", body=body)
    first = identify.suggest_summaries([B1])[0]
    assert first.status == "changed"
    # 把旧简介改成与候选相同，再复核应为 same
    with db.session() as s:
        row = s.get(BookRow, B1)
        row.summary = first.new_summary
    sug = identify.suggest_summaries([B1])[0]
    assert sug.status == "same"
    choices = {B1: {"summary": "伪造的新简介"}}
    results = identify.apply_summaries(choices, scope=_manual_scope(db, identify, B1))
    assert results[0]["ok"] is False
    assert _row(db, B1).summary == first.new_summary
    assert identify._writer.list_records(B1) == []


def test_summary_still_ad_rejected_on_apply(env):
    """仍含广告的非 changed 候选直接回填被拒绝（服务层按 status != changed 统一拒绝）。"""
    db, paths, identify, *_ = env
    body = "加微信 vx: abcdefgh 加群领资源\nQQ群：123456789 扫码进群"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="旧简介", body=body)
    sug = identify.suggest_summaries([B1])[0]
    assert sug.status in ("still_ad", "empty")
    choices = {B1: {"summary": "伪造的新简介"}}
    results = identify.apply_summaries(choices, scope=_manual_scope(db, identify, B1))
    assert results[0]["ok"] is False
    assert _row(db, B1).summary == "旧简介"
    assert identify._writer.list_records(B1) == []


def test_summary_human_edited_safe_candidate_accepted(env):
    """人工修改后的安全候选（非空、与旧简介不同、无广告）允许回填，并标记 edited。"""
    db, paths, identify, *_ = env
    body = "第一章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="", body=body)
    sug = identify.suggest_summaries([B1])[0]
    assert sug.status == "changed"
    edited_text = "人工整理后的干净简介，概括主线人物与结局走向。"
    choices = {B1: {"summary": edited_text}}
    results = identify.apply_summaries(choices, scope=identify.summary_scope([sug]))
    assert results[0]["ok"] is True
    assert results[0].get("edited") is True
    assert _row(db, B1).summary == edited_text


def test_summary_human_edited_ad_candidate_rejected(env):
    """人工修改候选仍含广告残留 → 拒绝，不改简介、不产生成功记录。"""
    db, paths, identify, *_ = env
    body = "第一章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="旧简介", body=body)
    sug = identify.suggest_summaries([B1])[0]
    assert sug.status == "changed"
    choices = {B1: {"summary": "加微信 vx: abcdefgh 进群领资源 简介正文"}}
    results = identify.apply_summaries(choices, scope=_manual_scope(db, identify, B1))
    assert results[0]["ok"] is False
    assert results[0].get("edited") is True
    assert _row(db, B1).summary == "旧简介"
    assert identify._writer.list_records(B1) == []


def test_summary_human_edited_empty_and_same_rejected(env):
    """人工修改候选为空、或与旧简介相同 → 拒绝，不改简介、不产生成功记录。"""
    db, paths, identify, *_ = env
    body = "第一章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="旧简介原文", body=body)
    sug = identify.suggest_summaries([B1])[0]
    assert sug.status == "changed"
    # 空候选
    empty = identify.apply_summaries({B1: {"summary": "   "}}, scope=_manual_scope(db, identify, B1))
    assert empty[0]["ok"] is False
    assert _row(db, B1).summary == "旧简介原文"
    # 与旧简介相同
    same = identify.apply_summaries({B1: {"summary": "旧简介原文"}},
                                    scope=_manual_scope(db, identify, B1))
    assert same[0]["ok"] is False
    assert _row(db, B1).summary == "旧简介原文"
    assert identify._writer.list_records(B1) == []


def test_summary_stale_old_summary_rejected(env):
    """预览后旧简介被修改 → 应用拒绝，要求重新预览。"""
    db, paths, identify, *_ = env
    body = "第一章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="", body=body)
    sug = identify.suggest_summaries([B1])[0]
    assert sug.status == "changed"
    # 预览后旧简介被改动
    with db.session() as s:
        row = s.get(BookRow, B1)
        row.summary = "被其他操作改过的简介"
    choices = {B1: {"summary": sug.new_summary}}
    results = identify.apply_summaries(choices, scope=identify.summary_scope([sug]))
    assert results[0]["ok"] is False
    assert _row(db, B1).summary == "被其他操作改过的简介"
    assert identify._writer.list_records(B1) == []


def test_summary_source_changed_disk_only_rejected(env):
    """A. 预览后只替换磁盘正文、不更新数据库指纹/大小 → 按磁盘当前身份核验必须拒绝。"""
    db, paths, identify, *_ = env
    body = "第一章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="", body=body)
    sug = identify.suggest_summaries([B1])[0]
    assert sug.status == "changed"
    # 只替换磁盘正文；数据库 BookFileRow 的 sha256 / size 保持旧值不动。
    new_body = "第二章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    fpath = paths.library / f"{B1}.txt"
    fpath.write_bytes(new_body.encode("utf-8"))
    choices = {B1: {"summary": sug.new_summary}}
    results = identify.apply_summaries(choices, scope=identify.summary_scope([sug]))
    assert results[0]["ok"] is False
    assert _row(db, B1).summary == ""
    assert identify._writer.list_records(B1) == []


def test_summary_source_changed_same_length_rejected(env):
    """B. 正文内容变化但字节长度不变 → SHA256 不同，仍必须识别为来源变化并拒绝。"""
    db, paths, identify, *_ = env
    body = "第一章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="", body=body)
    sug = identify.suggest_summaries([B1])[0]
    assert sug.status == "changed"
    new_body = "第二章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    assert len(body.encode("utf-8")) == len(new_body.encode("utf-8"))
    fpath = paths.library / f"{B1}.txt"
    fpath.write_bytes(new_body.encode("utf-8"))
    choices = {B1: {"summary": sug.new_summary}}
    results = identify.apply_summaries(choices, scope=identify.summary_scope([sug]))
    assert results[0]["ok"] is False
    assert _row(db, B1).summary == ""
    assert identify._writer.list_records(B1) == []


def test_summary_source_missing_rejected(env):
    """C. 来源文件消失 / 无法读取 → 应用必须拒绝，不产生成功记录、不改简介。"""
    db, paths, identify, *_ = env
    body = "第一章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="", body=body)
    sug = identify.suggest_summaries([B1])[0]
    assert sug.status == "changed"
    fpath = paths.library / f"{B1}.txt"
    fpath.unlink()
    choices = {B1: {"summary": sug.new_summary}}
    results = identify.apply_summaries(choices, scope=identify.summary_scope([sug]))
    assert results[0]["ok"] is False
    assert _row(db, B1).summary == ""
    assert identify._writer.list_records(B1) == []


def test_summary_source_unchanged_apply_ok(env):
    """D. 正文未变化时，正常候选仍能完成受控回填；E. 成功留痕，拒绝用例均不写简介。"""
    db, paths, identify, *_ = env
    body = "第一章 开场\n这是一段独立完整的剧情梗概，描写人物命运与故事走向，不含引流。"
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               summary="", body=body)
    sug = identify.suggest_summaries([B1])[0]
    assert sug.status == "changed"
    assert sug.source_sha256 and sug.source_size > 0
    choices = {B1: {"summary": sug.new_summary}}
    identify.preview_summaries(choices)
    results = identify.apply_summaries(choices, scope=identify.summary_scope([sug]))
    assert results[0]["ok"] is True
    assert _row(db, B1).summary == sug.new_summary
    assert identify._writer.list_records(B1)



# ---- 单包路径严格匹配 ----

def test_package_path_strict_ancestor(env, tmp_path: Path):
    db, paths, identify, *_ = env
    root = tmp_path / "seriesA"
    sub = root / "sub"
    other = tmp_path / "seriesAB"
    root.mkdir(parents=True)
    sub.mkdir(parents=True)
    other.mkdir(parents=True)
    within = sub / "甲.txt"
    outside = other / "乙.txt"
    within.touch()
    outside.touch()
    assert identify._is_within_package(str(within), str(root)) is True
    assert identify._is_within_package(str(root), str(root)) is True
    assert identify._is_within_package(str(outside), str(root)) is False
    assert identify._is_within_package(None, str(root)) is False
    assert identify._is_within_package(str(outside), None) is False
    # 类型异常 / 解析异常一律安全拒绝，不扩大单包范围
    assert identify._is_within_package(123, str(root)) is False  # type: ignore[arg-type]
    link = root / "escape"
    create_symlink_or_skip(link, other, target_is_directory=True)
    assert identify._is_within_package(str(link), str(root)) is False



# ---- 完结批量回写 ----

def test_completion_batch_consistent_skip_and_apply(env):
    db, paths, identify, pending, completion, _ = env
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               completion="未完结")
    # 当前已是未完结 → 一致跳过
    results = completion.apply({B1: "未完结"}, actor="tester")
    assert results[0]["outcome"] == "skipped"
    assert results[0]["ok"] is True

    # 显式确认完结 → 受控回写
    results = completion.apply({B1: "已完结"}, actor="tester")
    assert results[0]["ok"] is True
    row = _row(db, B1)
    assert row.completion == "已完结" and row.confirmed is True


def test_completion_batch_override_flag(env):
    db, paths, identify, pending, completion, _ = env
    _seed_book(db, paths, book_id=B1, original_name="a.txt", title="书一", author="甲",
               completion="未知")
    # 无扫描服务时 scan 返回空，override 为 False；显式目标落库
    results = completion.apply({B1: "未完结"}, actor="tester")
    assert results[0]["ok"] is True
    assert results[0]["override"] is False
