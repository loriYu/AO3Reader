"""百度分享下载任务：下载到 Inbox，再交给现有导入流水线。"""
from __future__ import annotations

import time
from pathlib import Path

from ..core.logs import get_logger
from ..core.tasks import TaskCancelled
from ..core.util import human_size
from .baidu_pan import BaiduPanClient, BaiduPanError, parse_share_url


class BaiduSharePipeline:
    def __init__(self, app):
        self.app = app
        self.log = get_logger("novelcloud.baidu")

    def __call__(self, ctx) -> None:
        account_id = ctx.payload.get("account_id")
        cookies = self.app.baidu_auth.cookies()
        if account_id and not cookies:
            raise ValueError("百度网盘 Cookie 已被清除，请重新设置")

        share_url = str(ctx.payload.get("share_url") or "").strip()
        password = str(ctx.payload.get("pwd") or "").strip()
        if not share_url:
            raise ValueError("分享链接为空")

        dest = (
            Path(self.app.config.dir("inbox"))
            / "百度分享"
            / time.strftime("%Y%m%d_%H%M%S")
        )
        dest.mkdir(parents=True, exist_ok=True)

        client = BaiduPanClient(cookies)
        ctx.progress(1, "正在读取百度分享目录…")
        ref = parse_share_url(share_url, password)
        entries = client.all_share_entries(ref)
        need = sum(int(e.size or 0) for e in entries if not e.is_dir)
        ok, message = self.app.safety.ensure_free_space(dest, need)
        if not ok:
            raise RuntimeError(
                f"这个分享约需 {human_size(need)}，{message}；"
                "请先清理磁盘或把下载目录改到空间更大的盘"
            )

        state = {"pct": -1, "at": 0.0}

        def progress(done: int, total: int, label: str) -> None:
            ctx.checkpoint()
            pct = int(done * 100 / total) if total else 0
            now = time.monotonic()
            # 每 MB 都写一次任务表太费 SQLite；进度没跨 1% 且不到 1 秒就跳过
            if pct <= state["pct"] and now - state["at"] < 1.0:
                return
            state["pct"] = pct
            state["at"] = now
            ctx.progress(
                max(1, min(99, pct)),
                f"{label} {human_size(done)} / {human_size(total)}",
            )

        try:
            files = client.download_share(
                share_url, password, dest,
                progress=progress,
                checkpoint=ctx.checkpoint,
            )
        except TaskCancelled:
            raise
        except BaiduPanError:
            raise
        except Exception as exc:  # noqa: BLE001
            self.log.warning("百度分享下载异常", exc_info=True)
            raise RuntimeError(f"百度分享下载失败：{type(exc).__name__}：{exc}") from exc

        ctx.patch(download_dir=str(dest), downloaded_files=[str(p) for p in files])
        ctx.progress(99, f"已下载 {len(files)} 个文件，正在提交导入…")

        ids = self.app.importer.enqueue_folder(dest, source_kind="baidu-share")
        skipped = list(getattr(self.app.importer, "last_skipped", []) or [])
        ctx.patch(import_task_ids=ids, skipped=skipped[:20])
        if not ids:
            if skipped and all(item.get("kind") == "already" for item in skipped):
                ctx.progress(100, f"下载 {len(files)} 个文件，但它们在库里都有记录，未重复导入")
                return
            if skipped:
                reasons = "；".join(
                    f"{item.get('name')}（{item.get('reason')}）" for item in skipped[:5]
                )
                raise RuntimeError(f"下载完成，但没有可导入的文件：{reasons}")
            raise RuntimeError("下载完成，但没有可导入的文件")
        ctx.progress(
            100,
            f"下载 {len(files)} 个文件，已提交 {len(ids)} 个导入任务；"
            "导入进度和核对窗会照常出现",
        )
