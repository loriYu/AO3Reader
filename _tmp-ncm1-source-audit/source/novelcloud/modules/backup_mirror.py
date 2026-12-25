"""备份网盘镜像：把主盘已校验的正本批量补一份到备份网盘。

口径（用户拍板）：
- 只镜像正本（``book_files.is_current=1``），被淘汰的重复副本不进备份盘。
- 批量镜像：平时只传主盘，手动/定时把「主盘有、备份盘缺」的正本补过去；
  不做实时双传（上传流量不翻倍）。
- 删除跟随：彻底删除时备份盘副本一并删除（与主盘一致）；进回收站阶段只标记、不物理删。
- 未配置备份盘（角色=backup 且启用）时所有方法安全空转，不影响主链路。
"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from ..constants import LocationKind
from ..core.logs import audit, get_logger
from ..db.models import BookContent, BookFile, FileLocation


class BackupMirrorService:
    def __init__(self, ctx):
        self.ctx = ctx

    # ---------- 账户 ----------
    def backup_accounts(self) -> list[dict]:
        return [
            a for a in self.ctx.accounts.list_accounts()
            if a["role"] == "backup" and a["enabled"]
        ]

    def _client(self, account_id: int):
        return self.ctx.accounts.client(account_id)

    # ---------- 待镜像清单 ----------
    def missing_plan(self) -> list[dict]:
        """主盘已校验正本中，备份盘还没有镜像的条目。"""
        plan: list[dict] = []
        with self.ctx.db.session() as s:
            rows = (
                s.query(FileLocation)
                .join(BookFile, FileLocation.file_id == BookFile.file_id)
                .filter(
                    FileLocation.kind == LocationKind.CLOUD,
                    FileLocation.state == "verified",
                    BookFile.is_current.is_(True),
                )
                .all()
            )
            for loc in rows:
                existing = s.query(FileLocation).filter(
                    FileLocation.file_id == loc.file_id,
                    FileLocation.kind == LocationKind.BACKUP,
                ).first()
                if existing:
                    continue
                plan.append({
                    "file_id": loc.file_id,
                    "cloud_path": loc.path,
                    "size": loc.size,
                    "sha256": loc.sha256,
                })
        return plan

    # ---------- 本地源 ----------
    def _local_source(self, file_id: str) -> Path | None:
        with self.ctx.db.session() as s:
            loc = s.query(FileLocation).filter(
                FileLocation.file_id == file_id,
                FileLocation.kind == LocationKind.LOCAL,
                FileLocation.state == "verified",
            ).first()
        if loc and loc.path and Path(loc.path).exists():
            return Path(loc.path)
        return None

    # ---------- 批量镜像 ----------
    def mirror_missing(self, progress=None) -> dict:
        accounts = self.backup_accounts()
        if not accounts:
            return {"mirrored": 0, "failed": [],
                    "message": "未配置备份网盘（角色=备份网盘），跳过"}
        plan = self.missing_plan()
        mirrored, failed = 0, []
        for item in plan:
            for acc in accounts:
                try:
                    self._mirror_one(acc, item)
                    mirrored += 1
                except Exception as exc:  # noqa: BLE001
                    failed.append(f"{Path(item['cloud_path']).name}：{exc}")
                    get_logger().warning("备份镜像失败", exc_info=True)
            if progress:
                progress(mirrored, len(plan))
        audit(self.ctx.db, "backup", "mirror",
              f"备份盘镜像：补传 {mirrored} 份，失败 {len(failed)}")
        return {"mirrored": mirrored, "failed": failed}

    def _mirror_one(self, acc: dict, item: dict) -> None:
        client = self._client(acc["id"])
        remote = item["cloud_path"]
        # 远端已存在则只补登记（幂等，不重复传）
        if client.exists(remote):
            self._record_backup(item, acc["id"], remote)
            return

        local = self._local_source(item["file_id"])
        tmp_dir: Path | None = None
        if local is None:
            # 本地已清理：从主盘回源下载到临时目录，再传备份盘
            primary = self.ctx.accounts.primary()
            if not primary:
                raise ValueError("没有可用主网盘，无法回源补传")
            primary_client = self._client(primary["id"])
            tmp_dir = Path(tempfile.mkdtemp(prefix="ncm_bak_"))
            local = tmp_dir / Path(remote).name
            primary_client.download(remote, local)
        try:
            parent = remote.rsplit("/", 1)[0]
            if parent:
                client.mkdirs(parent)
            client.upload(local, remote, overwrite=False)
            self._record_backup(item, acc["id"], remote)
        finally:
            if tmp_dir is not None:
                shutil.rmtree(tmp_dir, ignore_errors=True)

    def _record_backup(self, item: dict, account_id: int, remote: str) -> None:
        with self.ctx.db.session() as s:
            dup = s.query(FileLocation).filter(
                FileLocation.file_id == item["file_id"],
                FileLocation.kind == LocationKind.BACKUP,
                FileLocation.account_id == account_id,
                FileLocation.path == remote,
            ).first()
            if dup is None:
                s.add(FileLocation(
                    file_id=item["file_id"], kind=LocationKind.BACKUP, path=remote,
                    state="verified", size=item["size"], sha256=item["sha256"],
                    account_id=account_id, note="备份网盘镜像",
                ))

    # ---------- 删除跟随 ----------
    def delete_backup_for_books(self, book_ids: list[str]) -> dict:
        """彻底删除时跟随删备份盘副本；远端删成功才清 DB 记录。"""
        accounts = self.backup_accounts()
        deleted, failed = [], []
        if not accounts or not book_ids:
            return {"deleted": [], "failed": []}

        with self.ctx.db.session() as s:
            locs = (
                s.query(FileLocation)
                .join(BookFile, FileLocation.file_id == BookFile.file_id)
                .join(BookContent, BookFile.content_id == BookContent.content_id)
                .filter(
                    BookContent.book_id.in_(book_ids),
                    FileLocation.kind == LocationKind.BACKUP,
                )
                .all()
            )

        by_acc: dict[int, list[FileLocation]] = {}
        for loc in locs:
            by_acc.setdefault(loc.account_id or 0, []).append(loc)

        for acc_id, items in by_acc.items():
            try:
                client = self._client(acc_id)
            except Exception as exc:  # noqa: BLE001
                for loc in items:
                    failed.append(f"备份盘 #{acc_id}：{Path(loc.path).name}：{exc}")
                continue
            for loc in items:
                try:
                    if client.exists(loc.path):
                        client.delete(loc.path)
                    deleted.append(loc.path)
                except Exception as exc:  # noqa: BLE001
                    failed.append(f"{Path(loc.path).name}：{exc}")

        # 只清远端删成功的记录；失败的保留，交给对账兜底
        ok_paths = set(deleted)
        with self.ctx.db.session() as s:
            for loc in locs:
                if loc.path in ok_paths:
                    row = s.get(FileLocation, loc.location_id)
                    if row is not None:
                        s.delete(row)

        audit(self.ctx.db, "backup", "delete",
              f"备份盘跟随删除 {len(deleted)} 份，失败 {len(failed)}")
        return {"deleted": deleted, "failed": failed}
