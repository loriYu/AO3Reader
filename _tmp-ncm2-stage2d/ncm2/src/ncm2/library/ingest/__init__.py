"""本地入库流水线（D7-IN-1）。

模块划分：
- ``encoding``：字节编码探测与换码回收；
- ``metadata``：文件名解析、同名 JSON 配对与元数据合并；
- ``clean``：正文 / 简介规整骨架；
- ``completion``：完结状态保守识别；
- ``dedupe``：内容哈希 / 题名作者查重候选；
- ``service``：受理编排与幂等落库；
- ``handler``：M6 任务中心接入。
"""

from .handler import build_import_handler
from .models import (
    STATE_ARCHIVE,
    STATE_CANDIDATE,
    STATE_DUPLICATE,
    STATE_FAILED,
    STATE_INGESTED,
    STATE_SKIPPED,
    STATE_UNSUPPORTED,
    STATE_UNRELIABLE,
    ExtractedMeta,
    IngestItemResult,
    IngestReport,
)
from .service import IngestService

__all__ = [
    "IngestService",
    "build_import_handler",
    "IngestReport",
    "IngestItemResult",
    "ExtractedMeta",
    "STATE_INGESTED",
    "STATE_DUPLICATE",
    "STATE_CANDIDATE",
    "STATE_SKIPPED",
    "STATE_UNSUPPORTED",
    "STATE_UNRELIABLE",
    "STATE_FAILED",
    "STATE_ARCHIVE",
]
