"""阶段 0 · 上传前审计记录骨架（隔离实现）。

职责：上传动作发生前，结构化记录账户 ID、目标目录、任务 ID、动作与结果，
追加写入 JSONL 审计文件；敏感值复用日志脱敏，不在审计记录中留存明文凭据。

边界（阶段 0）：
- 本骨架暂不接 UploadRouter 调用链；接线在阶段 1/2；
- 审计文件落在隔离配置目录下，不写正式数据库；
- 记录只存非秘密元数据（账户 ID、目录、任务 ID、动作、结果、扩展字段）。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .logs import mask_text

AUDIT_FILE_NAME = "upload_audit.jsonl"

_SECRET_KEY_HINTS = ("token", "secret", "password", "passwd", "pwd", "credential", "authorization")


def _mask_extra(key: str, value: str) -> str:
    if any(hint in key.lower() for hint in _SECRET_KEY_HINTS):
        return "***"
    return mask_text(value)


class UploadAudit:
    def __init__(self, log_dir: str | Path):
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.log_dir / AUDIT_FILE_NAME

    def record(
        self,
        *,
        account_id: str | int,
        target_dir: str,
        task_id: str,
        action: str,
        result: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """追加一条上传前审计记录。返回落盘的记录字典（已脱敏）。"""
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "account_id": str(account_id),
            "target_dir": mask_text(str(target_dir)),
            "task_id": str(task_id),
            "action": mask_text(str(action)),
            "result": mask_text(str(result)),
            "extra": {k: _mask_extra(k, str(v)) for k, v in (extra or {}).items()},
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def read_all(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        rows: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return rows
