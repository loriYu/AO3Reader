"""批次 A 本地只读浏览数据层（与 UI 分离）。

- ``LibraryReader``：台账只读查询 / 筛选 / 排序 / 统计；
- ``TaskReader``：M6 任务中心只读适配；
- ``seed``：隔离库内测 / 测试样例播种（不写正式库）。
"""

from .models import (
    COMPLETION_FINISHED,
    COMPLETION_UNFINISHED,
    COMPLETION_UNKNOWN,
    COMPLETION_VALUES,
    BookDetail,
    BookSummary,
    LibraryStatistics,
    TaskView,
)
from .reader import BookQuery, LibraryReader, SORT_KEYS
from .seed import count_books, seed_sample
from .tasks_reader import TaskReader

__all__ = [
    "LibraryReader",
    "BookQuery",
    "BookSummary",
    "BookDetail",
    "LibraryStatistics",
    "TaskReader",
    "TaskView",
    "seed_sample",
    "count_books",
    "SORT_KEYS",
    "COMPLETION_VALUES",
    "COMPLETION_FINISHED",
    "COMPLETION_UNFINISHED",
    "COMPLETION_UNKNOWN",
]
