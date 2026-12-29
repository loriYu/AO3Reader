"""NCM2-P3-3-R4：超长无换行行跨块丢弃状态隔离测试。

覆盖：
- 超长行跨多个读取块时，丢弃状态持续到换行；行内后缀伪装成章节标题不得被识别；
- 超长行换行后，下一条真实短章节标题正常识别；块边界恰好换行时正确恢复；
- 正常短标题跨读取块仍识别；CRLF / LF / EOF 无换行边界；
- pending 单行缓存峰值不超过 256 字符（测试钩子 `last_pending_max`）；
- IdentifyService.suggest 整体文件打开次数仍为 1。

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


class _Paths:
    def __init__(self, root: Path):
        self.root = root
        self.library = root / "library"
        self.archive = root / "archive"
        self.temp = root / "temp"
        for p in (self.library, self.archive, self.temp):
            p.mkdir(parents=True, exist_ok=True)


def _seed(db: Database, paths: _Paths, *, book_id: str, body: str,
          encoding: str = "utf-8") -> None:
    fpath = paths.library / f"{book_id}.txt"
    raw = body.encode(encoding)
    fpath.write_bytes(raw)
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
            source_path=str(fpath), sha256=sha, size=len(raw),
            original_name="未命名.txt", chars=len(body), chapter_count=1,
            last_chapter="第一章", created_at=now, updated_at=now,
        ))


@pytest.fixture()
def env(tmp_path: Path):
    paths = _Paths(tmp_path)
    db = Database(tmp_path / "r4.db")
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


def _small_chunks(monkeypatch: pytest.MonkeyPatch) -> None:
    # 把后续读取块压到很小，迫使章节标题 / 超长行跨多个块边界。
    monkeypatch.setattr("ncm2.library.preview_service.SCAN_READ_CHUNK", 64)


def test_long_line_spanning_chunks_suffix_not_matched(env, monkeypatch: pytest.MonkeyPatch):
    db, paths = env
    _small_chunks(monkeypatch)
    # 超长前缀（>256 字符）跨块；同一行后缀伪装成章节标题，换行前不得被识别。
    long_prefix = "正文长段落，铺陈情节与人物对话，推进情节发展。" * 20
    body = long_prefix + "第一章 伪装标题\n第二章 真实标题\n正文段落内容。" * 6
    _seed(db, paths, book_id=B1, body=body)

    svc = PreviewService(db, paths)
    titles, tail, head = svc.scan_extra(B1)

    assert "第一章 伪装标题" not in titles
    # 超长行换行后，下一条真实短标题正常识别（同链路显式断言）。
    assert titles and all("第二章" in t for t in titles)
    assert svc.last_pending_max <= 256
    assert head and tail


def test_long_line_recovers_after_boundary_newline(env, monkeypatch: pytest.MonkeyPatch):
    db, paths = env
    _small_chunks(monkeypatch)
    long_line = "正文长段落，铺陈情节与人物对话。" * 25
    body = long_line + "\n第三章 边界恢复标题\n正文段落内容。" * 6
    _seed(db, paths, book_id=B1, body=body)

    svc = PreviewService(db, paths)
    titles, _, _ = svc.scan_extra(B1)

    assert "第三章 边界恢复标题" in titles
    assert svc.last_pending_max <= 256


def test_short_title_spanning_chunk_recognized(env, monkeypatch: pytest.MonkeyPatch):
    db, paths = env
    _small_chunks(monkeypatch)
    body = "剧情段落铺陈，推进人物对话。" * 20 + "\n第四章 跨块标题\n正文段落内容。" * 6
    _seed(db, paths, book_id=B1, body=body)

    svc = PreviewService(db, paths)
    titles, _, _ = svc.scan_extra(B1)

    assert "第四章 跨块标题" in titles
    assert svc.last_pending_max <= 256


def test_crlf_boundary(env, monkeypatch: pytest.MonkeyPatch):
    db, paths = env
    _small_chunks(monkeypatch)
    body = "\r\n".join(["第五章 回车标题", "正文段落内容。" * 10])
    _seed(db, paths, book_id=B1, body=body)

    titles, _, _ = PreviewService(db, paths).scan_extra(B1)
    assert "第五章 回车标题" in titles


def test_eof_without_trailing_newline(env, monkeypatch: pytest.MonkeyPatch):
    db, paths = env
    _small_chunks(monkeypatch)
    body = "第六章 末尾标题\n正文段落内容。" * 6  # 末尾无换行
    _seed(db, paths, book_id=B1, body=body)

    titles, _, _ = PreviewService(db, paths).scan_extra(B1)
    assert "第六章 末尾标题" in titles


def test_suggest_opens_file_once(env, monkeypatch: pytest.MonkeyPatch):
    db, paths = env
    body = "\n".join(
        [f"第{i}章 开场" for i in range(1, 12)] + ["正文收尾段落。" * 10]
    )
    _seed(db, paths, book_id=B1, body=body)
    identify = _identify(db, paths)

    opens: list[str] = []
    real_open = pathlib.Path.open

    def counting_open(self, mode="r", *a, **k):
        opens.append(str(self))
        return real_open(self, mode, *a, **k)

    monkeypatch.setattr(pathlib.Path, "open", counting_open)

    sug = identify.suggest(book_ids=[B1])[0]

    assert len(opens) == 1
    assert sug.readable
