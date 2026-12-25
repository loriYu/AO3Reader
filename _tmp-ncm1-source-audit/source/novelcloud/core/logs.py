"""日志：文件日志 + 数据库审计日志，自动脱敏密码/令牌。"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import TYPE_CHECKING

from ..db.models import LogRecord

if TYPE_CHECKING:
    from ..db import Database

_SECRETS: set[str] = set()

_PATTERNS = [
    (re.compile(r"(?i)(password|passwd|pwd|token|secret|authorization)(\s*[=:]\s*)(\S+)"),
     r"\1\2***"),
    (re.compile(r"(?i)(bearer\s+)([A-Za-z0-9._\-]+)"), r"\1***"),
    (re.compile(r"(?i)(Basic\s+)([A-Za-z0-9+/=]{8,})"), r"\1***"),
]


def register_secret(value: str) -> None:
    """把已知敏感值登记到内存集合，后续日志中出现的原文一律替换。"""
    if value and len(value) >= 3:
        _SECRETS.add(value)


def mask_text(text: str) -> str:
    if not text:
        return ""
    result = str(text)
    for secret in _SECRETS:
        if secret in result:
            result = result.replace(secret, "***")
    for pattern, repl in _PATTERNS:
        result = pattern.sub(repl, result)
    return result


class _MaskFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            msg = str(record.msg)
        record.msg = mask_text(msg)
        record.args = ()
        return True


_FILE_LOGGER: logging.Logger | None = None


def setup_file_logging(log_dir: Path, level: int = logging.INFO) -> logging.Logger:
    global _FILE_LOGGER
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("novelcloud")
    logger.setLevel(level)
    if _FILE_LOGGER is logger and logger.handlers:
        return logger
    handler = RotatingFileHandler(
        log_dir / "novelcloud.log", maxBytes=8 * 1024 * 1024, backupCount=10, encoding="utf-8"
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    )
    handler.addFilter(_MaskFilter())
    logger.handlers.clear()
    logger.addHandler(handler)
    logger.propagate = False
    _FILE_LOGGER = logger
    return logger


def get_logger(name: str = "novelcloud") -> logging.Logger:
    return logging.getLogger(name)


def prune_old_logs(db, retain_days: int) -> int:
    """删除超过保留期的数据库审计日志，返回删除条数。

    retain_days <= 0 表示不清理。日志 ts 落库为 UTC（naive），cutoff 同样用 UTC。
    """
    if not retain_days or retain_days <= 0:
        return 0
    cutoff = datetime.utcnow() - timedelta(days=int(retain_days))
    with db.session() as s:
        deleted = s.query(LogRecord).filter(LogRecord.ts < cutoff).delete(
            synchronize_session=False
        )
    return int(deleted or 0)


def audit(
    db: "Database | None",
    module: str,
    action: str,
    message: str,
    task_id: str = "",
    level: str = "INFO",
    detail: str = "",
) -> None:
    """写一条审计日志：文件日志 + 数据库。"""
    message = mask_text(message)
    detail = mask_text(detail)
    logger = get_logger()
    logger.log(getattr(logging, level.upper(), logging.INFO), "[%s] %s %s", module, action, message)
    if db is None:
        return
    try:
        with db.session() as s:
            s.add(
                LogRecord(
                    level=level.upper(),
                    module=module,
                    action=action,
                    message=message,
                    detail=detail,
                    task_id=task_id or "",
                )
            )
    except Exception:  # 日志失败绝不能影响主流程
        logger.exception("写数据库日志失败")
