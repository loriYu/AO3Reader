"""NCM2-P3-3-R2：番外检测单次流式扫描隔离测试。

覆盖：
- 同一本资料番外扫描只打开一次、顺序读完全部字节，不重复整本解码；
- 大文件只保留末 20 章标题与尾部 2000 字符，不累计完整正文；
- UTF-8 / GB18030 编码探测与增量解码回归；
- 缺失 / 空文件保守降级，返回空样本，不伪造章节标题或尾部；
- 待整理 IdentifyService 对同一本书只调用一次 ``scan_extra``。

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


def _big_body(chapter_count: int, para: str) -> str:
    parts: list[str] = []
    for i in range(1, chapter_count + 1):
        parts.append(f"第{i}章 开场")
        parts.append(para)
    return "\n".join(parts)


@pytest.fixture()
def scan_env(tmp_path: Path):
    paths = _Paths(tmp_path)
    db = Database(tmp_path / "r2.db")
    db.create_all()
    yield db, paths
    db.close()


def test_scan_single_open_reads_full_body_once(scan_env, monkeypatch: pytest.MonkeyPatch):
    db, paths = scan_env
    body = _big_body(25, "正文段落内容，铺陈情节与人物对话，推进情节发展。" * 10)
    _seed(db, paths, book_id=B1, body=body)
    svc = PreviewService(db, paths)

    opens = {"n": 0, "reads": 0, "bytes": 0}
    real_open = pathlib.Path.open

    class _CountingFile:
        def __init__(self, f):
            self._f = f

        def read(self, n=-1):
            data = self._f.read(n)
            opens["reads"] += 1
            opens["bytes"] += len(data)
            return data

        def __enter__(self):
            self._f.__enter__()
            return self

        def __exit__(self, *args):
            self._f.__exit__(*args)

    def counting_open(self, mode="r", *a, **k):
        opens["n"] += 1
        return _CountingFile(real_open(self, mode, *a, **k))

    monkeypatch.setattr(pathlib.Path, "open", counting_open)

    titles, tail, _ = svc.scan_extra(B1)

    # 同一本资料只打开一次；全部字节被顺序读完，没有第二遍整本读取。
    assert opens["n"] == 1
    assert opens["bytes"] == len(body.encode("utf-8"))
    # 章节标题有界保留末 20 条，顺序与原文一致。
    assert len(titles) == 20
    assert titles[0] == "第6章 开场"
    assert titles[-1] == "第25章 开场"
    assert "番外" not in "\n".join(titles)
    assert tail == body[-2000:]


def test_scan_big_file_keeps_last_20_titles_and_tail(scan_env):
    db, paths = scan_env
    body = _big_body(60, "正文段落内容，铺陈情节与人物对话，推进情节发展。" * 12)
    _seed(db, paths, book_id=B1, body=body)
    svc = PreviewService(db, paths)

    titles, tail, _ = svc.scan_extra(B1)

    # 章节标题有界保留末 20 条，顺序与原文一致；末 20 章切片由 detect_extra 完成。
    assert len(titles) == 20
    assert titles[-20] == "第41章 开场"
    assert titles[-1] == "第60章 开场"
    assert len(tail) <= 2000
    assert tail == body[-2000:]


def test_scan_gb18030_chapter_title_decoded(scan_env):
    db, paths = scan_env
    body = "第一章 山河故人\n山海之间，故人来信。" * 20
    _seed(db, paths, book_id=B1, body=body, encoding="gb18030")
    svc = PreviewService(db, paths)

    titles, tail, _ = svc.scan_extra(B1)

    assert "第一章 山河故人" in titles
    assert "故人来信" in tail


def test_scan_utf8_titles_and_tail(scan_env):
    db, paths = scan_env
    body = _big_body(8, "剧情铺陈段落，推进人物对话与情节发展。" * 8)
    _seed(db, paths, book_id=B1, body=body)
    svc = PreviewService(db, paths)

    titles, tail, _ = svc.scan_extra(B1)

    assert len(titles) == 8
    assert tail == body[-2000:]


def test_scan_missing_file_conservative(scan_env):
    db, paths = scan_env
    body = _big_body(5, "剧情铺陈段落。" * 8)
    _seed(db, paths, book_id=B1, body=body)
    (paths.library / f"{B1}.txt").unlink()
    svc = PreviewService(db, paths)

    assert svc.scan_extra(B1) == ([], "", "")


def test_scan_empty_file_conservative(scan_env):
    db, paths = scan_env
    _seed(db, paths, book_id=B1, body="")
    svc = PreviewService(db, paths)

    assert svc.scan_extra(B1) == ([], "", "")


def test_identify_service_calls_scan_extra_once(scan_env):
    db, paths = scan_env
    body = _big_body(25, "剧情铺陈段落，推进情节发展。" * 10)
    _seed(db, paths, book_id=B1, body=body)
    guard = __import__("ncm2.core.path_guard", fromlist=["PathGuard"]).PathGuard(
        [paths.library, paths.archive, paths.temp],
    )
    ctx = SecurityContext(mode="local", authorization="rw")
    entry = ProtectedOperationEntry(
        guard, HashService(), PermitIssuer(ctx), ctx, paths.temp,
        database=db, isolated_test=True,
    )
    writer = LibraryWriter(db, entry)
    preview = PreviewService(db, paths)
    identify = IdentifyService(db, writer, preview_service=preview)

    calls: list[str] = []
    real_scan = preview.scan_extra

    def spy_scan(book_id: str):
        calls.append(book_id)
        return real_scan(book_id)

    preview.scan_extra = spy_scan  # type: ignore[method-assign]

    sug = identify.suggest(book_ids=[B1])[0]

    # 待整理链路对同一本书只走一次读取入口；番外线索来自这次扫描。
    assert calls == [B1]
    assert sug.has_extra is False
