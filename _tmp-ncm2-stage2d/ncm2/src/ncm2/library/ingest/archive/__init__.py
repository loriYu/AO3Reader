"""压缩包安全受理与解压（D7-IN-2）。

模块划分：
- ``limits``：解压限额常量与嵌套深度口径；
- ``safety``：条目名 / 路径穿越 / 绝对路径 / 软链 / 非法字符校验；
- ``zip_extractor``：ZIP 逐条安全解压与限额复核；
- ``sevenzip``：外部 7-Zip CLI 适配器（加密 ZIP 主解密路线，S3-R1 B-1）；
- ``rar``：RAR 后端探测与依赖边界（本批不接入外部进程后端）。
"""

from .limits import DEFAULT_LIMITS, ExtractLimits
from .rar import rar_backend_available, rar_unsupported_reason
from .safety import resolve_member_target, validate_member_name
from .sevenzip import (
    SEVENZIP_CORRUPT,
    SEVENZIP_ERROR,
    SEVENZIP_OK,
    SEVENZIP_TIMEOUT,
    SEVENZIP_TOOL_MISSING,
    SEVENZIP_UNSUPPORTED,
    SEVENZIP_WRONG_PASSWORD,
    SevenZipAdapter,
    SevenZipResult,
    archive_is_encrypted,
    find_seven_zip,
    ordered_candidates,
)
from .zip_extractor import ArchiveError, ExtractedArchive, extract_zip
from .zip_flow import PasswordChoice, SaveProbe, ZipImportFlow, ZipUnpackResult
from .nested import (
    DEFAULT_NESTED_DEPTH,
    LayerAttempt,
    LayerReport,
    NESTED_CORRUPT,
    NESTED_DEPTH_EXCEEDED,
    NESTED_ERROR,
    NESTED_OK,
    NESTED_TIMEOUT,
    NESTED_TOOL_MISSING,
    NESTED_TRUNCATED,
    NESTED_UNSUPPORTED,
    NESTED_WRONG_PASSWORD,
    NestedExtractResult,
    NestedExtractor,
)

__all__ = [
    "DEFAULT_LIMITS",
    "ExtractLimits",
    "rar_backend_available",
    "rar_unsupported_reason",
    "resolve_member_target",
    "validate_member_name",
    "ArchiveError",
    "ExtractedArchive",
    "extract_zip",
    "SEVENZIP_CORRUPT",
    "SEVENZIP_ERROR",
    "SEVENZIP_OK",
    "SEVENZIP_TIMEOUT",
    "SEVENZIP_TOOL_MISSING",
    "SEVENZIP_UNSUPPORTED",
    "SEVENZIP_WRONG_PASSWORD",
    "SevenZipAdapter",
    "SevenZipResult",
    "archive_is_encrypted",
    "find_seven_zip",
    "ordered_candidates",
    "DEFAULT_NESTED_DEPTH",
    "LayerAttempt",
    "LayerReport",
    "NESTED_CORRUPT",
    "NESTED_DEPTH_EXCEEDED",
    "NESTED_ERROR",
    "NESTED_OK",
    "NESTED_TIMEOUT",
    "NESTED_TOOL_MISSING",
    "NESTED_TRUNCATED",
    "NESTED_UNSUPPORTED",
    "NESTED_WRONG_PASSWORD",
    "NestedExtractResult",
    "NestedExtractor",
    "PasswordChoice",
    "SaveProbe",
    "ZipImportFlow",
    "ZipUnpackResult",
]
