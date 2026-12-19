"""隔离内测 / 测试数据播种（只写隔离库，不碰正式库）。

批次 A 列表 / 搜索 / 筛选 / 排序 / 详情的验证需要真实落在隔离库里的样例资料，
不能用界面写死的演示数据。本模块只在 ``Database`` 指向的隔离库内播种
``books`` 样例；测试夹具与内测入口显式调用，正常启动不会自动播种。

字段取值对齐旧版 v0.4.207 ``books`` 表；样例覆盖多种完结状态、星级、平台、
清洗 / 确认标记与少量边界情形（空作者、空简介、待确认、存疑标记）。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import select

from ..db.database import Database
from .orm import BookRow

# 内置样例：book_id 为固定 hex，便于测试断言。
SAMPLE_BOOKS: list[dict[str, Any]] = [
    {
        "book_id": "a10000000000000000000000000001",
        "title": "河上月色", "author": "林晚照", "series": "山居集",
        "summary": "一段沿河道展开的日常记录，节奏平缓，人物关系清淡。",
        "tags": '[{"g":"题材","t":"日常"}]', "completion": "已完结",
        "rating": 3, "source_platform": "长佩", "body_cleaned": True,
        "confirmed": True, "needs_confirm": False, "title_flagged": False,
        "author_pending": False,
    },
    {
        "book_id": "a10000000000000000000000000002",
        "title": "北岸来信", "author": "沈既明", "series": "",
        "summary": "书信体往来，时间线跨多年。",
        "tags": '[{"g":"题材","t":"书信"}]', "completion": "未完结",
        "rating": 2, "source_platform": "废文", "body_cleaned": False,
        "confirmed": False, "needs_confirm": True, "title_flagged": False,
        "author_pending": False,
    },
    {
        "book_id": "a10000000000000000000000000003",
        "title": "青峦旧闻", "author": "顾清让", "series": "山野志",
        "summary": "地方志式的短篇合集。",
        "tags": '[{"g":"题材","t":"短篇"}]', "completion": "已完结",
        "rating": 2, "source_platform": "海棠", "body_cleaned": True,
        "confirmed": True, "needs_confirm": False, "title_flagged": False,
        "author_pending": False,
    },
    {
        "book_id": "a10000000000000000000000000004",
        "title": "晚舟记事", "author": "", "series": "",
        "summary": "",
        "tags": "[]", "completion": "未知",
        "rating": 0, "source_platform": "", "body_cleaned": False,
        "confirmed": False, "needs_confirm": True, "title_flagged": True,
        "author_pending": True,
    },
    {
        "book_id": "a10000000000000000000000000005",
        "title": "霜下松声", "author": "陆则安", "series": "",
        "summary": "篇幅较短的残篇，章节不完整。",
        "tags": '[{"g":"题材","t":"残篇"}]', "completion": "未完结",
        "rating": 1, "source_platform": "番茄", "body_cleaned": False,
        "confirmed": False, "needs_confirm": False, "title_flagged": False,
        "author_pending": False,
    },
    {
        "book_id": "a10000000000000000000000000006",
        "title": "云栖小集", "author": "谢知秋", "series": "云栖系列",
        "summary": "系列第三部，与前两部人物相连。",
        "tags": '[{"g":"系列","t":"云栖"}]', "completion": "已完结",
        "rating": 3, "source_platform": "晋江", "body_cleaned": True,
        "confirmed": True, "needs_confirm": False, "title_flagged": False,
        "author_pending": False,
    },
]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def seed_sample(db: Database, *, overwrite: bool = False) -> int:
    """向隔离库播种样例资料；返回写入条数。

    若库内已有 books 记录且 ``overwrite=False``，不重复播种，返回 0。
    """
    with db.session() as s:
        existing = s.scalar(select(BookRow.book_id).limit(1))
        if existing is not None and not overwrite:
            return 0
        now = _now()
        for idx, item in enumerate(SAMPLE_BOOKS):
            row = BookRow(
                book_id=item["book_id"],
                title=item["title"],
                author=item["author"],
                sort_title=item["title"],
                sort_author=item["author"],
                summary=item["summary"],
                tags=item["tags"],
                series=item["series"],
                completion=item["completion"],
                rating=item["rating"],
                confirmed=item["confirmed"],
                needs_confirm=item["needs_confirm"],
                source_platform=item["source_platform"],
                body_cleaned=item["body_cleaned"],
                title_flagged=item["title_flagged"],
                author_pending=item["author_pending"],
                created_at=now,
                updated_at=now,
            )
            s.add(row)
        return len(SAMPLE_BOOKS)


def count_books(db: Database) -> int:
    with db.session() as s:
        from sqlalchemy import func

        return int(s.scalar(select(func.count(BookRow.book_id))) or 0)
