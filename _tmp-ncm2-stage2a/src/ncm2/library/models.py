"""只读展示记录（数据层对外传输对象）。

本模块不依赖 Qt，纯数据结构；字段子集对齐旧版 v0.4.207 ``books`` 表
（``novelcloud/db/models.py`` 的 ``Book``），仅取批次 A 本地只读浏览所需字段。

口径：
- 这些对象只用于把隔离库读取到的台账信息交给 UI 展示；不提供任何写回方法；
- 不关联旧版回收站 / 归档 / 云端位置等写操作或后续专题字段；
- 字段含义以旧版源码注释为准，未纳入的字段不在这里凭空补全。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


# 完结状态枚举（对齐旧版 constants.py：FINISHED / UNFINISHED / UNKNOWN）。
COMPLETION_FINISHED = "已完结"
COMPLETION_UNFINISHED = "未完结"
COMPLETION_UNKNOWN = "未知"
COMPLETION_VALUES: tuple[str, ...] = (
    COMPLETION_FINISHED,
    COMPLETION_UNFINISHED,
    COMPLETION_UNKNOWN,
)

# 分级打星取值（对齐旧版 models.py Book.rating 注释）：
# 0=未评/待铺底，1=待删候选，2=普通，3=重点。
RATING_UNRATED = 0
RATING_CANDIDATE = 1
RATING_NORMAL = 2
RATING_FOCUS = 3
RATING_VALUES: tuple[int, ...] = (
    RATING_UNRATED,
    RATING_CANDIDATE,
    RATING_NORMAL,
    RATING_FOCUS,
)
RATING_LABELS: dict[int, str] = {
    RATING_UNRATED: "未评",
    RATING_CANDIDATE: "待删候选",
    RATING_NORMAL: "普通",
    RATING_FOCUS: "重点",
}


@dataclass(frozen=True)
class BookSummary:
    """列表行：资料列表所需的最小只读字段。"""

    book_id: str
    title: str
    author: str
    series: str
    completion: str
    rating: int
    source_platform: str
    body_cleaned: bool
    confirmed: bool
    needs_confirm: bool
    title_flagged: bool
    author_pending: bool
    tags: str
    created_at: datetime | None
    updated_at: datetime | None


@dataclass(frozen=True)
class BookDetail:
    """详情页：在列表字段之外补充只读汇总信息。"""

    summary: str
    sort_title: str
    sort_author: str
    base: BookSummary

    @property
    def book_id(self) -> str:
        return self.base.book_id

    @property
    def title(self) -> str:
        return self.base.title


@dataclass(frozen=True)
class TaskView:
    """任务中心只读行：由 M6 ``TaskRepository`` 记录映射，供 UI 展示。"""

    task_id: str
    name: str
    task_type: str
    status: str
    source: str
    priority: int
    stage: str
    progress_done: int
    progress_total: int
    message: str
    error_code: str
    error_message: str
    result_summary: str
    created_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None


@dataclass(frozen=True)
class LibraryStatistics:
    """列表页基本统计：总数与各筛选维度计数。"""

    total: int
    by_completion: dict[str, int] = field(default_factory=dict)
    by_rating: dict[int, int] = field(default_factory=dict)
    by_platform: dict[str, int] = field(default_factory=dict)


def _norm(value: Any) -> str:
    return "" if value is None else str(value)
