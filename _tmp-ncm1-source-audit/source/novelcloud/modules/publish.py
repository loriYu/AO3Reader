# -*- coding: utf-8 -*-
"""一键发布目录：手机索引(JSONL.GZ) + HTML 索引，两份一起生成并上传网盘。

设计约束（都是踩过的坑）：
- 两件事共用一次「读书库」，但各自成文：两份都只收「云端已验证、能下载」的书，
  本地还没上传的书不进目录（否则卡片上的下载链接和路径是假的）。
- 上传必须串行：这个云盘网关对并发写盘没有收益，还会偶发 424/524。
- 某一步失败不连累后面：两份目录互相独立，先把能更新的更新掉，
  最后统一报告哪一步没成。

说明：静态 OPDS 目录暂不在一键发布里跑（用户暂时不用）；OPDS 模块与单独入口保留。
"""
from __future__ import annotations

import time

from ..constants import APP_VERSION

SIGNATURE_KEY = "publish_signature"
SIGNATURE_AT_KEY = "publish_signature_at"


class PublishService:
    """把两份「云库目录」合成一个动作。"""

    def __init__(self, ctx):
        self.ctx = ctx

    # ---------- 变化检测 ----------
    def current_signature(self) -> dict:
        return self.ctx.library_index.cloud_signature()

    def published_signature(self) -> str:
        return str(self.ctx.config.get(SIGNATURE_KEY, "") or "")

    def pending(self) -> bool:
        """云端数据相对上次发布有没有变化。没发过（空值）不算待更新。"""
        published = self.published_signature()
        if not published:
            return False
        try:
            key = self.ctx.library_index.signature_key(self.current_signature())
        except Exception:  # noqa: BLE001
            return False
        return key != published

    def baseline_if_empty(self) -> None:
        """第一次跑（还没记录过发布指纹）时静默记一次，避免一启动就弹提示。"""
        if self.published_signature():
            return
        self._mark_published()

    def _mark_published(self) -> None:
        try:
            key = self.ctx.library_index.signature_key(self.current_signature())
        except Exception:  # noqa: BLE001
            return
        self.ctx.config.set(SIGNATURE_KEY, key)
        self.ctx.config.set(
            SIGNATURE_AT_KEY, time.strftime("%Y-%m-%d %H:%M:%S")
        )
        try:
            self.ctx.config.save()
        except Exception:  # noqa: BLE001
            pass

    # ---------- 执行 ----------
    def run(self, progress=None, cancel=None) -> tuple[bool, str, dict]:
        info: dict = {"version": APP_VERSION, "steps": {}}

        def cancelled() -> bool:
            return bool(cancel and cancel())

        def report(pct: int, text: str) -> None:
            if progress:
                try:
                    progress(int(pct), 100, text)
                except Exception:  # noqa: BLE001
                    pass

        # ① 手机索引 —— 3 MB 级，走挂载盘，占 0–50%
        report(0, "①/② 生成并上传手机索引…")
        try:
            ok2, msg2, mob_info = self.ctx.library_index.export_mobile(push=True)
        except Exception as exc:  # noqa: BLE001
            ok2, msg2, mob_info = False, f"手机索引异常：{type(exc).__name__}：{exc}", {}
        info["steps"]["mobile"] = {"ok": ok2, "message": msg2, "info": mob_info}
        if cancelled():
            return False, "已取消发布：手机索引中断，HTML 未处理。", info

        # ② HTML 索引 —— 8–9 MB 级，占 50–100%
        report(50, "②/② 生成并上传 HTML 索引…")
        try:
            ok3, msg3, html_info = self.ctx.library_index.export(push=True)
        except Exception as exc:  # noqa: BLE001
            ok3, msg3, html_info = False, f"HTML 索引异常：{type(exc).__name__}：{exc}", {}
        info["steps"]["html"] = {"ok": ok3, "message": msg3, "info": html_info}

        ok = bool(ok2 and ok3)
        info["all_ok"] = ok
        if ok:
            self._mark_published()

        lines = [
            ("✅ " if ok else "⚠️ ") + "发布结果",
            "手机索引：" + ("成功" if ok2 else "失败"),
            "HTML 索引：" + ("成功" if ok3 else "失败"),
        ]
        for key, label in (("mobile", "手机索引"), ("html", "HTML")):
            step = info["steps"].get(key) or {}
            if not step.get("ok"):
                lines.append(f"　{label} 失败原因：{step.get('message')}")
            else:
                lines.append(f"　{label}：{step.get('message')}")
        return ok, "\n".join(lines), info
