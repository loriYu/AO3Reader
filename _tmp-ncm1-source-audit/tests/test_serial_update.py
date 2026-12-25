"""连载更新（书名里的「更N」）：识别、待定列表、逐本保留、书库列、云端覆盖判断。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import ContentKind, LocationKind  # noqa: E402
from novelcloud.core.safety import Safety  # noqa: E402
from novelcloud.db.models import Book, BookContent, BookFile, FileLocation  # noqa: E402
from novelcloud.db.session import Database  # noqa: E402
from novelcloud.modules.identify import parse_filename  # noqa: E402
from novelcloud.modules.library import LibraryService, serial_prefer_old  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402


@pytest.fixture()
def env(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    cfg = Config({"data_root": str(data), "min_free_gb": 0.2}, path=tmp_path / "config.json")
    cfg.save()
    cfg.ensure_dirs()
    db = Database(cfg.db_path)
    db.create_all()
    lib = LibraryService(db, RuleStore(cfg.dir("database") / "rules.json"))
    lib.library_root = cfg.dir("library")
    safety = Safety(cfg, db)

    class _Ctx:
        pass

    ctx = _Ctx()
    ctx.config = cfg
    ctx.db = db
    ctx.library = lib
    ctx.safety = safety
    ctx.library_root = cfg.dir("library")
    yield ctx
    db.close()


@pytest.fixture(scope="module")
def rules(tmp_path_factory):
    return RuleStore(tmp_path_factory.mktemp("rules") / "rules.json")


# ---------- 识别 ----------
@pytest.mark.parametrize("name,seq", [
    ("[1v1 更9]《请抬头看向我（bdsm）》作者：无所试试.txt", 9),
    ("[1v1 更10]《契约情敌（ABO）》作者：keyi.txt", 10),
    ("【更11】《某某》作者：某甲.txt", 11),
    ("《某某》 更新至12 作者：某甲.txt", 12),
    ("某某 更十二.txt", 12),
])
def test_update_seq_parsed(rules, name, seq):
    assert parse_filename(name, rules).update_seq == seq


@pytest.mark.parametrize("name", [
    "《刑侦档案》作者：清韵小尸.txt",
    "《完结文》[全本] 作者：某某.txt",
])
def test_no_seq_for_normal_names(rules, name):
    assert parse_filename(name, rules).update_seq == 0


def test_update_seq_means_unfinished(rules):
    parse = parse_filename("[1v1 更10]《契约情敌（ABO）》作者：keyi.txt", rules)
    assert parse.completion == "未完结"
    assert "连载中" in parse.status_tags
    assert "更" in (parse.completion_source or "")


def test_seq_and_complete_conflict_needs_confirm(rules):
    parse = parse_filename("《某某》 更5 已完结 作者：某甲.txt", rules)
    assert parse.update_seq == 5
    assert parse.needs_confirm
    assert any("状态冲突" in r for r in parse.reasons)


# ---------- 待定列表 / 逐本保留 ----------
def _make_serial_book(ctx, title="契约情敌", author="keyi", cur_seq=10, new_seq=12):
    root = Path(ctx.library_root)
    home = root / title
    home.mkdir(parents=True, exist_ok=True)
    old = home / f"{title}-{author}.txt"
    old.write_text("正文" * 100, encoding="utf-8")
    pending_dir = home / "待确认版本"
    pending_dir.mkdir(parents=True, exist_ok=True)
    new = pending_dir / f"{title}-{author}.txt"
    new.write_text("正文" * 140, encoding="utf-8")

    with ctx.db.session() as s:
        book = Book(title=title, author=author, completion="未完结",
                    update_seq=cur_seq, update_source="文件名（更N）")
        s.add(book)
        s.flush()
        content = BookContent(book_id=book.book_id, kind=ContentKind.MAIN)
        s.add(content)
        s.flush()
        cur = BookFile(content_id=content.content_id, format="txt", is_current=True,
                       current_name=old.name, original_name=old.name, size=old.stat().st_size,
                       chars=1400, chapter_count=8, update_seq=cur_seq)
        alt = BookFile(content_id=content.content_id, format="txt", is_current=False,
                       current_name=new.name, original_name=new.name, size=new.stat().st_size,
                       chars=2000, chapter_count=11, update_seq=new_seq,
                       compare_note="版本差异")
        s.add_all([cur, alt])
        s.flush()
        s.add(FileLocation(file_id=cur.file_id, kind=LocationKind.LOCAL, path=str(old), state="local"))
        s.add(FileLocation(file_id=alt.file_id, kind=LocationKind.LOCAL, path=str(new), state="local"))
        return {"book_id": book.book_id, "cur": cur.file_id, "alt": alt.file_id,
                "old_path": old, "new_path": new}


def test_serial_update_pending(env):
    info = _make_serial_book(env)
    rows = env.library.serial_update_pending()
    assert len(rows) == 1
    row = rows[0]
    assert row["book_id"] == info["book_id"]
    assert row["cur_seq"] == 10 and row["new_seq"] == 12
    assert row["new_chars"] > row["cur_chars"]
    assert "建议采用新版" in row["verdict"]


def test_serial_update_pending_ignores_older(env):
    info = _make_serial_book(env, cur_seq=12, new_seq=11)
    assert env.library.serial_update_pending() == []


def test_pending_when_old_book_has_no_seq(env):
    # 老版本文件名里没写「更N」（update_seq=0），新导入带了更12 —— 也要认成更新
    info = _make_serial_book(env, cur_seq=0, new_seq=12)
    rows = env.library.serial_update_pending()
    assert len(rows) == 1
    assert rows[0]["cur_seq"] == 0 and rows[0]["new_seq"] == 12


def test_old_version_more_chars_prefers_old():
    # 旧版没写更号，新版字数反而少（哪怕只少一点）→ 默认留旧版
    row = {"cur_seq": 0, "cur_chars": 115460, "cur_chapter": 300,
           "new_chars": 110093, "new_chapter": 237}
    assert serial_prefer_old(row) is True


def test_old_version_more_chapters_prefers_old():
    # 字数相同但旧版章节更多 → 先留旧版
    row = {"cur_seq": 0, "cur_chars": 50000, "cur_chapter": 120,
           "new_chars": 50000, "new_chapter": 116}
    assert serial_prefer_old(row) is True


def test_new_more_chars_but_fewer_chapters_still_prefers_new():
    # 新字数明显更多、只是章节少几章，可能只是并章，仍默认新版
    row = {"cur_seq": 0, "cur_chars": 49745, "cur_chapter": 60,
           "new_chars": 67184, "new_chapter": 56}
    assert serial_prefer_old(row) is False


def test_known_seq_still_prefers_new_even_if_shorter():
    # 旧版有明确更号时以更号为准，不因字数少就改默认
    row = {"cur_seq": 10, "cur_chars": 50000, "cur_chapter": 100,
           "new_chars": 48000, "new_chapter": 98}
    assert serial_prefer_old(row) is False


def test_completion_update_prefers_new_even_if_shorter():
    # 未完结 → 已完结是定版，不按字数多少默认留旧版
    row = {"cur_seq": 0, "cur_chars": 50000, "cur_chapter": 100,
           "new_chars": 48000, "new_chapter": 98, "is_completion_update": True}
    assert serial_prefer_old(row) is False


def test_scan_same_books_groups_title_core(env):
    from novelcloud.db.models import Book
    with env.db.session() as s:
        s.add_all([
            Book(title="折枝（双性）", author="甲"),
            Book(title="折枝", author="乙"),
            Book(title="完全不相干", author="甲"),
        ])
    groups = env.library.scan_same_books()
    assert len(groups) == 1
    assert len(groups[0]["books"]) == 2
    assert "括号" in groups[0]["reason"]
    assert "作者不同" in groups[0]["reason"]


def test_scan_same_books_ignores_pending(env):
    from novelcloud.db.models import Book
    with env.db.session() as s:
        s.add_all([
            Book(title="重复书", author="甲"),
            Book(title="重复书", author="甲"),
            Book(title="重复书", author="甲", needs_confirm=True),
        ])
    groups = env.library.scan_same_books()
    assert groups and len(groups[0]["books"]) == 2


def test_send_to_pending_keeps_file_and_adds_reason(env):
    from novelcloud.db.models import Book
    with env.db.session() as s:
        book = Book(title="重复书", author="甲", confirmed=True)
        s.add(book)
        s.flush()
        book_id = book.book_id
    assert env.library.send_to_pending([book_id]) == 1
    with env.db.session() as s:
        book = s.get(Book, book_id)
        assert book.needs_confirm is True
        assert book.confirmed is False
        assert "疑似同一本书" in book.confirm_reason
    rows = env.library.pending_books()
    assert [r["book_id"] for r in rows] == [book_id]


def test_same_book_reason_category():
    from novelcloud.modules.reasons import CATEGORY_SAME, category_of
    assert category_of("疑似同一本书（查重）") == CATEGORY_SAME


def test_reidentify_applies_manual_title_author(env):
    with env.db.session() as s:
        book = Book(title="旧名", author="旧作者")
        s.add(book); s.flush()
        content = BookContent(book_id=book.book_id, kind=ContentKind.MAIN)
        s.add(content); s.flush()
        s.add(BookFile(content_id=content.content_id, format="txt", is_current=True,
                       current_name="旧名.txt", original_name="《规则名》作者：规则作者.txt"))
        book_id = book.book_id
    row = env.library.reidentify(book_id, apply=True,
                                 title_override="手改名", author_override="手改作者")
    assert row["title_new"] == "手改名"
    assert row["author_new"] == "手改作者"
    with env.db.session() as s:
        book = s.get(Book, book_id)
        assert book.title == "手改名"
        assert book.author == "手改作者"


def test_apply_keep_new(env):
    info = _make_serial_book(env)
    result = env.library.apply_serial_choice(
        info["book_id"], info["alt"], info["cur"],
        safety=env.safety, library_root=env.library_root,
    )
    assert Path(result["kept"]).name.endswith(".txt")
    with env.db.session() as s:
        book = s.get(Book, info["book_id"])
        assert book.update_seq == 12
        assert "人工确认" in (book.update_source or "")
        files = {f.file_id: f for c in book.contents for f in c.files}
        assert files[info["alt"]].is_current
        assert not files[info["cur"]].is_current
    # 新版本被挪回书名目录，旧版进回收站
    moved = [Path(p) for p in result["moved"] if Path(p).exists()]
    assert any(p.parent == Path(env.library_root) / "契约情敌" for p in moved), result
    trash = Path(env.library_root) / "_回收站" / "_连载旧版" / "契约情敌"
    assert (trash / info["old_path"].name).exists()
    # 新旧同名是常态：新版该占正名，书名目录里只留它一份，旧版本体在回收站
    home_files = list((Path(env.library_root) / "契约情敌").glob("*.txt"))
    assert len(home_files) == 1, home_files
    assert home_files[0].stat().st_size > (trash / info["old_path"].name).stat().st_size


def test_apply_keep_old_keeps_new_in_pending(env):
    info = _make_serial_book(env)
    env.library.apply_serial_choice(
        info["book_id"], info["cur"], info["alt"],
        safety=env.safety, library_root=env.library_root, drop_to_trash=False,
    )
    with env.db.session() as s:
        book = s.get(Book, info["book_id"])
        assert book.update_seq == 10
        files = {f.file_id: f for c in book.contents for f in c.files}
        assert files[info["cur"]].is_current
        assert not files[info["alt"]].is_current
    assert info["new_path"].exists()      # 新版没删，还在待确认版本目录


# ---------- 列表与手动编辑 ----------
def test_list_books_exposes_seq(env):
    _make_serial_book(env)
    rows = env.library.list_books()
    assert rows and rows[0]["update_seq"] == 10
    assert rows[0]["pending_seq"] == 12


def test_update_book_info_seq_forces_unfinished(env):
    info = _make_serial_book(env)
    out = env.library.update_book_info(info["book_id"], "契约情敌", "keyi", "已完结", update_seq="13")
    assert out["update_seq"] == 13
    assert out["completion"] == "未完结"
    with env.db.session() as s:
        assert s.get(Book, info["book_id"]).completion == "未完结"


def test_update_book_info_accepts_更_prefix(env):
    info = _make_serial_book(env)
    out = env.library.update_book_info(info["book_id"], "契约情敌", "keyi", "未完结", update_seq="更14")
    assert out["update_seq"] == 14
