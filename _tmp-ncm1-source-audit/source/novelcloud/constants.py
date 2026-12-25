"""全局常量。"""
from __future__ import annotations

APP_NAME = "资料管理器"
APP_VERSION = "0.4.207"
APP_ID = "NovelCloudManager"

ARCHIVE_EXTS = {".zip", ".rar", ".7z", ".iso", ".tar", ".dzip"}
NOVEL_EXTS = {".txt", ".epub", ".mobi", ".azw", ".azw3", ".pdf"}
FORMAT_EXTS = sorted(ARCHIVE_EXTS | NOVEL_EXTS)
IGNORED_DIR_NAMES = {"__macosx", ".git", ".svn"}
IGNORED_FILE_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}

# 工作区子目录（可在设置中单独指定绝对路径）
DIRS = {
    "inbox": "Inbox",
    "processed": "Processed",
    "failed": "ImportFailed",
    "temp": "Temp",
    "pending_delete": "PendingDelete",
    "library": "Library",
    "database": "Database",
    "backup": "Backup",
    "upload_failed": "UploadFailed",   # 上传失败时导出的副本（等你手动传网盘）
    "archive": "Archive",              # 本地 ZIP 归档库
    "mobile": "Mobile",                # 导出给手机 Scriptable 的脚本
    "opds": "OPDS",                    # 静态 OPDS 目录的本地产物
}


class ArchiveState:
    """书库「归档」列的取值。"""

    NONE = "未归档"
    PENDING = "待归档"
    DONE = "已归档"


ARCHIVE_GROUPS = ["A-G", "H-N", "O-Z", "其他"]
ARCHIVE_INDEX_NAME = "archive_index.json"
ARCHIVE_INNER_INDEX = "_包内索引.json"
ARCHIVE_TMP_SUFFIX = ".tmp.zip"
ARCHIVE_ROOT_DIR = "Archive"
ARCHIVE_EPUB_PACKAGE = "精排版.zip"
ARCHIVE_LETTERS = [chr(code) for code in range(ord("A"), ord("Z") + 1)] + ["#"]
ARCHIVE_CATEGORY_DIRS = {
    "已完结": "已完结",
    "未完结": "未完结",
    "未知": "完结未知",
}
ARCHIVE_RETAIN_DAYS = 3
ARCHIVE_ZIP_COMPRESSLEVEL = 6


class TaskStatus:
    PENDING = "pending"
    RUNNING = "running"
    WAITING_PASSWORD = "waiting_password"
    WAITING_CONFIRM = "waiting_confirm"
    SUCCESS = "success"
    FAILED = "failed"
    PENDING_DELETE = "pending_delete"
    CANCELLED = "cancelled"

    ACTIVE = {PENDING, RUNNING, WAITING_PASSWORD, WAITING_CONFIRM}
    OPEN = {PENDING, RUNNING, WAITING_PASSWORD, WAITING_CONFIRM, FAILED}
    LABELS = {
        PENDING: "排队中",
        RUNNING: "进行中",
        WAITING_PASSWORD: "等待密码",
        WAITING_CONFIRM: "等待确认",
        SUCCESS: "成功",
        FAILED: "失败",
        PENDING_DELETE: "待删除",
        CANCELLED: "已取消",
    }


class TaskType:
    IMPORT = "import"
    MERGE = "merge"
    UPLOAD = "upload"
    BACKUP = "backup"
    SCAN_CLOUD = "scan_cloud"
    DEVICE_SYNC = "device_sync"
    BAIDU_SHARE = "baidu_share"
    VERSION_UPDATE = "version_update"


class LocationKind:
    LOCAL = "local"
    CLOUD = "cloud"
    ARCHIVE = "archive"       # 本地 ZIP 归档包里的条目；path=包绝对路径，note=包内文件名
    BACKUP = "backup"
    PENDING_DELETE = "pending_delete"
    TEMP = "temp"


class ContentKind:
    MAIN = "main"
    EXTRA = "extra"


class Completion:
    FINISHED = "已完结"
    UNFINISHED = "未完结"
    UNKNOWN = "未知"


COMPLETION_LABELS = [Completion.FINISHED, Completion.UNFINISHED, Completion.UNKNOWN]
