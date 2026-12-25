"""扫正文结尾判完结：规则、脏尾巴清洗、写入。"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from novelcloud.db.models import Book, BookContent, BookFile, FileLocation  # noqa: E402
from novelcloud.db.session import Database  # noqa: E402
from novelcloud.modules import completion_scan as cs  # noqa: E402
from novelcloud.modules.library import LibraryService  # noqa: E402
from novelcloud.modules.rules import RuleStore  # noqa: E402


@pytest.fixture()
def lib(tmp_path):
    db = Database(tmp_path / "library.db")
    db.create_all()
    service = LibraryService(db, RuleStore(tmp_path / "rules.json"))
    yield service
    db.close()


def _classify(tail: str, last_chapter: str = "第 30 章 归途", chapters: int = 30,
              chars: int = 300000):
    return cs.classify(tail, last_chapter, chapters, chars)


def test_plain_end_line_is_done():
    suggest, confidence, why = _classify("她说好。\n全文完\n")
    assert suggest == cs.SUGGEST_DONE and confidence >= 0.9
    assert "全文完" in why


def test_wrapped_end_line_still_done():
    suggest, _confidence, _why = _classify("他走了。\n【正文完】\n")
    assert suggest == cs.SUGGEST_DONE


def test_end_line_followed_by_author_note_and_site_ad_is_done():
    """正文完后面跟作者有话说、分隔线、网址广告，尾巴剥掉后仍要认出完结。"""
    tail = (
        "神明再一次眷顾了这个世界。\n"
        "[正文完]\n"
        "------\n"
        "作者有话说：明天写番外，主要是幼年穹灵和四个爹，加一个后日谈！谢谢大家追更到这里！\n"
        "推荐一个小说下载必备网址：www.699txt.com\n"
        "每天更新，喜欢的去看看。"
    )
    suggest, _conf, why = _classify(tail)
    assert suggest == cs.SUGGEST_DONE
    assert "正文完" in why


def test_end_as_last_sentence_is_done():
    suggest, confidence, _why = _classify("他们并肩回家。——全文完")
    assert suggest == cs.SUGGEST_DONE and confidence >= 0.9


def test_author_note_counts_as_done():
    suggest, _confidence, why = _classify("谢谢大家。\n完本感言\n这是我第一次写长篇……")
    assert suggest == cs.SUGGEST_DONE
    assert "完本感言" in why


def test_last_chapter_title_counts_but_not_for_extra():
    assert _classify("他笑了。", last_chapter="第 40 章 大结局")[0] == cs.SUGGEST_DONE
    suggest = _classify("他笑了。", last_chapter="番外 小剧场")[0]
    assert suggest == cs.SUGGEST_EXTRA


def test_lone_jieju_is_only_maybe():
    assert _classify("他们散场。\n结局\n")[0] == cs.SUGGEST_MAYBE_DONE


def test_site_junk_is_stripped_before_judging():
    tail = "他闭上眼。\n全文完\n轻舞飞扬 整理\nwww.example.com\n请购买正版"
    cleaned, junk = cs.strip_tail_junk(tail)
    assert "轻舞飞扬" not in cleaned and "全文完" in cleaned
    assert junk
    suggest, _confidence, why = _classify(tail)
    assert suggest == cs.SUGGEST_DONE and "站点尾巴" in why


def test_copy_block_at_end_is_not_done():
    tail = ("她抱着孩子笑。\n\n高潮/转折：\n兽世雄多雌少的问题得到解决，各部落和睦相处。\n"
            "结局，她成了唯一的雌性。\n轻舞飞扬 整理")
    suggest, _confidence, why = _classify(tail)
    assert suggest == cs.SUGGEST_UNKNOWN
    assert "剥掉" in why


def test_truncation_marker_is_broken():
    assert _classify("他还没说完。\n本章未完，请点击下一页继续阅读")[0] == cs.SUGGEST_BROKEN


def test_wechat_weibo_ad_tail_is_stripped():
    """微博/种草、加 v 信进群、优惠券淘宝、.cn 域名、招揽话术这类书尾广告要剥干净。"""
    tail = ("☆﹀╮=========================\n"
            " ╲╱更多好看小说资源分享与影视尽在微博 种草小呆萌\n"
            "看小说加v信dm4567d进群.加过呆萌的不要再加\n"
            "优惠券网站 http://c1ns.cn/dm 淘宝天猫优惠券都有\n"
            "欢迎各位小伙伴进来一看~~小二等着你们的到来呦！\n"
            "附：【本作品来自互联网,本人不做任何负责】内容版权归作者所有")
    cleaned, junk = cs.strip_tail_junk(tail)
    assert cleaned.strip() == "", f"广告尾没剥干净：{cleaned!r}"
    suggest, _conf, why = _classify(tail)
    assert suggest == cs.SUGGEST_BROKEN
    assert "站点广告" in why


def test_directory_core_chapter_marks_done():
    """末章是番外，跳过番外后正文收尾章标题带完结词（最终章），判完结。"""
    titles = ["第59章 一个可爱的预告", "第60章 可爱的最终章", "第61章 番外 最为长情的是时间"]
    suggest, conf, why = cs.classify("她回到了家，日子还长。", "第61章 番外 最为长情的是时间",
                                     61, 120000, chapter_titles=titles)
    assert suggest == cs.SUGGEST_DONE and conf >= 0.8
    assert "目录正文收尾章" in why and "最终章" in why


def test_directory_extra_without_done_word_stays_extra():
    """末章番外、正文收尾章没有完结词，维持番外疑似，不升完结。"""
    titles = ["第39章 我爱你", "第40章 春夏秋冬日出日落", "第41章 番外复婚"]
    suggest, _conf, _why = cs.classify("她回到了家，日子还长。", "第41章 番外复婚",
                                      41, 90000, chapter_titles=titles)
    assert suggest == cs.SUGGEST_EXTRA


def test_directory_previous_chapter_marks_maybe_done():
    """收尾章是番外/活动章，前一章正文完结词，只作疑似佐证 0.7，交人工确认。"""
    titles = ["第134章 正文完", "第135章 七夕节 共感娃娃"]
    suggest, conf, why = cs.classify("她回到了家，日子还长。", "第135章 七夕节 共感娃娃",
                                     135, 100000, chapter_titles=titles)
    assert suggest == cs.SUGGEST_MAYBE_DONE and abs(conf - 0.7) < 1e-9
    assert "目录前一章" in why and "正文完" in why


def test_directory_bare_jieju_is_not_done():
    """收尾章标题里的裸「结局」不算完结词，防把「命运结局」这类误判成完结。"""
    titles = ["第10章 命运结局", "第11章 番外"]
    suggest, _conf, _why = cs.classify("她回到了家，日子还长。", "第11章 番外",
                                      11, 30000, chapter_titles=titles)
    assert suggest != cs.SUGGEST_DONE


def test_plot_chapter_bare_wanjie_not_done():
    """剧情章标题「终于完结了」不含硬完结词，裸「完结」不误判成全书收尾。"""
    titles = ["第39章 携手同行", "第40章 终于完结了"]
    suggest, _conf, _why = cs.classify("她回到了家，日子还长。", "第40章 终于完结了",
                                      40, 90000, chapter_titles=titles)
    assert suggest != cs.SUGGEST_DONE


def test_ganyan_chapter_skipped():
    """感言章（完结感言/完结纪念）按番外类跳过，不当正文收尾章判完结。"""
    titles = ["第59章 携手到白头", "第60章 完结感言", "第61章 完结纪念"]
    suggest, _conf, _why = cs.classify("她回到了家，日子还长。", "第61章 完结纪念",
                                      61, 120000, chapter_titles=titles)
    assert suggest != cs.SUGGEST_DONE


def test_new_hard_words_recognized():
    """最终章/全书终/全文终/完本 作为末章标题硬信号，判已完结。"""
    for title in ["第 30 章 最终章", "第 30 章 全书终", "第 30 章 全文终", "第 30 章 完本"]:
        assert _classify("他笑了。", last_chapter=title)[0] == cs.SUGGEST_DONE, title


def test_read_chapter_titles_from_local(tmp_path):
    """本地文件重新解析，应切出章节标题列表。"""
    book_file = tmp_path / "书.txt"
    book_file.write_text(
        "第1章 ：启程\n她出了门。\n第2章 ：归途\n风很轻。\n第3章 番外 闲笔\n",
        encoding="utf-8")
    book = {"encoding": "utf-8", "locations": [
        {"kind": "local", "path": str(book_file), "note": "", "state": "pending"}]}
    titles = cs.read_chapter_titles(book, None)
    assert len(titles) == 3
    assert cs.directory_core_chapter(titles) == "第2章 ：归途"


def test_cut_tail_on_short_book():
    suggest, _confidence, _why = _classify("他推开门，看见", chapters=10, chars=40000)
    assert suggest == cs.SUGGEST_CUT


def test_empty_tail_is_unreadable():
    assert _classify("")[0] == cs.SUGGEST_UNREADABLE


def _add_book(lib: LibraryService, title: str, tail: str, *, completion: str = "未知",
              encoding: str = "utf-8") -> tuple[str, Path]:
    path = Path(lib.db.db_path).parent / "Library" / title / f"{title}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("第一章\n开头。\n" + tail, encoding=encoding)
    with lib.db.session() as s:
        book = Book(title=title, author="某人", completion=completion, confirmed=True)
        s.add(book)
        s.flush()
        content = BookContent(book_id=book.book_id, kind="正文", seq=1, title="第 1 章")
        s.add(content)
        s.flush()
        item = BookFile(content_id=content.content_id, format="txt", chars=len(tail),
                        chapter_count=10, last_chapter="第 1 章", encoding=encoding,
                        is_current=1, parse_state="ok")
        s.add(item)
        s.flush()
        s.add(FileLocation(file_id=item.file_id, kind="local", path=str(path), state="ok"))
        book_id = book.book_id
    return book_id, path


def test_scan_and_apply_writes_completion(lib: LibraryService):
    done_id, _ = _add_book(lib, "已完的书", "结尾。\n全文完", completion="未知")
    open_id, _ = _add_book(lib, "连载中的书", "他说到一半", completion="未完结")

    rows = cs.scan(lib.db)
    by_id = {row["book_id"]: row for row in rows}
    assert by_id[done_id]["suggest"] == cs.SUGGEST_DONE
    assert by_id[done_id]["tail_source"] == "本地"
    assert by_id[open_id]["suggest"] in (cs.SUGGEST_CUT, cs.SUGGEST_UNKNOWN)

    picked = [row for row in rows if row["suggest"] == cs.SUGGEST_DONE]
    result = cs.apply_results(lib, picked)
    assert result["changed"] == 1
    assert result["changed_ids"] == [done_id]
    with lib.db.session() as s:
        assert s.get(Book, done_id).completion == "已完结"
        assert s.get(Book, open_id).completion == "未完结"


def test_scan_reads_archive_entry(lib: LibraryService, tmp_path):
    book_id, path = _add_book(lib, "打包的书", "结尾。\n正文完")
    archive = tmp_path / "Archive" / "Y" / "y-1.zip"
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(path, arcname="打包的书/打包的书.txt")
    path.unlink()
    with lib.db.session() as s:
        for loc in s.query(FileLocation).all():
            loc.kind, loc.path, loc.note = "archive", str(archive), "打包的书/打包的书.txt"

    rows = cs.scan(lib.db)
    row = next(r for r in rows if r["book_id"] == book_id)
    assert row["suggest"] == cs.SUGGEST_DONE
    assert row["tail_source"] == "归档"


def test_gbk_file_is_decoded(lib: LibraryService):
    book_id, _path = _add_book(lib, "GBK 的书", "结尾。\n全文完", encoding="gbk")
    rows = cs.scan(lib.db)
    row = next(r for r in rows if r["book_id"] == book_id)
    assert row["suggest"] == cs.SUGGEST_DONE


def test_only_unfinished_books_are_scanned(lib: LibraryService):
    _add_book(lib, "已经标好的书", "结尾。\n全文完", completion="已完结")
    _add_book(lib, "待定的书", "结尾。\n全文完", completion="未知")
    rows = cs.scan(lib.db)
    assert [row["completion"] for row in rows] == ["未知"]


def test_broken_books_go_to_pending(lib: LibraryService):
    cut_id, _ = _add_book(lib, "截断的书", "他推开门，看见", completion="未完结")
    rows = cs.scan(lib.db)
    cut_row = next(r for r in rows if r["book_id"] == cut_id)
    assert cut_row["suggest"] in (cs.SUGGEST_CUT, cs.SUGGEST_BROKEN)

    result = cs.send_broken_to_pending(lib, [cut_row])
    assert result["sent"] == 1
    assert result["sent_ids"] == [cut_id]
    with lib.db.session() as s:
        book = s.get(Book, cut_id)
        assert book.needs_confirm is True
        assert "待补全或重传" in (book.confirm_reason or "")
        # 完结状态不动，仍留在未完结
        assert book.completion == "未完结"


def test_maybe_done_can_go_to_pending_for_review(lib: LibraryService):
    """疑似完结档也能退回待处理，在待确认中心再人工判完结；完结状态不动。"""
    book_id, _ = _add_book(lib, "待定的书", "他推开门", completion="未知")
    row = {"book_id": book_id, "suggest": cs.SUGGEST_MAYBE_DONE, "signal": "末章是番外"}

    result = cs.send_to_pending(lib, [row])
    assert result["sent"] == 1
    with lib.db.session() as s:
        book = s.get(Book, book_id)
        assert book.needs_confirm is True
        assert "完结状态待定" in (book.confirm_reason or "")
        assert book.tail_signal == "末章是番外"
        assert book.completion == "未知"


def test_ongoing_book_recognized():
    """未完结、或书名/末章带连载更号（更N）的，都不算值得判完结的疑似。"""
    assert cs.is_ongoing_book({"completion": "未完结", "title": "x", "last_chapter": ""}) is True
    assert cs.is_ongoing_book({"completion": "未知", "title": "正常书", "last_chapter": "第 30 章"}) is False
    assert cs.is_ongoing_book({"completion": "未知", "title": "阿德涅之线", "last_chapter": "第13章"}) is False
    assert cs.is_ongoing_book({"completion": "未知", "title": "【更20】爱财如命", "last_chapter": ""}) is True


def test_signal_backfilled_for_already_pending(lib: LibraryService):
    """已在待处理的书，重跑扫尾再送时补写命中信号，且不重复计入 sent。"""
    book_id, _ = _add_book(lib, "已在待处理", "他推开门", completion="未知")
    r1 = cs.send_to_pending(lib, [{"book_id": book_id, "suggest": cs.SUGGEST_CUT, "signal": ""}])
    assert r1["sent"] == 1
    with lib.db.session() as s:
        assert s.get(Book, book_id).tail_signal == ""

    r2 = cs.send_to_pending(lib, [{"book_id": book_id, "suggest": cs.SUGGEST_CUT, "signal": "结尾停在半句"}])
    assert r2["sent"] == 0
    with lib.db.session() as s:
        assert s.get(Book, book_id).tail_signal == "结尾停在半句"


def test_junk_homophone_group_and_code_span():
    # 谐音/拆字群号、圈号串、行内网址算站点尾巴；正文长句不误伤。
    assert cs.is_junk_line("球球群：12345678")
    assert cs.is_junk_line("加群 扣扣98765432")
    assert cs.is_junk_line("群⑥⑧①②③④⑤⑥")
    assert cs.is_junk_line("更多好书尽在 www.example.com")
    assert not cs.is_junk_line("他沿着铁轨奔赴云端的彼方，最后在一颗松树下看到了雪人。")
