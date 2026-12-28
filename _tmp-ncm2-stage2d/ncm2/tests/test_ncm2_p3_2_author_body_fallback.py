"""NCM2-P3-2 缺口 A：正文首段作者兜底服务接线隔离测试。

经真实生产链路装配隔离 SQLite + 虚构夹具：``IdentifyService`` / ``PreviewService`` /
``LibraryWriter`` / 准入审计；验证文件名未认出作者时复用只读预览通道兜底正文首段
「作者：xxx」，预览失败 / 不可读时保守降级，不猜测、不改正文与数据库。

边界：章标题 / 卷号不入作者的 ``SUSPECT_AUTHOR_RE`` 属下一批缺口 B 迁入范围，
本批不新增该保护；本批只校验 ``author_from_body`` 既有合法性口径。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.core.path_guard import PathGuard  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library.identify_service import IdentifyService  # noqa: E402
from ncm2.library.models import CHANGE_OK  # noqa: E402
import ncm2.library.identify_service as identify_service  # noqa: E402
from ncm2.library.orm import BookFileRow, BookRow  # noqa: E402
from ncm2.library.preview_service import PreviewService  # noqa: E402
from ncm2.library.writer import LibraryWriter  # noqa: E402
from ncm2.security.audit_service import AuditService  # noqa: E402
from ncm2.security.entry_point import ProtectedOperationEntry  # noqa: E402
from ncm2.security.issuer import PermitIssuer  # noqa: E402
from ncm2.security.sec_context import SecurityContext  # noqa: E402

B1 = "b30000000000000000000000000001"
B2 = "b30000000000000000000000000002"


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
    return ProtectedOperationEntry(
        guard, HashService(), PermitIssuer(ctx), ctx, tmp / "archive",
        database=db, isolated_test=True,
    )


def _seed(db: Database, paths: _Paths, *, book_id: str, original_name: str,
          title: str, author: str, body: str, missing_file: bool = False) -> None:
    fpath = paths.library / f"{book_id}.txt"
    raw = body.encode("utf-8")
    if not missing_file:
        fpath.write_bytes(raw)
    sha = HashService.hash_bytes(raw)
    now = datetime.now()
    with db.session() as s:
        s.add(BookRow(
            book_id=book_id, title=title, author=author, sort_title=title,
            sort_author=author, summary="", tags="", series="",
            completion="未知", rating=0, confirmed=True, needs_confirm=False,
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
    writer = LibraryWriter(db, _make_entry(tmp_path, db))
    preview = PreviewService(db, paths)
    identify = IdentifyService(db, writer, preview_service=preview)
    yield db, paths, identify, writer
    db.close()


def _row(db: Database, book_id: str) -> BookRow:
    with db.session() as s:
        return s.get(BookRow, book_id)


def _scope(preview) -> dict[str, str]:
    return {e.book_id: e.expected_updated_at for e in preview.entries if e.status == CHANGE_OK}


# ---- 只读建议：正文首段兜底 ----

def test_body_author_adopted_when_filename_has_none(env):
    db, paths, identify, _ = env
    body = "作者：指尖的咏叹调\n第一章 开场\n这是一段足够长的剧情正文，推进情节。"
    _seed(db, paths, book_id=B1, original_name="三体.txt", title="", author="", body=body)

    sug = identify.suggest(book_ids=[B1])[0]
    assert sug.proposed_author == "指尖的咏叹调"
    assert sug.author_source == "正文首段"
    # 只读：原始行未被改动
    assert _row(db, B1).author == ""


def test_filename_author_not_overridden_by_body(env):
    db, paths, identify, _ = env
    body = "作者：另一个路人\n第一章 开场\n正文推进情节。"
    _seed(db, paths, book_id=B1, original_name="三体 - 刘慈欣.txt",
          title="", author="", body=body)

    sug = identify.suggest(book_ids=[B1])[0]
    assert sug.proposed_author == "刘慈欣"
    assert sug.author_source != "正文首段"


def test_db_author_not_overridden_by_body(env):
    # 文件名无作者、数据库已有作者：正文首段不同作者不得覆盖库内原值
    db, paths, identify, _ = env
    body = "作者：另一个路人\n第一章 开场\n正文推进情节。"
    _seed(db, paths, book_id=B1, original_name="三体.txt", title="",
          author="已有作者", body=body)

    sug = identify.suggest(book_ids=[B1])[0]
    assert sug.proposed_author == "已有作者"
    assert sug.author_source != "正文首段"


def test_preview_failure_keeps_db_author(env):
    # 数据库已有作者、正文预览失败：安全降级，保留库内作者，不产生虚假作者
    db, paths, identify, _ = env
    _seed(db, paths, book_id=B1, original_name="三体.txt", title="",
          author="已有作者", body="作者：不该被读到的人\n正文。", missing_file=True)

    sug = identify.suggest(book_ids=[B1])[0]
    assert sug.proposed_author == "已有作者"


def test_body_fallback_not_called_when_db_author_present(env, monkeypatch):
    # 数据库已有作者时，正文兜底分支不得被调用（间谍记录调用次数）
    db, paths, identify, _ = env
    body = "作者：另一个路人\n第一章 开场\n正文推进情节。"
    _seed(db, paths, book_id=B1, original_name="三体.txt", title="",
          author="已有作者", body=body)

    calls: list[str] = []

    def spy(text: str) -> str:
        calls.append(text)
        return "间谍作者"

    monkeypatch.setattr(identify_service, "author_from_body", spy)
    sug = identify.suggest(book_ids=[B1])[0]

    assert sug.proposed_author == "已有作者"
    assert calls == []


def test_body_without_author_keeps_original(env):
    db, paths, identify, _ = env
    body = "第一章 开场\n这是一段足够长的剧情正文，描写人物与场景。"
    _seed(db, paths, book_id=B1, original_name="三体.txt", title="", author="", body=body)

    sug = identify.suggest(book_ids=[B1])[0]
    assert sug.proposed_author == ""
    assert sug.author_source == "文件名"


def test_invalid_author_candidates_rejected(env):
    db, paths, identify, _ = env
    # 简介小标题 / 纯数字 / 括号标签 / 超长作者：既有合法性口径一律拒绝
    # 简介小标题 / 纯数字 / 超长作者：既有合法性口径一律拒绝；
    # 括号标签会被切分剥离，不属于拒绝情形。
    cases = [
        "作者：简介：这是一段文案\n第一章 开场\n正文。",
        "作者：12345\n第一章 开场\n正文。",
        "作者：" + "超长作者名" * 6 + "\n第一章 开场\n正文。",
    ]
    for idx, body in enumerate(cases):
        book_id = f"b300000000000000000000000000{idx:02d}"
        _seed(db, paths, book_id=book_id, original_name="三体.txt",
              title="", author="", body=body)
        sug = identify.suggest(book_ids=[book_id])[0]
        assert sug.proposed_author == "", body


def test_preview_failure_degrades_conservatively(env):
    db, paths, identify, _ = env
    # 文件记录指向不存在的路径：预览不可读，保守保留原作者，不产生虚假作者
    _seed(db, paths, book_id=B1, original_name="三体.txt", title="", author="",
          body="作者：不该被读到的人\n正文。", missing_file=True)

    sug = identify.suggest(book_ids=[B1])[0]
    assert sug.proposed_author == ""
    assert sug.author_source == "文件名"
    assert _row(db, B1).author == ""


def test_suggest_readonly_no_db_mutation(env):
    db, paths, identify, _ = env
    body = "作者：指尖的咏叹调\n第一章 开场\n正文推进情节。"
    _seed(db, paths, book_id=B1, original_name="三体.txt", title="", author="", body=body)
    before_title, before_author = _row(db, B1).title, _row(db, B1).author

    identify.suggest(book_ids=[B1])

    row = _row(db, B1)
    assert row.title == before_title and row.author == before_author


# ---- 受控预览 → 应用 → 重启读取 → 撤销（既有 writer / 准入 / 乐观并发链路）----

def test_preview_apply_reopen_undo_body_author(env):
    db, paths, identify, writer = env
    body = "作者：指尖的咏叹调\n第一章 开场\n这是一段足够长的剧情正文，推进情节。"
    _seed(db, paths, book_id=B1, original_name="三体.txt", title="", author="", body=body)

    sug = identify.suggest(book_ids=[B1])[0]
    choices = {B1: {"title": sug.proposed_title, "author": sug.proposed_author}}
    preview = identify.preview(choices)
    scope = _scope(preview)
    results = identify.apply(choices, scope=scope)
    assert results[0]["ok"] is True

    row = _row(db, B1)
    assert row.title == sug.proposed_title and row.author == "指尖的咏叹调"

    # 重启重读：新会话读到一致值
    with db.session() as s2:
        r2 = s2.get(BookRow, B1)
        assert r2.author == "指尖的咏叹调"

    records = writer.list_records(B1)
    assert records
    undo = identify.undo(records[0].op_id)
    assert undo.ok is True
    assert _row(db, B1).author == ""
