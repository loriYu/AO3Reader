"""界面视图偏好的轻量本地持久化（D8-2）。

用途：保存资料列表的列显隐 / 顺序 / 宽度等用户视图偏好，重启后恢复。

口径：
- 只存界面视图偏好，不存业务正文、元数据或安全决策；
- 单文件 JSON，落在隔离数据目录内，不连接正式库或云盘；
- 读取容错：文件缺失 / 损坏 / 类型不符时回退空配置，不抛异常打断启动；
- 写入失败由调用方兜底，不伪造已持久化；
- 本模块不导入 Qt，可在服务层与测试中直接复用。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


class UiStateStore:
    """键值式 JSON 偏好存储。"""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)

    def _read_raw(self) -> dict[str, Any]:
        if not self._path.exists():
            return {}
        try:
            raw = self._path.read_text(encoding="utf-8")
            if not raw.strip():
                return {}
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return {}

    def get(self, key: str, default: Any = None) -> Any:
        data = self._read_raw()
        return data.get(key, default)

    def load_dict(self) -> dict[str, Any]:
        return self._read_raw()

    def set(self, key: str, value: Any) -> None:
        """写入单个键；保留其他既有键。"""
        data = self._read_raw()
        data[key] = value
        self._write(data)

    def save_dict(self, data: dict[str, Any]) -> None:
        self._write(dict(data))

    def _write(self, data: dict[str, Any]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(tmp, self._path)
