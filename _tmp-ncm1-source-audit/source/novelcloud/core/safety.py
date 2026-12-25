"""统一安全管理层。

所有移动、覆盖、删除、清理都必须经过这里：
    1. 路径必须位于允许的工作目录内；
    2. 默认不覆盖任何已存在文件；
    3. 删除前必须校验文件哈希，并且只能删除 PendingDelete 目录中登记过的文件；
    4. 每一步都写审计日志。
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from ..config import Config
from .logs import audit
from .util import force_unlink, human_size, sha256_file

MANIFEST_NAME = "_pending_delete.json"


class SafetyError(Exception):
    pass


class Safety:
    def __init__(self, config: Config, db=None):
        self.config = config
        self.db = db

    # ---------- 路径守卫 ----------
    def root(self, key: str) -> Path:
        return self.config.dir(key).resolve()

    def _roots(self) -> dict[str, Path]:
        return {k: self.root(k) for k in ("inbox", "processed", "failed", "temp", "pending_delete", "library")}

    def is_inside(self, path: Path, root: Path) -> bool:
        try:
            path = Path(path).resolve()
            root = Path(root).resolve()
        except OSError:
            return False
        return path == root or root in path.parents

    def assert_inside(self, path: Path, root_key: str) -> Path:
        path = Path(path).resolve()
        if not self.is_inside(path, self.root(root_key)):
            raise SafetyError(f"路径不在允许的 {root_key} 目录内：{path}")
        return path

    def assert_any_workspace(self, path: Path) -> Path:
        path = Path(path).resolve()
        for key in self._roots():
            if self.is_inside(path, self.root(key)):
                return path
        raise SafetyError(f"路径不在工作区内：{path}")

    @staticmethod
    def unique_path(path: Path) -> Path:
        """同名时追加 (1)(2)…，绝不覆盖。"""
        path = Path(path)
        if not path.exists():
            return path
        stem, suffix, parent = path.stem, path.suffix, path.parent
        for index in range(1, 1000):
            candidate = parent / f"{stem} ({index}){suffix}"
            if not candidate.exists():
                return candidate
        raise SafetyError(f"无法为 {path.name} 找到不冲突的文件名")

    def ensure_free_space(self, target_dir: Path, need_bytes: int) -> tuple[bool, str]:
        try:
            free = shutil.disk_usage(target_dir).free
        except OSError as exc:
            return False, f"无法读取磁盘空间：{exc}"
        guard = int(self.config.get("min_free_gb", 5)) * 1024 ** 3
        if free - need_bytes < guard:
            return False, f"剩余空间不足（可用 {human_size(free)}，需要 {human_size(need_bytes)}，警戒 {human_size(guard)}）"
        return True, ""

    # ---------- 移动/复制 ----------
    def move(self, src: Path, dst: Path, reason: str, task_id: str = "", allow_overwrite: bool = False) -> Path:
        src, dst = Path(src), Path(dst)
        if not src.exists():
            raise SafetyError(f"源文件不存在：{src}")
        if dst.exists() and not allow_overwrite:
            dst = self.unique_path(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        size = src.stat().st_size if src.is_file() else 0
        if src.is_file():
            ok, msg = self.ensure_free_space(dst.parent, size)
            if not ok:
                raise SafetyError(msg)
        try:
            shutil.move(str(src), str(dst))
        except Exception as exc:  # noqa: BLE001
            raise SafetyError(f"移动失败：{exc}") from exc
        if src.exists():
            raise SafetyError(f"移动后源文件仍然存在：{src}")
        audit(self.db, "safety", "move", f"{src.name} → {dst}", task_id=task_id, detail=reason)
        return dst

    def copy_verified(self, src: Path, dst: Path, reason: str, task_id: str = "") -> Path:
        src, dst = Path(src), Path(dst)
        if not src.is_file():
            raise SafetyError(f"源文件不存在或不是文件：{src}")
        if dst.exists():
            dst = self.unique_path(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        ok, msg = self.ensure_free_space(dst.parent, src.stat().st_size)
        if not ok:
            raise SafetyError(msg)
        shutil.copy2(src, dst)
        if sha256_file(src) != sha256_file(dst):
            dst.unlink(missing_ok=True)
            raise SafetyError(f"复制校验失败，已删除不完整副本：{dst}")
        audit(self.db, "safety", "copy", f"{src.name} → {dst}", task_id=task_id, detail=reason)
        return dst

    def write_text_atomic(self, path: Path, text: str, encoding: str = "utf-8", newline: str | None = None) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "w", encoding=encoding, newline=newline) as fh:
            fh.write(text)
        path = self.unique_path(path) if path.exists() else path
        tmp.replace(path)
        return path

    # ---------- 待删除区 ----------
    @property
    def _manifest_path(self) -> Path:
        return self.root("pending_delete") / MANIFEST_NAME

    def _load_manifest(self) -> dict:
        path = self._manifest_path
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_manifest(self, data: dict) -> None:
        self._manifest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._manifest_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._manifest_path)

    def to_pending_delete(self, src: Path, reason: str, task_id: str = "", extra: dict | None = None) -> Path:
        """把待删除文件移入待删除区并登记哈希，用户确认后才真正删除。"""
        src = Path(src)
        if not src.exists():
            raise SafetyError(f"待删除文件不存在：{src}")
        if not src.is_file():
            raise SafetyError("待删除区只接受文件")
        digest = sha256_file(src)
        stamp = datetime.now().strftime("%Y%m%d")
        dest_dir = self.root("pending_delete") / stamp
        dest = self.unique_path(dest_dir / src.name)
        moved = self.move(src, dest, reason=f"待删除：{reason}", task_id=task_id)
        manifest = self._load_manifest()
        key = str(moved.relative_to(self.root("pending_delete"))).replace("\\", "/")
        manifest[key] = {
            "sha256": digest,
            "size": moved.stat().st_size,
            "reason": reason,
            "task_id": task_id,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "extra": extra or {},
        }
        self._save_manifest(manifest)
        return moved

    def pending_delete_items(self) -> list[dict]:
        manifest = self._load_manifest()
        root = self.root("pending_delete")
        items = []
        for rel, info in manifest.items():
            path = root / rel
            items.append({"rel": rel, "path": path, "exists": path.exists(), **info})
        return items

    def delete_pending(self, path: Path, reason: str, task_id: str = "") -> bool:
        """真正删除：必须位于 PendingDelete、必须在清单中、哈希必须一致。"""
        root = self.root("pending_delete")
        path = self.assert_inside(path, "pending_delete")
        rel = str(path.relative_to(root)).replace("\\", "/")
        manifest = self._load_manifest()
        info = manifest.get(rel)
        if info is None:
            raise SafetyError("该文件未在待删除清单中登记，拒绝删除")
        if not path.exists():
            manifest.pop(rel, None)
            self._save_manifest(manifest)
            return False
        if path.is_dir():
            raise SafetyError("待删除区只删除文件")
        actual = sha256_file(path)
        if info.get("sha256") and actual != info["sha256"]:
            raise SafetyError("文件哈希与登记不一致（可能被改动），拒绝删除")
        # 从压缩包 / 网盘抓下来的文件常带「只读」属性（ReadOnly, Archive）。
        # Windows 上带只读位的文件 unlink 会直接 WinError 5「拒绝访问」，
        # 以前就在这里卡住，报「11 个删掉、19 个拒绝访问」。统一走 force_unlink。
        force_unlink(path)
        manifest.pop(rel, None)
        self._save_manifest(manifest)
        audit(self.db, "safety", "delete", f"已删除 {rel}", task_id=task_id, level="WARNING", detail=reason)
        return True

    def purge_expired_pending(self, days: int = 7) -> int:
        """清理超过 N 天仍在待删除区的残留（默认 7 天，需用户开启）。"""
        removed = 0
        cutoff = datetime.now().timestamp() - days * 86400
        for info in self.pending_delete_items():
            path = info["path"]
            if not path.exists():
                continue
            if path.stat().st_mtime < cutoff:
                try:
                    self.delete_pending(path, reason=f"待删除区超过 {days} 天自动清理")
                    removed += 1
                except SafetyError:
                    continue
        return removed

    # ---------- 临时目录清理 ----------
    def cleanup_temp_task_dir(self, path: Path, task_id: str = "") -> None:
        """只允许清理 Temp 目录内部的子目录。"""
        path = Path(path)
        temp_root = self.root("temp")
        path = self.assert_inside(path, "temp")
        if path == temp_root:
            raise SafetyError("拒绝删除 Temp 根目录本身")
        if path.exists():
            shutil.rmtree(path)
            audit(self.db, "safety", "cleanup_temp", f"清理临时目录 {path}", task_id=task_id)

    # ---------- 清理前置条件 ----------
    @staticmethod
    def can_clean_local(locations: list[dict], now_ts: float | None = None) -> tuple[bool, str]:
        """本地文件清理检查：必须云端存在、大小一致、哈希已校验。"""
        import time

        now = now_ts or time.time()
        cloud = [loc for loc in locations if loc.get("kind") == "cloud"]
        if not cloud:
            return False, "云端没有该文件的记录"
        verified = [loc for loc in cloud if loc.get("state") == "verified"]
        if not verified:
            return False, "云端文件尚未校验通过"
        local = [loc for loc in locations if loc.get("kind") == "local"]
        for loc in local:
            for cl in verified:
                if loc.get("sha256") and cl.get("sha256") and loc["sha256"] != cl["sha256"]:
                    return False, "本地与云端哈希不一致"
                if loc.get("size") and cl.get("size") and loc["size"] != cl["size"]:
                    return False, "本地与云端大小不一致"
                break
        if not any(loc.get("retain_until") and loc["retain_until"] <= now for loc in local):
            return False, "尚未到清理时间"
        return True, "可以清理"


def check_archive_delete_conditions(
    *, extract_ok: bool, files_valid: bool, post_done: bool, password_ok: bool = True, complete: bool = True
) -> tuple[bool, str]:
    """原始压缩包能否进入待删除区的判定。"""
    if not password_ok:
        return False, "密码错误，不能删除原包"
    if not complete:
        return False, "解压不完整，不能删除原包"
    if not extract_ok:
        return False, "解压失败，不能删除原包"
    if not files_valid:
        return False, "解压出的文件无效，不能删除原包"
    if not post_done:
        return False, "后续归档/上传未完成，不能删除原包"
    return True, "满足待删除条件"
