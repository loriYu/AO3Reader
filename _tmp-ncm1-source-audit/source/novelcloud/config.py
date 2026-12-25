"""配置管理：程序配置与数据目录分离，支持把每个工作目录指向独立磁盘。

配置文件默认放在 %APPDATA%\\NovelCloudManager\\config.json，
数据目录默认放在 用户目录\\NovelCloudManager，可在设置里整体迁移。
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

from .constants import APP_ID, DIRS


def default_config_dir() -> Path:
    base = os.environ.get("APPDATA")
    if base:
        return Path(base) / APP_ID
    return Path.home() / f".{APP_ID.lower()}"


CONFIG_FILE = default_config_dir() / "config.json"


def default_data_root() -> Path:
    """优先放到非 C 盘：需求要求不依赖 C 盘保存小说和大体积临时文件。"""
    for letter in ("D", "E", "F"):
        root = Path(f"{letter}:/")
        if root.exists():
            return root / APP_ID
    return Path.home() / APP_ID


DEFAULTS: dict[str, Any] = {
    "data_root": str(default_data_root()),
    "dirs": {},                      # key -> 绝对路径（留空则使用 data_root/默认名）
    "watch_dirs": [],                # 监控目录列表
    "watch_enabled": True,
    "confirm_before_library": True,  # 识别有疑问的新书先落待确认，识别干净的直接进库（导入完成时弹一次整批核对）
    "size_stable_seconds": 30,       # 文件大小稳定多久后开始处理
    "extract_concurrency": 2,
    "task_concurrency": 6,           # 同时跑几个任务（上传是一文件一任务，2 会让整库两两排队）
    "extract_max_depth": 5,
    "extract_max_total_mb": 40960,   # 单次任务解压总量上限（防压缩炸弹）
    "extract_max_files": 20000,
    "upload_concurrency": 2,
    "upload_backend": "auto",        # auto / webdav / cloudreve(挂载盘) / cloudreve_api(v4 直传)
    "webdav_max_mb": 1.9,            # 回退 WebDAV 时的硬上限；客户端通道不受此限
    "bulk_threshold_files": 20,      # 一批达到多少本时优先走客户端挂载盘
    "cloudreve_mount_root": "",      # 留空 = data_root 上一级的 _cloud_mount/小蓝云盘
    "cloudreve_app_id": "2106abslant.Cloudreve_sb8s8nw07jjsw!Cloudreve.Sync",
    "cloudreve_wait_seconds": 60,
    "cloudreve_verify_timeout_seconds": 600,
    "cloudreve_poll_seconds": 5,
    "retain_local_days": 3,
    "auto_clean_local": True,        # 云端校验通过且过保留期后自动清理本地副本（本地只做中转）
    "opds_page_size": 800,           # 静态 OPDS 每个书目 feed 最多多少本
    "opds_base_url": "",             # 留空则按主网盘 WebDAV 地址推导 /dav/opds/
    "log_retain_days": 14,
    "vault_prompt_on_startup": True,   # 关掉后启动直接进主界面，密码库保持锁定
    "min_free_gb": 1,
    "seven_zip_path": "",            # 留空则自动探测
    "export_failed_dir": "",         # 上传失败副本导出目录；留空 = 数据目录/UploadFailed
    "archive_root": "",              # 本地 ZIP 归档目录；留空 = 数据目录/Archive
    "notifications": {
        "upload_success": True,
        "upload_failed": True,
        "cloud_error": True,
        "backup_failed": True,
        "waiting_confirm": True,
        "waiting_password": True,
        "cleanup_soon": True,
        "external_change": True,
        "external_delete": True,
    },
    "primary_account_id": "",
    "backup_schedule": "daily",      # daily / weekly / monthly / manual
    "start_with_windows": False,
    "minimize_to_tray": True,
}


class Config:
    def __init__(self, data: dict[str, Any] | None = None, path: Path | None = None):
        self.path = Path(path) if path else CONFIG_FILE
        self._data = dict(DEFAULTS)
        if data:
            self._data.update(data)
        # 深合并默认通知项
        notif = dict(DEFAULTS["notifications"])
        notif.update(self._data.get("notifications") or {})
        self._data["notifications"] = notif

    # ---------- 读写 ----------
    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        p = Path(path) if path else CONFIG_FILE
        if p.exists():
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                raw = {}
            return cls(raw, p)
        return cls({}, p)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    # ---------- 取值 ----------
    def get(self, key: str, default=None):
        return self._data.get(key, DEFAULTS.get(key, default))

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value

    def update(self, **kwargs) -> None:
        self._data.update(kwargs)

    @property
    def data_root(self) -> Path:
        return Path(self.get("data_root")).expanduser()

    def dir(self, key: str) -> Path:
        override = (self.get("dirs") or {}).get(key)
        if override:
            return Path(override).expanduser()
        return self.data_root / DIRS[key]

    def ensure_dirs(self) -> None:
        self.data_root.mkdir(parents=True, exist_ok=True)
        for key in DIRS:
            self.dir(key).mkdir(parents=True, exist_ok=True)

    @property
    def db_path(self) -> Path:
        return self.dir("database") / "library.db"

    @property
    def cloudreve_mount_root(self) -> Path:
        """客户端挂载根；留空时按数据目录推断 F:\\NCM\\_cloud_mount\\小蓝云盘。"""
        configured = str(self.get("cloudreve_mount_root", "") or "").strip()
        if configured:
            return Path(configured).expanduser()
        return self.data_root.parent / "_cloud_mount" / "小蓝云盘"

    # ---------- 迁移 ----------
    def migrate_data_root(self, new_root: str | Path, move_files: bool = True) -> tuple[bool, str]:
        """迁移数据根目录；先检查空间，复制成功后由调用方确认删除旧目录。"""
        new_root = Path(new_root).expanduser()
        old_root = self.data_root
        if new_root == old_root:
            return True, "目标目录与当前相同"
        try:
            new_root.mkdir(parents=True, exist_ok=True)
            if move_files and old_root.exists():
                free = shutil.disk_usage(new_root).free
                need = sum(f.stat().st_size for f in old_root.rglob("*") if f.is_file())
                if free < need * 1.1:
                    return False, "目标磁盘剩余空间不足"
                for item in old_root.iterdir():
                    target = new_root / item.name
                    if target.exists():
                        continue
                    shutil.move(str(item), str(target))
            self.set("data_root", str(new_root))
            self.save()
            return True, "迁移完成"
        except Exception as exc:  # noqa: BLE001
            return False, f"迁移失败：{exc}"
