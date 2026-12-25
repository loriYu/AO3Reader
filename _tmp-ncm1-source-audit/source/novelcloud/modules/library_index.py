# -*- coding: utf-8 -*-
"""书库索引 HTML：从当前库生成单文件索引，并可同步上传到主网盘。"""
from __future__ import annotations

import base64
import gzip
import json
import os
import re
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from ..constants import APP_VERSION
from .upload import UploadRouter, cloud_letter
from .webdav import WebDAVError

ROOT = "小说书库"
REMOTE_DIR = "小说书库"
REMOTE_NAME = "书库索引.html"
MOBILE_NAME = "书库索引.jsonl.gz"
DIR_MAP = {"已完结": "已完结", "未完结": "未完结"}
SUMMARY_LIMITS = (300, 150, 120, 90, 60, 45, 30, 20, 10, 0)
MOBILE_SUMMARY_LIMIT = 60

# 热点/弱网下网关会偶发 424、524 或直接断连；这类失败重试通常能过。
RETRY_STATUS = {408, 423, 424, 425, 429, 500, 502, 503, 504, 524}
RETRY_ATTEMPTS = 2
RETRY_DELAYS = (2.0,)
# 主索引重试仍失败时，用这个预算再生成一份更轻的，专门应付弱网。
FALLBACK_BUDGET = 1_600_000


def _is_transient_error(exc: Exception) -> bool:
    if isinstance(exc, WebDAVError):
        if exc.status in RETRY_STATUS:
            return True
        text = f"{exc} {getattr(exc, 'detail', '')}".lower()
        return any(k in text for k in ("上传中断", "connection", "timeout", "timed out", "断开"))
    text = f"{type(exc).__name__} {exc}".lower()
    return any(k in text for k in ("connection", "timeout", "timed out", "network", "连接", "超时"))



def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("\u3000", " ")).strip()


def _summary_of(head: str) -> str:
    """旧书没有 books.summary 时，从正文开头抓一段文案。"""
    s = _clean(head)
    if not s:
        return ""
    m = re.search(
        r"(?:文案|内容简介|简介)[：:]?(.*?)(?=内容标签|搜索关键字|一句话简介|作品简评|主角[:：]|配角[:：]|$)",
        s,
        re.S,
    )
    text = _clean(m.group(1)) if m else ""
    if not text:
        lines = [x.strip() for x in re.split(r"[\r\n]+", s) if x.strip()]
        lines = [x for x in lines if not re.match(r"^(《|书名|作者|内容标签|搜索关键字|一句话简介|作品简评)", x)]
        text = _clean(" ".join(lines[:3]))
    return text


def _tags_of(raw: str) -> tuple[list[str], str]:
    try:
        items = json.loads(raw or "[]")
    except Exception:
        items = []
    tags, groups = [], []
    for item in items:
        if isinstance(item, dict):
            t = str(item.get("t") or "").strip()
            g = str(item.get("g") or "").strip()
            if t:
                tags.append(t)
                if g:
                    groups.append(f"{g}·{t}")
        elif isinstance(item, str) and item.strip():
            tags.append(item.strip())
    # 去重但保持顺序
    tags = list(dict.fromkeys(tags))
    groups = list(dict.fromkeys(groups))
    return tags[:8], "  ".join(groups)


class LibraryIndexService:
    """生成书库索引 HTML；大文件用 gzip+base64 内嵌，避开单文件上传上限。"""

    def __init__(self, ctx):
        self.ctx = ctx

    @property
    def local_path(self) -> Path:
        return self.ctx.config.data_root / REMOTE_NAME

    def _db_path(self) -> str:
        db = getattr(self.ctx, "db", None)
        path = getattr(db, "db_path", None)
        if path:
            return str(path)
        return str(self.ctx.config.data_root / "Database" / "library.db")

    def _dav_base(self) -> str:
        try:
            account = self.ctx.accounts.primary()
            if not account:
                return ""
            base = (account.get("base_url") or "").rstrip("/")
            root = (account.get("root_path") or "").strip("/")
            return f"{base}/{root}" if root else base
        except Exception:
            return ""

    def _web_base(self) -> str:
        """Cloudreve 文件页入口：WebDAV 基地址去掉 /dav。"""
        try:
            account = self.ctx.accounts.primary()
            if not account:
                return ""
            base = (account.get("base_url") or "").rstrip("/")
            if base.endswith("/dav"):
                base = base[:-4]
            return base
        except Exception:
            return ""

    def fetch_rows(self, *, include_unconfirmed: bool = False) -> list[dict]:
        """给 OPDS 等下游用的当前书库快照；只读，不改 HTML 的生成路径。

        include_unconfirmed=True 时不过滤「待确认」的书（OPDS 只关心云端能不能下载）。
        """
        return self._fetch(include_unconfirmed=include_unconfirmed)

    def _fetch(self, *, include_unconfirmed: bool = False) -> list[dict]:
        only_confirmed = "" if include_unconfirmed else " AND COALESCE(b.needs_confirm, 0) = 0"
        con = sqlite3.connect(f"file:{self._db_path()}?mode=ro", uri=True, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            acc_kinds = {
                int(aid): kind for aid, kind in con.execute(
                    "SELECT id, kind FROM accounts"
                ).fetchall()
            }

            def _disk(account_id) -> str:
                # 盘标识：s3 协议→s3，其余（webdav/cloudreve）→webdav；查不到保底 webdav。
                if account_id is None:
                    return "webdav"
                return "s3" if acc_kinds.get(int(account_id)) == "s3" else "webdav"

            rows = con.execute(
                """
                WITH candidates AS (
                    SELECT b.book_id, b.title, b.author, b.completion, b.updated_at, b.update_seq,
                           b.tags AS db_tags, b.summary AS db_summary, b.rating AS db_rating,
                           COALESCE(b.body_cleaned, 0) AS db_cleaned,
                           bf.current_name, bf.original_name, bf.format, bf.size, bf.chars,
                           bf.chapter_count, bf.last_chapter, bf.head_sample,
                           (SELECT fl.path FROM file_locations fl
                              WHERE fl.file_id = bf.file_id AND fl.kind = 'cloud'
                                AND fl.state = 'verified' LIMIT 1) AS cloud_path,
                           (SELECT fl.account_id FROM file_locations fl
                              WHERE fl.file_id = bf.file_id AND fl.kind = 'cloud'
                                AND fl.state = 'verified' LIMIT 1) AS cloud_account,
                           ROW_NUMBER() OVER (
                               PARTITION BY b.book_id
                               ORDER BY
                                   CASE WHEN EXISTS (
                                       SELECT 1 FROM file_locations fl2
                                        WHERE fl2.file_id = bf.file_id AND fl2.kind = 'cloud'
                                          AND fl2.state = 'verified'
                                   ) THEN 0 ELSE 1 END,
                                   COALESCE(bf.chars, 0) DESC,
                                   COALESCE(bf.size, 0) DESC
                           ) AS rn
                      FROM books b
                      LEFT JOIN book_contents bc
                             ON bc.book_id = b.book_id AND bc.kind = 'main'
                      LEFT JOIN book_files bf
                             ON bf.content_id = bc.content_id AND bf.is_current = 1
                     WHERE b.deleted_at IS NULL{only_confirmed}
                )
                SELECT * FROM candidates WHERE rn = 1 ORDER BY updated_at DESC
                """.format(only_confirmed=only_confirmed)
            ).fetchall()
        finally:
            con.close()

        out: list[dict] = []
        for r in rows:
            name = r["current_name"] or ""
            cloud = (r["cloud_path"] or "").strip("/")
            cloud_verified = bool(cloud)
            if not cloud and name:
                # HTML 索引保留未上传的书时，给出和 UploadPipeline 一致的预期路径；
                # 安卓索引必须用 cloud_verified 过滤，不能把这些预期路径当可下载地址。
                category = DIR_MAP.get(r["completion"], "完结未知")
                letter = cloud_letter(r["title"] or "")
                cloud = f"{ROOT}/{category}/{letter}/{name}"

            tags, tag_groups = _tags_of(r["db_tags"] or "[]")
            summary = _clean(r["db_summary"] or "") or _summary_of(r["head_sample"] or "")

            seq = int(r["update_seq"] or 0)
            if seq > 0:
                up = f"更{seq}"
            elif r["last_chapter"]:
                up = re.sub(r"\s+", "", str(r["last_chapter"]))[:14]
            else:
                up = ""

            out.append({
                "id": r["book_id"],
                "t": r["title"] or "",
                "a": r["author"] or "",
                "c": r["completion"] or "未知",
                "n": name,
                "f": (r["format"] or "").lower(),
                "s": int(r["size"] or 0),
                "z": int(r["chars"] or 0),
                "ch": int(r["chapter_count"] or 0),
                "u": str(r["updated_at"] or ""),
                "up": up,
                "tg": tags,
                "tgf": tag_groups,
                "sm": summary,
                "p": cloud,
                "d": _disk(r["cloud_account"]),
                "cloud_verified": cloud_verified,
                "rt": int(r["db_rating"] or 0),
                "cl": bool(r["db_cleaned"]),
            })
        return out

    def _build(
        self,
        rows: list[dict],
        summary_limit: int,
        dav_base: str,
        web_base: str,
        *,
        compact: bool = False,
    ) -> tuple[str, int]:
        if compact:
            # 上传版用数组格式：去掉重复字段名，路径去掉固定前缀，文件名能由
            # 路径推导时留空，再配合 gzip 9，22k 本书可压到 1.7 MB 左右。
            compact_rows = []
            for row in rows:
                cloud = str(row.get("p") or "")
                if cloud.startswith(f"{ROOT}/"):
                    cloud = cloud[len(ROOT) + 1:]
                name = str(row.get("n") or "")
                if cloud and PurePosixPath(cloud).name == name:
                    name = ""
                compact_rows.append([
                    row.get("t") or "",
                    row.get("a") or "",
                    row.get("c") or "",
                    name,
                    int(row.get("s") or 0),
                    int(row.get("z") or 0),
                    str(row.get("u") or "")[:10],
                    row.get("up") or "",
                    row.get("tg") or [],
                    (row.get("sm") or "")[:summary_limit],
                    cloud,
                    int(row.get("ch") or 0),
                    row.get("d") or "webdav",
                    int(row.get("rt") or 0),
                    bool(row.get("cl") or False),
                ])
            data = json.dumps(compact_rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            packed = base64.b64encode(gzip.compress(data, 9, mtime=0)).decode("ascii")
        else:
            simple = []
            for row in rows:
                d = dict(row)
                d["sm"] = (d.get("sm") or "")[:summary_limit]
                d.pop("tgf", None)  # 标签分组只用于旧版 tooltip，压缩索引里省掉
                d.pop("cloud_verified", None)  # 内部标记，HTML 里用 p 就够
                simple.append(d)
            data = json.dumps(simple, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            packed = base64.b64encode(gzip.compress(data, 6, mtime=0)).decode("ascii")

        tpl_path = Path(__file__).resolve().parent.parent / "assets" / "library_index.html"
        tpl = tpl_path.read_text(encoding="utf-8")
        html = (tpl
                .replace("__GEN__", datetime.now().strftime("%Y-%m-%d %H:%M"))
                .replace("__TOTAL__", str(len(rows)))
                .replace("__SUMMARY_NOTE__", str(summary_limit))
                .replace("__SUMMARY_LIMIT__", str(summary_limit))
                .replace("__DATA_B64__", packed)
                .replace("__WEB__", json.dumps(web_base, ensure_ascii=False))
                .replace("__DAV__", json.dumps(dav_base, ensure_ascii=False)))
        return html, len(html.encode("utf-8"))

    def render(self, max_html_bytes: int | None = None) -> tuple[str, dict]:
        all_rows = self._fetch()
        # HTML 也是「云端目录」，和 OPDS / 手机索引一个口径：只收云端已验证、
        # 手机上真能下载的书。本地还没上传的书不进索引，否则卡片上的下载和路径是假的。
        rows = [r for r in all_rows if r.get("cloud_verified")]
        skipped_no_cloud = len(all_rows) - len(rows)
        dav = self._dav_base()
        web = self._web_base()
        if not max_html_bytes:
            # 本地完整版：不按网盘上限压简介，默认保留 300 字。
            html, used = self._build(rows, SUMMARY_LIMITS[0], dav, web)
            return html, {
                "books": len(rows),
                "skipped_no_cloud": skipped_no_cloud,
                "summary_limit": SUMMARY_LIMITS[0],
                "size": used,
                "local": self.local_path,
                "remote": f"{REMOTE_DIR}/{REMOTE_NAME}",
                "dav": dav,
                "web": web,
                "version": APP_VERSION,
            }
        # 上传/弱网版：按目标体积挑简介截断长度，优先保留完整一点的简介。
        try:
            limit_mb = float(self.ctx.config.get("webdav_max_mb", 1.9) or 1.9)
        except Exception:
            limit_mb = 1.9
        budget = max(300_000, int(limit_mb * 1024 * 1024) - 60_000)
        if max_html_bytes:
            budget = min(budget, max(300_000, int(max_html_bytes)))
        target_mb = budget / 1048576
        html = ""
        used = 0
        chosen = 0
        for lim in SUMMARY_LIMITS:
            html, used = self._build(rows, lim, dav, web, compact=True)
            chosen = lim
            if used <= budget:
                break
        if used > budget:
            raise ValueError(
                f"索引太大（{used / 1048576:.1f} MB），超过本次可用上限 "
                f"{target_mb:.1f} MB；请在设置里提高上传上限后重试"
            )
        return html, {
            "books": len(rows),
            "skipped_no_cloud": skipped_no_cloud,
            "summary_limit": chosen,
            "size": used,
            "local": self.local_path,
            "remote": f"{REMOTE_DIR}/{REMOTE_NAME}",
            "dav": dav,
            "web": web,
            "version": APP_VERSION,
        }

    def render_mobile(self) -> tuple[bytes, dict]:
        """安卓云库用的 JSONL：只导云端已验证、手机上真能下载的书。"""
        all_rows = self._fetch()
        rows = [row for row in all_rows if row.get("cloud_verified")]
        skipped_no_cloud = len(all_rows) - len(rows)
        now_ms = int(time.time() * 1000)
        header = {
            "v": 1,
            "generated_at": now_ms,
            "count": len(rows),
            "root": ROOT,
            "source_books": len(rows),
            "no_cloud_path": 0,
            "skipped_no_cloud": skipped_no_cloud,
        }
        lines = [json.dumps(header, ensure_ascii=False, separators=(",", ":"))]
        for row in rows:
            status = row.get("c") or "未知"
            category = "完结未知" if status == "未知" else status
            mtime = 0
            try:
                mtime = int(datetime.fromisoformat(str(row.get("u") or "")).timestamp() * 1000)
            except Exception:  # noqa: BLE001
                pass
            path = row.get("p") or ""
            item = {
                "t": row.get("t") or "",
                "a": row.get("a") or "",
                "c": category,
                "s": status,
                "p": path,
                "d": row.get("d") or "webdav",
                "n": row.get("n") or PurePosixPath(path).name,
                "z": int(row.get("s") or 0),
                "m": mtime,
                "i": (row.get("sm") or "")[:MOBILE_SUMMARY_LIMIT],
                "g": "、".join(row.get("tg") or []),
                "rt": int(row.get("rt") or 0),
                "cl": bool(row.get("cl") or False),
            }
            lines.append(json.dumps(item, ensure_ascii=False, separators=(",", ":")))
        payload = gzip.compress(("\n".join(lines) + "\n").encode("utf-8"), 6)
        return payload, {
            "books": len(rows),
            "size": len(payload),
            "no_cloud_path": 0,
            "skipped_no_cloud": skipped_no_cloud,
            "local": self.local_path.with_name(MOBILE_NAME),
            "remote": f"{REMOTE_DIR}/{MOBILE_NAME}",
            "version": APP_VERSION,
        }

    def cloud_signature(self) -> dict:
        """云端目录的状态指纹：云端已验证文件数、总字节、最后校验时间。

        口径只认「云端」。本地导入但没上传的书不进指纹——那样每导一本就弹一次
        「要不要发布」，而实际目录根本没变。一次聚合查询，实测 0.02 秒。
        """
        con = sqlite3.connect(f"file:{self._db_path()}?mode=ro", uri=True, timeout=30)
        try:
            files, nbytes, verified_at = con.execute(
                "SELECT COUNT(*), COALESCE(SUM(size), 0), COALESCE(MAX(verified_at), '') "
                "FROM file_locations WHERE kind = 'cloud' AND state = 'verified'"
            ).fetchone()
        finally:
            con.close()
        return {
            "files": int(files or 0),
            "bytes": int(nbytes or 0),
            "verified_at": str(verified_at or ""),
        }

    @staticmethod
    def signature_key(sig: dict | None) -> str:
        sig = sig or {}
        return "|".join(
            str(sig.get(k, ""))
            for k in ("files", "bytes", "verified_at")
        )

    # ---------- 备份盘补传（双盘备份口径） ----------
    def _backup_clients(self) -> list[tuple[dict, object]]:
        mirror = getattr(self.ctx, "backup_mirror", None)
        if mirror is None:
            return []
        clients: list[tuple[dict, object]] = []
        for acc in mirror.backup_accounts():
            try:
                clients.append((acc, self.ctx.accounts.client(acc["id"])))
            except Exception:  # noqa: BLE001
                continue
        return clients

    def _push_backup(self, local: Path, remote: str) -> list[dict]:
        """把索引副本补传到备份盘；逐条记录成败，不打断主盘链路。"""
        results: list[dict] = []
        for acc, client in self._backup_clients():
            entry: dict = {
                "account": acc["id"],
                "backend": getattr(client, "kind", "s3"),
                "ok": False,
            }
            try:
                res = client.upload(local, remote, overwrite=True)
                entry["ok"] = True
                entry["size"] = res.get("size")
                entry["verified"] = res.get("verified")
            except Exception as exc:  # noqa: BLE001
                entry["error"] = f"{type(exc).__name__}: {exc}"
            results.append(entry)
        return results

    def export_mobile(self, push: bool = True) -> tuple[bool, str, dict]:
        """生成安卓云库用的 JSONL.GZ，并上传到网盘 小说书库/。

        3 MB 左右，超过 WebDAV 单文件上限，必须走 Cloudreve 挂载盘；挂载不在时
        才退到 WebDAV（传上去还要回读同大小才算成功，否则会留 0 字节远端文件）。
        """
        info: dict = {}
        try:
            data, info = self.render_mobile()
            local = Path(info["local"])
            local.parent.mkdir(parents=True, exist_ok=True)
            tmp = local.with_name(local.name + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, local)
            info["local_size"] = len(data)
            if not push:
                return True, f"已生成手机索引：{info['books']} 本，{len(data) / 1048576:.2f} MB（本地）", info

            account = self.ctx.accounts.primary()
            if not account:
                raise ValueError("没有主网盘账户，无法上传手机索引")

            remote = f"{REMOTE_DIR}/{MOBILE_NAME}"
            uploaded_by = ""
            mount_dir = Path(self.ctx.config.cloudreve_mount_root) / ROOT
            if mount_dir.exists():
                router = UploadRouter(self.ctx, account["id"])
                result = router.upload(
                    local, remote, size=len(data), overwrite=True, force_mount=True,
                )
                uploaded_by = str((result or {}).get("backend") or "mount")
                info["upload_backend"] = uploaded_by
            else:
                client = self.ctx.accounts.client(
                    account["id"], max_bytes=account.get("max_bytes") or 0
                )
                limit = int(getattr(client, "max_bytes", 0) or 0)
                if limit and len(data) > limit:
                    raise ValueError(
                        f"手机索引 {len(data) / 1048576:.2f} MB 超过单文件上限 "
                        f"{limit / 1048576:.1f} MB，且 Cloudreve 挂载盘不在：{mount_dir}"
                    )
                client.upload(local, remote, overwrite=True)
                uploaded_by = "webdav"
                info["upload_backend"] = uploaded_by

            info["remote"] = remote
            info["uploaded_by"] = uploaded_by
            info["backup"] = self._push_backup(local, remote)
            return True, (
                f"已生成手机索引：{info['books']} 本，{len(data) / 1048576:.2f} MB；"
                f"已上传到 {remote}（{uploaded_by}）"
            ), info
        except Exception as exc:  # noqa: BLE001
            return False, f"更新手机索引失败：{exc}", info

    def _upload_with_retry(self, client, local_path: Path) -> int:
        """弱网/热点偶发 424、524、断连时重试；返回实际尝试次数。"""
        last: Exception | None = None
        for attempt in range(RETRY_ATTEMPTS):
            try:
                client.upload(local_path, f"{REMOTE_DIR}/{REMOTE_NAME}", overwrite=True)
                return attempt + 1
            except Exception as exc:  # noqa: BLE001
                last = exc
                if attempt + 1 < RETRY_ATTEMPTS and _is_transient_error(exc):
                    time.sleep(RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)])
                    continue
                raise
        raise last if last else RuntimeError("上传失败")

    def export(self, push: bool = True) -> tuple[bool, str, dict]:
        info: dict = {}
        try:
            # 本地始终保留完整版（300 字简介、simple 字典）：留档，备份盘缤纷云传这份。
            html_full, info = self.render()
            self.local_path.parent.mkdir(parents=True, exist_ok=True)
            self.local_path.write_text(html_full, encoding="utf-8")
            info["local_size"] = info["size"]
            info["full_size"] = info["size"]
            info["full_summary_limit"] = SUMMARY_LIMITS[0]

            # 主盘小蓝另出一份轻量版：compact 数组、60 字简介（与手机 gz 口径一致），
            # 只传主盘，不覆盖本地完整版。
            all_rows = self._fetch()
            rows = [r for r in all_rows if r.get("cloud_verified")]
            dav = self._dav_base()
            web = self._web_base()
            html_main, size_main = self._build(
                rows, MOBILE_SUMMARY_LIMIT, dav, web, compact=True
            )
            main_path = self.local_path.with_name("书库索引_主盘版.html")
            main_path.write_text(html_main, encoding="utf-8")
            info["main_size"] = size_main
            info["main_summary_limit"] = MOBILE_SUMMARY_LIMIT
            info["main_local"] = str(main_path)

            attempts = 0
            mount_note = ""
            if push:
                account = self.ctx.accounts.primary()
                if not account:
                    raise ValueError("没有主网盘账户，无法上传书库索引")
                configured = int(
                    float(self.ctx.config.get("webdav_max_mb", 1.9) or 1.9) * 1024 * 1024
                )
                measured = int(account.get("max_bytes") or 0)
                effective = min(configured, measured) if measured > 0 else configured
                # 给网关 30 秒超时留 100 KB 余量；1.7 MB 左右才传得完。
                target = max(300_000, effective - 100_000)

                used_mount = False
                if size_main > target:
                    # 60 字 compact 版仍多在 7 MB 级，WebDAV 网关传不了：先走挂载盘通道。
                    try:
                        router = UploadRouter(self.ctx, account["id"])
                        result = router.upload(
                            main_path, f"{REMOTE_DIR}/{REMOTE_NAME}",
                            size=size_main, batch_count=999,
                        )
                        attempts = 1
                        used_mount = True
                        info.update({"upload_backend": result.get("backend", "mount")})
                    except Exception as mount_exc:  # noqa: BLE001
                        # 挂载盘不可用时不再偷偷换成 0 字精简版覆盖云端。
                        raise ValueError(
                            f"主盘索引（{MOBILE_SUMMARY_LIMIT} 字简介，"
                            f"{size_main / 1048576:.2f} MB）需要走 Cloudreve 客户端通道，"
                            f"但客户端上传没有确认成功：{mount_exc}。"
                            "完整版本地文件仍保留，请确认 Cloudreve 客户端已登录、挂载盘可写后重试。"
                        ) from mount_exc

                if not used_mount:
                    client = self.ctx.accounts.client(account["id"], max_bytes=effective)
                    if size_main > getattr(client, "max_bytes", effective):
                        raise ValueError(
                            f"主盘索引 {size_main / 1048576:.2f} MB 超过当前单文件上限 "
                            f"{effective / 1048576:.1f} MB；请在设置里提高上传上限后重试"
                        )
                    client.mkdirs(REMOTE_DIR)

                    try:
                        attempts = self._upload_with_retry(client, main_path)
                    except Exception as first_exc:  # noqa: BLE001
                        # 弱网下大索引容易在 30 秒内传不完；自动再生成一份更轻的重试。
                        status = getattr(first_exc, "status", None)
                        if status in (401, 403):
                            raise
                        light_budget = min(FALLBACK_BUDGET, target)
                        try:
                            light_html, light_info = self.render(max_html_bytes=light_budget)
                        except ValueError:
                            # 库太大时 1.6 MB 兜底已经放不下，退回网关允许的最大目标。
                            light_html, light_info = self.render(max_html_bytes=target)
                        light_path = self.local_path.with_name("书库索引_弱网版.html")
                        light_path.write_text(light_html, encoding="utf-8")
                        attempts = self._upload_with_retry(client, light_path)
                        info.update({
                            "size": light_info["size"],
                            "summary_limit": light_info["summary_limit"],
                            "fallback": True,
                            "fallback_local": light_path,
                        })
                        mount_note += (
                            f"主盘弱网版简介 {light_info['summary_limit']} 字；"
                            f"完整版本地 {self.local_path.name} 仍保留"
                        )
                    else:
                        info.update({"size": size_main, "summary_limit": MOBILE_SUMMARY_LIMIT})
                else:
                    info.update({"size": size_main, "summary_limit": MOBILE_SUMMARY_LIMIT})
                    mount_note = (
                        f"主盘版简介 {MOBILE_SUMMARY_LIMIT} 字走客户端通道；"
                        f"完整版 {SUMMARY_LIMITS[0]} 字留备份盘"
                    )

            if push:
                # 备份盘只传完整版本地文件（即便主盘这次走了弱网版）。
                info["backup"] = self._push_backup(
                    self.local_path, f"{REMOTE_DIR}/{REMOTE_NAME}")

            size_txt = f"主盘 {size_main / 1048576:.2f} MB"
            if push:
                size_txt += f"（备份完整版 {info['full_size'] / 1048576:.2f} MB）"
            return True, (
                f"已生成书库索引：{info['books']} 本，{size_txt}"
                + (f"（跳过 {info['skipped_no_cloud']} 本未上传/无云端路径的书）"
                   if info.get("skipped_no_cloud") else "") + "；"
                + (f"已上传到 {info['remote']}"
                   + (f"（{mount_note}）" if mount_note else "")
                   if push else f"本地：{self.local_path}")
                + (f"（第 {attempts} 次尝试成功）" if attempts > 1 else "")
            ), info
        except Exception as exc:
            return False, f"更新书库索引失败：{exc}", info

    def export_async(self, callback=None, push: bool = True) -> threading.Thread:
        def run():
            ok, msg, info = self.export(push=push)
            if callback:
                callback(ok, msg, info)
        thread = threading.Thread(target=run, name="library-index-export", daemon=True)
        thread.start()
        return thread
