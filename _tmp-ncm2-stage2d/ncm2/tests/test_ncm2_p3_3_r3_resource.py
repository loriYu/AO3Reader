"""NCM2-P3-3-R3：扫描资源管理整改隔离测试。

覆盖：
- 章节标题有界保留末 20 条，顺序正确；末 20 章内番外命中 / 之外不误判；
- 超长无换行单行不会撑大 pending 缓存；正常短章节标题跨 64KB 块仍可识别；
- IdentifyService.suggest 对同一本资料整体只打开一次正文文件；同一次读取同时
  产出 head 样例、章节标题与尾部样例；
- UTF-8 / GB18030 / BOM 编码回归；缺失文件 / 守卫拒绝保守降级。

全程 ``tmp_path`` 隔离库 + 隔离资料目录，不连正式库、正式资料目录或云端。
"""

from __future__ import annotations

import pathlib
from datetime import datetime
from pathlib import Path

import pytest

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.core.hash_service import HashService  # noqa: E402
from ncm2.db.database import Database  # noqa: E402
from ncm2.library.identify_service import IdentifyService  # noqa: E402
from ncm2.library.orm import BookFileRow, BookRow  # noqa: E402
from ncm2.library.preview_service import PreviewService  # noqa: E402
from ncm2.security.entry_point import ProtectedOperationEntry  # noqa: E402
from ncm2.security.issuer import PermitIssuer  # noqa: E402
from ncm2.security.sec_context import SecurityContext  # noqa: E402
from ncm2.library.writer import LibraryWriter  # noqa: E402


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


def _seed(db: Database, paths: _Paths, *, book_id: str, body: str,
          encoding: str = "utf-8", source_path: str | None = None) -> None:
    fpath = paths.library / f"{book_id}.txt"
    raw = body.encode(encoding)
    if source_path is None:
        fpath.write_bytes(raw)
        src = str(fpath)
    else:
        src = source_path
    sha = HashService.hash_bytes(raw)
    now = datetime.now()
    with db.session() as s:
        s.add(BookRow(
            book_id=book_id, title="样例", author="", sort_title="样例",
            sort_author="", summary="", tags="", series="",
            completion="未知", rating=0, confirmed=True, needs_confirm=False,
            source_platform="测试", body_cleaned=False, title_flagged=False,
            author_pending=False, created_at=now, updated_at=now,
        ))
        s.add(BookFileRow(
            file_id=f"{book_id}-f1", book_id=book_id,
            source_path=src, sha256=sha, size=len(raw),
            original_name="未命名.txt", chars=len(body), chapter_count=1,
            last_chapter="第一章", created_at=now, updated_at=now,
        ))


def _body(chapters: list[str], tail: str, para: str) -> str:
    parts: list[str] = []
    for title in chapters:
        parts.append(title)
        parts.append(para)
    parts.append(tail)
    return "\n".join(parts)


@pytest.fixture()
def env(tmp_path: Path):
    paths = _Paths(tmp_path)
    db = Database(tmp_path / "r3.db")
    db.create_all()
    yield db, paths
    db.close()


def _identify(db: Database, paths: _Paths) -> IdentifyService:
    guard = __import__("ncm2.core.path_guard", fromlist=["PathGuard"]).PathGuard(
        [paths.library, paths.archive, paths.temp],
    )
    ctx = SecurityContext(mode="local", authorization="rw")
    entry = ProtectedOperationEntry(
        guard, HashService(), PermitIssuer(ctx), ctx, paths.temp,
        database=db, isolated_test=True,
    )
    writer = LibraryWriter(db, entry)
    return IdentifyService(db, writer, preview_service=PreviewService(db, paths))


def test_scan_keeps_last_20_titles_order(env):
    db, paths = env
    chapters = [f"第{i}章 开场" for i in range(1, 61)]
    _seed(db, paths, book_id=B1, body=_body(chapters, "收尾段落。" * 10, "剧情段落。" * 8))
    titles, tail, head = PreviewService(db, paths).scan_extra(B1)

    assert len(titles) == 20
    assert titles[0] == "第41章 开场"
    assert titles[-1] == "第60章 开场"
    assert head
    assert tail


def test_scan_extra_within_last_20_flagged(env):
    db, paths = env
    chapters = [f"第{i}章 开场" for i in range(1, 26)]
    chapters[10] = "番外 短篇"  # index 10，末 20 章之内
    _seed(db, paths, book_id=B1, body=_body(chapters, "正文收尾段落。" * 12, "剧情段落。" * 8))

    sug = _identify(db, paths).suggest(book_ids=[B1])[0]
    assert sug.has_extra is True


def test_scan_extra_outside_last_20_not_flagged(env):
    db, paths = env
    chapters = ["番外 一"] + [f"第{i}章 开场" for i in range(2, 26)]
    long_para = "剧情段落内容，铺陈情节与人物对话，推进情节发展。" * 12
    _seed(db, paths, book_id=B1, body=_body(chapters, "正文收尾段落。" * 12, long_para))

    sug = _identify(db, paths).suggest(book_ids=[B1])[0]
    assert sug.has_extra is False


def test_pending_bounded_on_oversized_single_line(env):
    db, paths = env
    long_line = "正文长段落，铺陈情节与人物对话。" * 80  # 远超章节标题短行上限，无换行
    body = long_line + "\n第一章 章节标题\n正文段落内容。" * 6
    _seed(db, paths, book_id=B1, body=body)

    titles, tail, head = PreviewService(db, paths).scan_extra(B1)

    # 超长单行被按正文行丢弃，不被误判为章节标题；后续短标题仍识别；头尾样例不丢。
    assert all(t == "第一章 章节标题" for t in titles)
    assert len(titles) == 6
    assert head
    assert tail


def test_chapter_title_spanning_chunk(env, monkeypatch: pytest.MonkeyPatch):
    db, paths = env
    # 把读取块压到很小，章节标题必然跨块。
    monkeypatch.setattr(
        "ncm2.library.preview_service.SCAN_READ_CHUNK", 120,
    )
    body = "剧情段落内容，铺陈情节与人物对话。" * 30 + "\n第十章 跨块标题\n正文段落。" * 6
    _seed(db, paths, book_id=B1, body=body)

    titles, tail, head = PreviewService(db, paths).scan_extra(B1)

    assert "第十章 跨块标题" in titles
    assert head and tail


def test_suggest_opens_file_once_and_yields_three_samples(env, monkeypatch: pytest.MonkeyPatch):
    db, paths = env
    chapters = [f"第{i}章 开场" for i in range(1, 12)]
    body = _body(chapters, "收尾段落。" * 10, "剧情段落。" * 8)
    _seed(db, paths, book_id=B1, body=body)
    identify = _identify(db, paths)

    opens: list[str] = []
    real_open = pathlib.Path.open

    def counting_open(self, mode="r", *a, **k):
        opens.append(str(self))
        return real_open(self, mode, *a, **k)

    monkeypatch.setattr(pathlib.Path, "open", counting_open)

    sug = identify.suggest(book_ids=[B1])[0]

    # 统计 suggest 整体文件打开次数：一本资料只打开一次，head / titles / tail 同源。
    assert len(opens) == 1
    assert sug.readable
    assert sug.proposed_title


def test_scan_gb18030_regression(env):
    db, paths = env
    body = "第一章 山河故人\n山海之间，故人来信。" * 20
    _seed(db, paths, book_id=B1, body=body, encoding="gb18030")
    titles, tail, head = PreviewService(db, paths).scan_extra(B1)

    assert "第一章 山河故人" in titles
    assert "故人来信" in tail
    assert head


def test_scan_bom_regression(env):
    db, paths = env
    body = "第一章 山河故人\n正文段落内容。" * 5
    fpath = paths.library / f"{B1}.txt"
    fpath.write_bytes(b"\xef\xbb\xbf" + body.encode("utf-8"))
    _seed(db, paths, book_id=B1, body=body)

    titles, tail, head = PreviewService(db, paths).scan_extra(B1)
    assert "第一章 山河故人" in titles
    assert not head.startswith("\ufeff")


def test_scan_missing_file_conservative(env):
    db, paths = env
    _seed(db, paths, book_id=B1, body="剧情段落。" * 10)
    (paths.library / f"{B1}.txt").unlink()

    assert PreviewService(db, paths).scan_extra(B1) == ([], "", "")


def test_scan_guard_reject_conservative(env):
    db, paths = env
    outside = str(paths.root / "outside.txt")
    _seed(db, paths, book_id=B1, body="剧情段落。" * 10, source_path=outside)

    assert PreviewService(db, paths).scan_extra(B1) == ([], "", "")
