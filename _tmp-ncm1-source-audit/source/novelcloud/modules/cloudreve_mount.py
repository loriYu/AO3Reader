"""Cloudreve 桌面客户端挂载盘上传后端。

设计原则：
* 挂载盘复制只是「写入本地缓存」，复制返回不等于上传完成；必须用 WebDAV
  PROPFIND 回读云端真实大小，确认后才算成功。
* 客户端是 MSIX GUI 应用，只能在已登录的 Windows 桌面会话里运行；启动失败、
  挂载目录消失、登录失效都抛 ``MountError``，由调用方决定是否回退 WebDAV。
* 客户端只做数据面（批量/大文件），建目录、查存在、改名、移动、删除仍走 WebDAV。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path, PurePosixPath
from typing import Callable

from ..core.logs import get_logger


class MountError(Exception):
    """挂载盘不可用或上传未确认。"""


class MountNotReady(MountError):
    """客户端没启动 / 挂载目录没出现 / 登录失效。"""


class MountUploadError(MountError):
    """已复制到挂载盘，但云端迟迟没有出现同大小文件。"""


class MountCancelled(MountError):
    """用户取消；不触发 WebDAV 回退。"""


class CloudreveMountClient:
    """一个很小的挂载盘上传器，不依赖 Cloudreve 的私有数据库。"""

    def __init__(
        self,
        mount_root: str | Path,
        verifier,
        *,
        app_id: str = "",
        wait_seconds: int = 60,
        verify_timeout_seconds: int = 600,
        poll_seconds: int = 5,
        min_free_bytes: int = 0,
    ):
        self.mount_root = Path(mount_root)
        self.verifier = verifier
        self.app_id = (app_id or "").strip()
        self.wait_seconds = max(5, int(wait_seconds))
        self.verify_timeout_seconds = max(30, int(verify_timeout_seconds))
        self.poll_seconds = max(1, int(poll_seconds))
        self.min_free_bytes = max(0, int(min_free_bytes))
        self.log = get_logger("novelcloud.cloudreve")

    # ---------- 就绪 ----------
    def mount_exists(self) -> bool:
        try:
            return self.mount_root.is_dir() and (self.mount_root / "小说书库").is_dir()
        except OSError:
            return False

    @staticmethod
    def process_running() -> bool:
        try:
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq cloudreve-desktop.exe", "/NH"],
                capture_output=True, text=True, timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return "cloudreve-desktop.exe" in (out.stdout or "").lower()
        except Exception:  # noqa: BLE001
            return False

    def _discover_app_id(self) -> str:
        if self.app_id:
            return self.app_id
        try:
            out = subprocess.run(
                [
                    "powershell", "-NoProfile", "-NonInteractive", "-Command",
                    "Get-StartApps | Where-Object { $_.Name -match 'Cloudreve' } "
                    "| Select-Object -First 1 -ExpandProperty AppID",
                ],
                capture_output=True, text=True, timeout=12,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            value = (out.stdout or "").strip().splitlines()
            if value:
                self.app_id = value[0].strip()
        except Exception:  # noqa: BLE001
            pass
        return self.app_id

    def launch(self) -> bool:
        """启动/激活客户端；返回是否已发出启动命令。"""
        if self.process_running():
            return True
        app_id = self._discover_app_id()
        if app_id:
            try:
                # MSIX 应用必须通过 AppsFolder 激活，不能直接跑 WindowsApps 里的 exe
                subprocess.Popen(
                    ["explorer.exe", f"shell:AppsFolder\\{app_id}"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                return True
            except Exception:  # noqa: BLE001
                pass
        try:
            os.startfile("cloudreve://")
            return True
        except Exception:  # noqa: BLE001
            return False

    def ensure_ready(self, cancel: Callable[[], bool] | None = None) -> None:
        if self.mount_exists() and self.process_running():
            return
        self.log.info("Cloudreve 挂载盘/客户端未就绪，尝试启动客户端：%s", self.mount_root)
        if not self.launch():
            raise MountNotReady(
                "Cloudreve 客户端没有启动，挂载盘也不可用。请确认客户端已安装并登录。"
            )
        deadline = time.time() + self.wait_seconds
        while time.time() < deadline:
            if cancel and cancel():
                raise MountCancelled("已取消等待 Cloudreve 挂载盘")
            if self.mount_exists() and self.process_running():
                self.log.info("Cloudreve 挂载盘已就绪：%s", self.mount_root)
                return
            time.sleep(2)
        raise MountNotReady(
            f"等待 {self.wait_seconds} 秒后 Cloudreve 客户端/挂载盘仍不可用：{self.mount_root}。"
            "请检查客户端是否登录、挂载位置是否被改动。"
        )

    # ---------- 上传 ----------
    def _target_path(self, remote_path: str) -> Path:
        rel = PurePosixPath(remote_path.strip("/"))
        if not rel.parts or any(p in ("", ".", "..") for p in rel.parts):
            raise MountUploadError(f"非法云端路径：{remote_path}")
        return self.mount_root.joinpath(*rel.parts)

    def upload(
        self,
        local_path: Path,
        remote_path: str,
        *,
        overwrite: bool = False,
        progress: Callable[[int, int], None] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> dict:
        local_path = Path(local_path)
        if not local_path.is_file():
            raise MountUploadError(f"本地文件不存在：{local_path}")
        size = local_path.stat().st_size
        if size == 0:
            raise MountUploadError("空文件不参与上传")

        self.ensure_ready(cancel=cancel)
        if self.min_free_bytes:
            try:
                free = shutil.disk_usage(str(self.mount_root.anchor)).free
                if free - size < self.min_free_bytes:
                    raise MountNotReady(
                        f"挂载盘所在磁盘剩余 {free / 1024 / 1024 / 1024:.1f}GB，"
                        f"低于保留线 {self.min_free_bytes / 1024 / 1024 / 1024:.1f}GB，"
                        "先清理本地缓存再上传。"
                    )
            except OSError:
                pass
        target = self._target_path(remote_path)

        def wait_remote(name: str, limit: float) -> tuple[bool, int, str]:
            """等到云端出现同大小文件；返回 (是否成功, 最后大小, 最后错误)。"""
            end = time.time() + limit
            last_size = -1
            last_error = ""
            while time.time() < end:
                if cancel and cancel():
                    raise MountCancelled("已取消等待云端上传确认")
                if not self.mount_exists():
                    raise MountNotReady("上传等待期间 Cloudreve 挂载盘消失了")
                try:
                    item = self.verifier.stat(name)
                except Exception as exc:  # noqa: BLE001
                    last_error = f"{type(exc).__name__}: {exc}"
                    item = None
                if item is not None:
                    last_size = int(item.size or 0)
                    if last_size == size:
                        return True, last_size, last_error
                time.sleep(self.poll_seconds)
            return False, last_size, last_error

        def wait_gone(name: str, limit: float) -> bool:
            end = time.time() + limit
            while time.time() < end:
                if cancel and cancel():
                    raise MountCancelled("已取消等待云端删除确认")
                try:
                    if self.verifier.stat(name) is None:
                        return True
                except Exception:  # noqa: BLE001
                    return True
                time.sleep(self.poll_seconds)
            return False

        if target.is_file() and target.stat().st_size == size and not overwrite:
            copied_at = time.time()
            self.log.info("挂载盘已有同大小缓存，等待云端确认：%s", target)
            ok, last_size, _ = wait_remote(remote_path, self.verify_timeout_seconds)
            if ok:
                return self._done(size, copied_at, True, progress)
            raise MountUploadError(
                f"挂载盘已有同大小缓存，但 {self.verify_timeout_seconds} 秒内云端没确认"
                f"（云端最后大小 {last_size}B / 本地 {size}B）。"
            )

        # Cloudreve 客户端对「原地覆盖已有文件」经常不触发上传（云端一直停在旧大小）。
        # 所以覆盖场景先删掉目标、等云端确认删除，再当新文件创建——创建事件必定同步。
        try:
            remote_now = self.verifier.stat(remote_path)
        except Exception:  # noqa: BLE001
            remote_now = None
        if remote_now is not None and (overwrite or int(remote_now.size or 0) != size):
            self.log.info("云端存在旧版（%sB），删除后重建：%s", getattr(remote_now, "size", "?"), target)
            try:
                target.unlink(missing_ok=True)
            except OSError:  # noqa: BLE001
                pass
            wait_gone(remote_path, 120)

        last_size, last_error = -1, ""
        for attempt in range(2):
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(local_path, target)
                copied_at = time.time()
                self.log.info("已复制到挂载盘（等待云端确认）：%s（第 %d 次）", target, attempt + 1)
            except OSError as exc:
                raise MountNotReady(
                    f"写入 Cloudreve 挂载盘失败（客户端可能已退出或登录失效）：{exc}"
                ) from exc
            if progress:
                progress(35, size)

            ok, last_size, last_error = wait_remote(
                remote_path, self.verify_timeout_seconds if attempt == 0 else max(180, self.verify_timeout_seconds // 2)
            )
            if ok:
                return self._done(size, copied_at, False, progress)

            if attempt == 0:
                self.log.warning("云端未确认（最后 %sB / 本地 %sB），删除后重建：%s",
                                 last_size, size, target)
                try:
                    target.unlink(missing_ok=True)
                except OSError:  # noqa: BLE001
                    pass
                wait_gone(remote_path, 90)

        raise MountUploadError(
            f"已复制到挂载盘，但云端始终没有出现同大小文件"
            f"（云端最后大小 {last_size}B / 本地 {size}B）。"
            f"{(' 最后错误：' + last_error) if last_error else ''}"
            "；请确认 Cloudreve 客户端已登录、未被暂停同步。"
        )

    def _done(self, size: int, copied_at: float, existed: bool, progress) -> dict:
        if progress:
            progress(75, size)
        elapsed = max(time.time() - copied_at, 0.01)
        return {
            "size": size,
            "elapsed": round(elapsed, 1),
            "speed_kbps": round(size / 1024 / elapsed, 1),
            "verified": True,
            "existed": existed,
            "backend": "cloudreve_mount",
        }
