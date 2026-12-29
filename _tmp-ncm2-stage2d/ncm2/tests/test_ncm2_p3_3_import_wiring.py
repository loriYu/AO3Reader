"""NCM2-P3-3：五组头部规则接入 TXT 导入期 / 待整理识别链路隔离测试。

装配隔离 SQLite + 虚构夹具，走真实生产链路：

- 导入期 :class:`IngestService`：正文规则抽出的标题 / 作者进入落库元数据；文件名 /
  sidecar 已有值受保护，正文候选不覆盖；无效作者（章标题 / 书名号 / 小标题 / 超长）
  被拒绝；
- 待整理 :class:`IdentifyService`：正文规则作者被建议采纳；库内已有作者不被覆盖。

全程只读隔离库 / 隔离资料目录，不连正式库、正式资料目录或云端。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from sqlalchemy import select  # noqa: E402

from ncm2.config import Ncm2Paths  # noqa: E402
from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.core.path_guard import PathGuard  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library.ingest import IngestService  # noqa: E402
from ncm2.library.orm import BookFileRow, BookRow  # noqa: E402
from ncm2.library.preview_service import PreviewService  # noqa: E402
from ncm2.library.identify_service import IdentifyService  # noqa: E402
from ncm2.library.writer import LibraryWriter  # noqa: E402
from ncm2.security.entry_point import ProtectedOperationEntry  # noqa: E402
from ncm2.security.issuer import PermitIssuer  # noqa: E402
from ncm2.security.sec_context import SecurityContext  # noqa: E402


# --------------------------------------------------------------------------
# 导入期链路夹具
# --------------------------------------------------------------------------

def _paths(tmp_path: Path) -> Ncm2Paths:
    return Ncm2Paths(
        root=tmp_path, library=tmp_path / "Library", archive=tmp_path / "Archive",
        temp=tmp_path / "Temp", db_dir=tmp_path / "Database",
        db_path=tmp_path / "Database" / "ncm2.db", logs=tmp_path / "logs",
    )


def _write(paths: Ncm2Paths, rel: str, text: str) -> Path:
    p = paths.library / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))
    return p


def _body(head: str = "") -> str:
    return (head + "正文段落内容，铺陈情节与人物对话，推进情节发展。" * 30)


@pytest.fixture()
def ingest_env(tmp_path: Path):
    paths = _paths(tmp_path)
    paths.ensure_dirs()
    db = Database(paths.db_path)
    db.create_all()
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    hs = HashService()
    ctx = SecurityContext(mode="local", authorization="rw")
    entry = ProtectedOperationEntry(guard, hs, PermitIssuer(ctx), ctx, paths.temp,
                                    database=db, isolated_test=True)
    svc = IngestService(db, guard, paths, hash_service=hs)
    yield db, svc, paths
    db.close()


def _count(db: Database, model: type) -> int:
    with db.session() as s:
        return len(s.scalars(select(model)).all())


# ---- 导入期：正文规则标题 / 作者采纳 ----

def test_import_body_author_adopted(ingest_env):
    db, svc, paths = ingest_env
    body = _body("作者：林晚照\n")
    _write(paths, "未命名资料.txt", body)

    report = svc.import_paths([str(paths.library)])
    assert report.total == 1
    it = report.items[0]
    # 文件名解析出的 stem 标题优先于正文规则标题（对齐 N1 identify 优先级）；
    # 文件名无作者时，正文规则作者被采纳。
    assert it.title == "未命名资料"
    assert it.author == "林晚照"
    assert _count(db, BookRow) == 1
    assert _count(db, BookFileRow) == 1


def test_import_filename_author_not_overridden(ingest_env):
    db, svc, paths = ingest_env
    body = _body("作者：另一个路人\n")
    _write(paths, "林晚照-河上月色.txt", body)

    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    # 文件名已有作者，正文作者不得覆盖。
    assert it.author == "林晚照"
    assert _count(db, BookRow) == 1


def test_import_sidecar_title_not_overridden(ingest_env):
    db, svc, paths = ingest_env
    body = _body("书名：正文里的别的书名\n")
    _write(paths, "未命名资料.txt", body)
    (paths.library / "未命名资料.json").write_text(
        json.dumps({"title": "sidecar 给定书名", "author": "林晚照"}, ensure_ascii=False),
        encoding="utf-8",
    )

    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.title == "sidecar 给定书名"
    assert it.author == "林晚照"


def test_import_invalid_body_author_rejected(ingest_env):
    db, svc, paths = ingest_env
    # N1 parse_txt 作者核验：章标题 / 书名号 / 小标题 / 超长作者一律拒绝，留空待人工。
    # 纯数字作者属 N2 识别引擎合法性闸门范围，由待整理链路测试覆盖，不在本批 ingest 口径内。
    for idx, head in enumerate([
        "作者：简介：这是一段文案\n",
        "作者：第4章 与金漪合作\n",
        "作者：《三体》\n",
        "作者：" + "超长作者名" * 6 + "\n",
    ]):
        _write(paths, f"样本{idx}.txt", _body(head))
    report = svc.import_paths([str(paths.library)])
    authors = {it.author for it in report.items}
    assert authors == {""}


def test_import_zhu_line_author_adopted(ingest_env):
    db, svc, paths = ingest_env
    body = _body("东野圭吾 著\n")
    _write(paths, "白夜行.txt", body)

    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.author == "东野圭吾"


def test_import_body_title_candidate_retained_when_sidecar_present(ingest_env):
    db, svc, paths = ingest_env
    body = _body("书名：正文规则抽出的书名\n")
    _write(paths, "未命名资料.txt", body)
    (paths.library / "未命名资料.json").write_text(
        json.dumps({"title": "sidecar 给定书名", "author": "林晚照"}, ensure_ascii=False),
        encoding="utf-8",
    )

    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    # sidecar 标题优先；正文规则标题作为独立候选保留，不覆盖最终 title。
    assert it.title == "sidecar 给定书名"
    assert it.meta_title == "正文规则抽出的书名"


def test_import_body_title_candidate_retained_under_filename(ingest_env):
    db, svc, paths = ingest_env
    body = _body("书名：正文规则抽出的书名\n")
    _write(paths, "未命名资料.txt", body)

    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    # 文件名 stem 标题优先（对齐 N1 优先级）；正文规则标题候选保留在 meta_title。
    assert it.title == "未命名资料"
    assert it.meta_title == "正文规则抽出的书名"


def test_import_no_body_title_meta_empty(ingest_env):
    db, svc, paths = ingest_env
    body = _body("作者：林晚照\n")
    _write(paths, "未命名资料.txt", body)

    report = svc.import_paths([str(paths.library)])
    it = report.items[0]
    assert it.meta_title == ""


# --------------------------------------------------------------------------
# 待整理链路夹具
# --------------------------------------------------------------------------

B1 = "b30000000000000000000000000001"


class _Paths:
    def __init__(self, root: Path):
        self.root = root
        self.library = root / "library"
        self.archive = root / "archive"
        self.temp = root / "temp"
        for p in (self.library, self.archive, self.temp):
            p.mkdir(parents=True, exist_ok=True)


def _seed(db: Database, paths: _Paths, *, book_id: str, original_name: str,
          title: str, author: str, body: str) -> None:
    fpath = paths.library / f"{book_id}.txt"
    raw = body.encode("utf-8")
    fpath.write_bytes(raw)
    sha = HashService.hash_bytes(raw)
    from datetime import datetime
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
def suggest_env(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    paths = _Paths(tmp_path)
    guard = PathGuard([paths.library, paths.archive, paths.temp])
    ctx = SecurityContext(mode="local", authorization="rw")
    entry = ProtectedOperationEntry(
        guard, HashService(), PermitIssuer(ctx), ctx, tmp_path / "archive",
        database=db, isolated_test=True,
    )
    writer = LibraryWriter(db, entry)
    preview = PreviewService(db, paths)
    identify = IdentifyService(db, writer, preview_service=preview)
    yield db, paths, identify
    db.close()


def test_suggest_body_rule_author_adopted(suggest_env):
    db, paths, identify = suggest_env
    body = "作者：林晚照\n第一章 开场\n这是一段足够长的剧情正文，推进情节发展。"
    _seed(db, paths, book_id=B1, original_name="未命名.txt", title="", author="", body=body)

    sug = identify.suggest(book_ids=[B1])[0]
    assert sug.proposed_author == "林晚照"
    assert sug.author_source == "正文首段"
    # 只读：库内原始作者未被改动。
    with db.session() as s:
        assert s.get(BookRow, B1).author == ""


def test_suggest_db_author_protected(suggest_env):
    db, paths, identify = suggest_env
    body = "作者：另一个路人\n第一章 开场\n这是一段足够长的剧情正文，推进情节发展。"
    _seed(db, paths, book_id=B1, original_name="未命名.txt", title="",
          author="已有作者", body=body)

    sug = identify.suggest(book_ids=[B1])[0]
    assert sug.proposed_author == "已有作者"
    assert sug.author_source != "正文首段"


def _chapter_body(chapters: list[str], tail: str) -> str:
    parts: list[str] = []
    for title in chapters:
        parts.append(title)
        parts.append("正文段落内容，铺陈情节与人物对话，推进情节发展。" * 12)
    parts.append(tail)
    return "\n".join(parts)


def test_suggest_extra_in_last_20_chapters(suggest_env):
    db, paths, identify = suggest_env
    chapters = [f"第{i}章 开场" for i in range(1, 26)]
    chapters[5] = "番外 短篇"  # 末 20 章（index 5..24）内
    body = _chapter_body(chapters, "正文段落收尾，推进情节发展。" * 12)
    _seed(db, paths, book_id=B1, original_name="未命名.txt", title="", author="", body=body)

    # 真实章节标题样本来自只读章节扫描，不是最后一章重复填充。
    titles, _, _ = identify._preview.scan_extra(B1)
    assert len(titles) == 20
    assert "番外 短篇" in titles

    sug = identify.suggest(book_ids=[B1])[0]
    assert sug.has_extra is True


def test_suggest_extra_before_last_20_not_flagged(suggest_env):
    db, paths, identify = suggest_env
    chapters = ["番外 一"] + [f"第{i}章 开场" for i in range(2, 26)]  # index 0，末 20 章之外
    body = _chapter_body(chapters, "正文段落收尾，推进情节发展。" * 12)
    _seed(db, paths, book_id=B1, original_name="未命名.txt", title="", author="", body=body)

    titles, _, _ = identify._preview.scan_extra(B1)
    assert len(titles) == 20
    # 番外标记位于末 20 章之外，已被有界结构淘汰，不在保留标题内。
    assert "番外 一" not in titles

    sug = identify.suggest(book_ids=[B1])[0]
    assert sug.has_extra is False


def test_suggest_extra_in_tail(suggest_env):
    db, paths, identify = suggest_env
    chapters = [f"第{i}章 开场" for i in range(1, 26)]
    body = _chapter_body(chapters, "这一段是外传桥段的收尾文字。" * 12)
    _seed(db, paths, book_id=B1, original_name="未命名.txt", title="", author="", body=body)

    sug = identify.suggest(book_ids=[B1])[0]
    assert sug.has_extra is True


def test_suggest_extra_preview_failure_conservative(suggest_env):
    db, paths, identify = suggest_env
    chapters = [f"第{i}章 开场" for i in range(1, 26)]
    body = _chapter_body(chapters, "正文段落收尾，推进情节发展。" * 12)
    _seed(db, paths, book_id=B1, original_name="未命名.txt", title="", author="", body=body)

    # 本地文件缺失：预览失败，章节样本为空，不得伪造章节列表，也不得误报番外。
    (paths.library / f"{B1}.txt").unlink()
    assert identify._preview.scan_extra(B1) == ([], "", "")

    sug = identify.suggest(book_ids=[B1])[0]
    assert sug.has_extra is False
