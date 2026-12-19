"""批次 A2 只读数据层测试：搜索 / 筛选 / 排序 / 详情 / 统计 / 空库 / 只读口径。"""

from __future__ import annotations

from pathlib import Path

import pytest

from ncm2.db.database import Database
from ncm2.library import BookQuery, LibraryReader, TaskReader, seed_sample
from ncm2.library.seed import count_books
from ncm2.tasks.status import TaskStatus


@pytest.fixture()
def db_reader(tmp_path: Path):
    db = Database(tmp_path / "ncm2.db")
    db.create_all()
    seed_sample(db)
    yield db, LibraryReader(db)
    db.close()


def test_seed_and_statistics(db_reader):
    db, reader = db_reader
    assert count_books(db) == 6
    stats = reader.statistics()
    assert stats.total == 6
    assert stats.by_completion == {"已完结": 3, "未完结": 2, "未知": 1}
    assert reader.platforms() == ["废文", "晋江", "海棠", "番茄", "长佩"]


def test_keyword_search_hit_and_miss(db_reader):
    _, reader = db_reader
    hit = reader.search(BookQuery(keyword="月色"))
    assert [b.title for b in hit] == ["河上月色"]
    miss = reader.search(BookQuery(keyword="不存在的词"))
    assert miss == []


def test_filter_by_completion(db_reader):
    _, reader = db_reader
    finished = reader.search(BookQuery(completion="已完结"))
    assert len(finished) == 3
    assert all(b.completion == "已完结" for b in finished)


def test_filter_by_rating_and_platform(db_reader):
    _, reader = db_reader
    focus = reader.search(BookQuery(rating=3))
    assert len(focus) == 2
    changpei = reader.search(BookQuery(source_platform="长佩"))
    assert [b.title for b in changpei] == ["河上月色"]


def test_sort_order_title_desc(db_reader):
    _, reader = db_reader
    asc = [b.title for b in reader.search(BookQuery(sort_key="title"))]
    desc = [b.title for b in reader.search(BookQuery(sort_key="title", sort_desc=True))]
    assert asc != desc
    assert asc == list(reversed(desc))


def test_detail_matches_record(db_reader):
    _, reader = db_reader
    detail = reader.get_detail("a10000000000000000000000000001")
    assert detail is not None
    assert detail.base.title == "河上月色"
    assert detail.base.author == "林晚照"
    assert detail.base.source_platform == "长佩"
    assert "河道" in detail.summary
    assert reader.get_detail("no-such-id") is None


def test_empty_library(tmp_path: Path):
    db = Database(tmp_path / "empty.db")
    db.create_all()
    reader = LibraryReader(db)
    assert reader.statistics().total == 0
    assert reader.search() == []
    assert reader.platforms() == []
    assert reader.get_detail("x") is None
    db.close()


def test_reader_exposes_no_write_methods(db_reader):
    _, reader = db_reader
    for forbidden in ("add", "update", "delete", "remove", "create", "save", "commit"):
        assert not hasattr(reader, forbidden), f"只读层不应暴露写方法: {forbidden}"


def test_task_reader_empty_and_m6_roundtrip(db_reader):
    db, _ = db_reader
    task_reader = TaskReader(db)
    assert task_reader.list_tasks() == []

    from ncm2.tasks import TaskRepository
    repo = TaskRepository(db)
    record = repo.create(task_type="import", name="测试任务", description="批次 A 只读展示")
    repo.transition(record.task_id, TaskStatus.QUEUED)

    views = task_reader.list_tasks()
    assert len(views) == 1
    view = views[0]
    assert view.task_id == record.task_id
    assert view.name == "测试任务"
    assert view.status == "queued"
    assert view.started_at is None
