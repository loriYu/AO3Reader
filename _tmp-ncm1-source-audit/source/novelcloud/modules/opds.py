# -*- coding: utf-8 -*-
"""静态 OPDS 目录生成：给 iPhone 閱讀 / Yuedu-reader 一个可浏览、可翻页的树。

层级同时保留两条路径：

* ``root → 状态 → 字母 → 书目``
* ``root → 字母 → 书目``

全部 feed 放在 Cloudreve 的 ``/dav/opds/``。生成时只取「云端已校验」的书，
所以目录里的下载链接都是真实存在的；未上传的书不会出现在 OPDS 里。
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Callable
from urllib.parse import quote
from xml.etree import ElementTree as ET

from .upload import cloud_letter

ATOM = "http://www.w3.org/2005/Atom"
OPDS_TYPE = "application/atom+xml;profile=opds-catalog"
ROOT_NAME = "root.txt"
MANIFEST_NAME = "manifest.json"
MANIFEST_TMP = "manifest.staging.json"  # 别用 .tmp 结尾：网关对 *.tmp 的 PUT 直接回 nginx 404
LEGACY_TMP = "manifest.json.tmp"
DIR_NAME = "opds"
PAGE_SIZE = 800

STATE_ORDER = ("完结", "未完结", "未知")
STATE_TITLES = {"完结": "已完结", "未完结": "未完结", "未知": "完结未知"}
STATE_KEYS = {"已完结": "完结", "未完结": "未完结", "未知": "未知", "完结未知": "未知"}
LETTERS = [chr(code) for code in range(ord("A"), ord("Z") + 1)] + ["other"]
LETTER_TITLES = {letter: letter for letter in LETTERS[:26]}
LETTER_TITLES["other"] = "其他"

CONTROL_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")


class OPDSCancelled(Exception):
    """用户在生成/上传过程中取消。"""


def _clean(value) -> str:
    return CONTROL_RE.sub("", str(value or "")).strip()


def _atom_time(value, fallback: str) -> str:
    """把数据库里的 ``2026-11-27 10:00:00`` 转成 Atom 要的 RFC3339。"""
    text = _clean(value)
    if not text:
        return fallback
    if text.endswith("Z") or re.search(r"[+-]\d{2}:\d{2}$", text):
        return text
    try:
        dt = datetime.fromisoformat(text.replace(" ", "T"))
        if dt.tzinfo is None:
            dt = dt.astimezone()
        return dt.isoformat(timespec="seconds")
    except Exception:  # noqa: BLE001
        return fallback


def _join_url(base: str, path: str) -> str:
    """按路径段 percent-encode；保留 / 分隔符，不整段编掉。"""
    base = (base or "").rstrip("/")
    parts = [p for p in str(path).replace("\\", "/").strip("/").split("/") if p]
    return base + "/" + "/".join(quote(p, safe="") for p in parts) if parts else base


def _mime_for(path: str) -> str:
    suffix = PurePosixPath(path).suffix.lower()
    return {
        ".epub": "application/epub+zip",
        ".pdf": "application/pdf",
        ".mobi": "application/x-mobipocket-ebook",
        ".azw": "application/vnd.amazon.ebook",
        ".azw3": "application/vnd.amazon.ebook",
    }.get(suffix, "text/plain")


class OPDSService:
    """生成并上传整套静态 OPDS。"""

    def __init__(self, ctx):
        self.ctx = ctx

    # ---------- 数据 ----------
    @property
    def local_dir(self) -> Path:
        return Path(self.ctx.config.dir("opds"))

    def _fetch_rows(self) -> list[dict]:
        index = getattr(self.ctx, "library_index", None)
        if index is None:
            raise ValueError("书库索引服务未初始化")
        if hasattr(index, "fetch_rows"):
            try:
                return index.fetch_rows(include_unconfirmed=True)
            except TypeError:  # 旧版没有这个参数
                return index.fetch_rows()
        return index._fetch()  # 兼容旧版本

    def _load_rows(self) -> tuple[list[dict], int]:
        all_rows = self._fetch_rows()
        # 只要「云端已验证、能下」的；本地没上传的不进目录
        rows = [row for row in all_rows if row.get("cloud_verified") and row.get("p")]
        return rows, len(all_rows) - len(rows)

    @property
    def page_size(self) -> int:
        try:
            return max(50, min(8000, int(self.ctx.config.get("opds_page_size", PAGE_SIZE) or PAGE_SIZE)))
        except Exception:  # noqa: BLE001
            return PAGE_SIZE

    @property
    def group_mode(self) -> str:
        """目录结构：letter=只按字母（一个字母一页，root+27 共 28 个文件）；
        state=状态 × 字母（老的 130 文件版）。"""
        mode = str(self.ctx.config.get("opds_group_mode", "letter") or "letter").strip()
        return mode if mode in ("letter", "state") else "letter"

    # ---------- 基址 ----------
    def _account_bases(self) -> tuple[str, str]:
        """返回 (书库根 URL, OPDS feed 基础 URL)。"""
        account = self.ctx.accounts.primary()
        if not account:
            raise ValueError("没有主网盘账户，无法生成 OPDS 目录")
        base = (account.get("base_url") or "").rstrip("/")
        root = (account.get("root_path") or "").strip("/")
        if root:
            base = _join_url(base, root)
        if not base.startswith(("http://", "https://")):
            raise ValueError(f"主网盘 WebDAV 地址无效：{base or '空'}")
        feed_base = _join_url(base, DIR_NAME)
        override = str(self.ctx.config.get("opds_base_url", "") or "").strip()
        if override:
            feed_base = override.rstrip("/")
        return base, feed_base

    # ---------- XML ----------
    def _feed(
        self,
        *,
        feed_id: str,
        title: str,
        updated: str,
        self_url: str,
        start_url: str,
        entries: list[dict],
        next_url: str | None = None,
    ) -> bytes:
        ET.register_namespace("", ATOM)
        feed = ET.Element(f"{{{ATOM}}}feed")
        ET.SubElement(feed, f"{{{ATOM}}}id").text = _clean(feed_id)
        ET.SubElement(feed, f"{{{ATOM}}}title").text = _clean(title)
        ET.SubElement(feed, f"{{{ATOM}}}updated").text = updated
        author = ET.SubElement(feed, f"{{{ATOM}}}author")
        ET.SubElement(author, f"{{{ATOM}}}name").text = "云库"
        ET.SubElement(feed, f"{{{ATOM}}}link", {
            "rel": "self", "href": self_url, "type": OPDS_TYPE,
        })
        ET.SubElement(feed, f"{{{ATOM}}}link", {
            "rel": "start", "href": start_url, "type": OPDS_TYPE,
        })
        if next_url:
            ET.SubElement(feed, f"{{{ATOM}}}link", {
                "rel": "next", "href": next_url, "type": OPDS_TYPE,
            })
        for entry in entries:
            item = ET.SubElement(feed, f"{{{ATOM}}}entry")
            ET.SubElement(item, f"{{{ATOM}}}id").text = _clean(entry["id"])
            ET.SubElement(item, f"{{{ATOM}}}title").text = _clean(entry["title"])
            ET.SubElement(item, f"{{{ATOM}}}updated").text = entry["updated"]
            if entry.get("author"):
                author = ET.SubElement(item, f"{{{ATOM}}}author")
                ET.SubElement(author, f"{{{ATOM}}}name").text = _clean(entry["author"])
            if entry.get("summary"):
                ET.SubElement(item, f"{{{ATOM}}}summary").text = _clean(entry["summary"])
            ET.SubElement(item, f"{{{ATOM}}}link", {
                "rel": entry.get("rel") or "subsection",
                "href": entry["href"],
                "type": entry.get("type") or OPDS_TYPE,
            })
        data = ET.tostring(feed, encoding="utf-8", xml_declaration=True)
        # 生成后立刻自检，别让一份坏 feed 传上去把整棵树弄崩。
        root = ET.fromstring(data)
        if root.tag != f"{{{ATOM}}}feed":
            raise ValueError(f"生成的 feed 根节点异常：{feed_id}")
        return data

    # ---------- 分组 ----------
    @staticmethod
    def _state(row: dict) -> str:
        return STATE_KEYS.get(str(row.get("c") or "").strip(), "未知")

    @staticmethod
    def _letter(row: dict) -> str:
        """优先用云端实际目录里的字母；旧扁平路径再按书名拼音兜底。"""
        path = PurePosixPath(str(row.get("p") or ""))
        parts = list(path.parts)
        for index, part in enumerate(parts[:-2]):
            if part == "小说书库" and parts[index + 1] in ("已完结", "未完结", "完结未知", "未知"):
                candidate = parts[index + 2].strip().upper()
                if candidate in LETTERS[:26]:
                    return candidate
                if candidate in ("#", "OTHER", "其他"):
                    return "other"
        letter = cloud_letter(str(row.get("t") or ""))
        return letter if letter in LETTERS[:26] else "other"

    @staticmethod
    def _sort_key(row: dict) -> tuple[str, str]:
        return (str(row.get("t") or ""), str(row.get("id") or ""))

    @staticmethod
    def _book_id(row: dict) -> str:
        return str(row.get("id") or f"{row.get('t') or ''}|{row.get('p') or ''}")

    # ---------- 生成 ----------
    def build(self, rows: list[dict] | None = None) -> tuple[dict[str, bytes], dict]:
        skipped_no_cloud = 0
        if rows is None:
            rows, skipped_no_cloud = self._load_rows()
        rows = [row for row in rows if row.get("p")]
        book_base, feed_base = self._account_bases()
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        # feed 里的 <updated> 只跟随书库数据、不跟随生成时刻。
        # 而且必须按页各算各的：用全库最新时间会让任何一本书变动就把 200 多个
        # 文件的 sha256 全刷掉，增量判断等于白做。只有 root 用全库时间。
        def _stamp(items: list[dict]) -> str:
            got = [s for s in (_atom_time(r.get("u"), "") for r in items) if s]
            return max(got) if got else "2000-01-01T00:00:00+08:00"

        feed_stamp = _stamp(rows)
        size = self.page_size
        root_url = _join_url(feed_base, ROOT_NAME)

        groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for row in rows:
            groups[(self._state(row), self._letter(row))].append(row)

        files: dict[str, bytes] = {}
        entries_total = 0

        def feed_url(name: str) -> str:
            return _join_url(feed_base, name)

        def book_url(path: str) -> str:
            return _join_url(book_base, path)

        def add_book_entries(items: list[dict], fallback: str = feed_stamp) -> list[dict]:
            nonlocal entries_total
            out = []
            for row in items:
                path = str(row.get("p") or "")
                title = str(row.get("t") or PurePosixPath(path).name)
                out.append({
                    "id": f"urn:cloudlib:book:{self._book_id(row)}",
                    "title": title or "未命名",
                    "author": str(row.get("a") or "未知"),
                    "updated": _atom_time(row.get("u"), fallback),
                    "href": book_url(path),
                    "rel": "http://opds-spec.org/acquisition",
                    "type": _mime_for(path),
                    "summary": (str(row.get("sm") or ""))[:40],
                })
                entries_total += 1
            return out

        # 1) 短路径：字母 → 书目，第一页不带页码，后续 l-X-002.txt
        for letter in LETTERS:
            items = []
            for state in STATE_ORDER:
                items.extend(groups.get((state, letter), []))
            if not items:
                continue
            items = sorted(items, key=self._sort_key)
            pages = [items[i:i + size] for i in range(0, len(items), size)]
            for page_index, page_items in enumerate(pages, 1):
                name = f"l-{letter}.txt" if page_index == 1 else f"l-{letter}-{page_index:03d}.txt"
                next_name = (f"l-{letter}-{page_index + 1:03d}.txt"
                             if page_index < len(pages) else None)
                title = f"{LETTER_TITLES[letter]} · {len(items)} 本"
                if len(pages) > 1:
                    title += f"（{page_index}/{len(pages)}）"
                page_stamp = _stamp(page_items)
                files[name] = self._feed(
                    feed_id=f"urn:cloudlib:l:{letter}:{page_index}",
                    title=title,
                    updated=page_stamp,
                    self_url=feed_url(name),
                    start_url=root_url,
                    entries=add_book_entries(page_items, page_stamp),
                    next_url=feed_url(next_name) if next_name else None,
                )

        # 2) 状态 → 字母 → 书目（仅在 state 模式下生成；letter 模式不产生这些文件）
        by_state: dict[str, list[tuple[str, list[dict]]]] = defaultdict(list)
        for (state, letter), items in groups.items():
            if items:
                by_state[state].append((letter, items))

        for state in (STATE_ORDER if self.group_mode == "state" else []):
            state_items = by_state.get(state) or []
            if not state_items:
                continue
            state_total = sum(len(items) for _, items in state_items)
            state_name = f"s-{state}.txt"
            entries = []
            state_stamp = max(_stamp(items) for _, items in state_items)
            for letter, items in sorted(state_items, key=lambda item: LETTERS.index(item[0])):
                # 直接指向书目第一页，不再经过「开始浏览」那一层空壳页，
                # 少一次点击，也少 76 个只有一条链接的文件。
                entries.append({
                    "id": f"urn:cloudlib:sl:{state}:{letter}",
                    "title": f"{LETTER_TITLES[letter]} · {len(items)} 本",
                    "href": feed_url(f"b-{state}-{letter}-001.txt"),
                    "updated": _stamp(items),
                })
            files[state_name] = self._feed(
                feed_id=f"urn:cloudlib:s:{state}",
                title=f"{STATE_TITLES[state]} · {state_total} 本",
                updated=state_stamp,
                self_url=feed_url(state_name),
                start_url=root_url,
                entries=entries,
            )

            for letter, items in state_items:
                items = sorted(items, key=self._sort_key)
                pages = [items[i:i + size] for i in range(0, len(items), size)]
                for page_index, page_items in enumerate(pages, 1):
                    name = f"b-{state}-{letter}-{page_index:03d}.txt"
                    next_name = (f"b-{state}-{letter}-{page_index + 1:03d}.txt"
                                 if page_index < len(pages) else None)
                    title = f"{STATE_TITLES[state]} · {LETTER_TITLES[letter]} · {len(items)} 本"
                    if len(pages) > 1:
                        title += f"（{page_index}/{len(pages)}）"
                    page_stamp = _stamp(page_items)
                    files[name] = self._feed(
                        feed_id=f"urn:cloudlib:b:{state}:{letter}:{page_index}",
                        title=title,
                        updated=page_stamp,
                        self_url=feed_url(name),
                        start_url=root_url,
                        entries=add_book_entries(page_items, page_stamp),
                        next_url=feed_url(next_name) if next_name else None,
                    )

        # 3) root：state 模式先给「按状态」，letter 模式只有字母
        root_entries = []
        for state in (STATE_ORDER if self.group_mode == "state" else []):
            count = sum(len(items) for _, items in (by_state.get(state) or []))
            if not count:
                continue
            root_entries.append({
                "id": f"urn:cloudlib:s:{state}",
                "title": f"【按状态】{STATE_TITLES[state]} · {count} 本",
                "href": feed_url(f"s-{state}.txt"),
                "updated": max((_stamp(items) for _, items in (by_state.get(state) or [])),
                               default=feed_stamp),
            })
        for letter in LETTERS:
            count = sum(len(groups.get((state, letter), [])) for state in STATE_ORDER)
            if not count:
                continue
            root_entries.append({
                "id": f"urn:cloudlib:l:{letter}",
                "title": f"{LETTER_TITLES[letter]} · {count} 本",
                "href": feed_url(f"l-{letter}.txt"),
                "updated": _stamp([r for state in STATE_ORDER for r in groups.get((state, letter), [])]),
            })
        files[ROOT_NAME] = self._feed(
            feed_id="urn:cloudlib:root",
            title=f"云库 · {len(rows)} 本",
            updated=feed_stamp,
            self_url=root_url,
            start_url=root_url,
            entries=root_entries,
        )

        # 4) manifest：文件清单 + 计数，供下次清理孤儿文件
        file_meta = []
        for name, data in sorted(files.items()):
            file_meta.append({
                "name": name,
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            })
        counts = {
            "total": len(rows),
            "skipped_no_cloud": skipped_no_cloud,
            "by_state": {STATE_TITLES[state]: sum(len(items) for _, items in (by_state.get(state) or []))
                         for state in STATE_ORDER},
            "by_letter": {letter: sum(len(groups.get((state, letter), [])) for state in STATE_ORDER)
                          for letter in LETTERS},
        }
        manifest = {
            "v": 1,
            "generated_at": now,
            "base": feed_base,
            "book_base": book_base,
            "counts": counts,
            "files": file_meta,
        }
        files[MANIFEST_NAME] = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")

        info = {
            "books": len(rows),
            "skipped_no_cloud": skipped_no_cloud,
            "files": len(file_meta) + 1,
            "entries": entries_total,
            "bytes": sum(len(data) for data in files.values()),
            "local_dir": self.local_dir,
            "feed_base": feed_base,
            "book_base": book_base,
            "generated_at": now,
            "page_size": size,
            "counts": counts,
            "manifest": manifest,
        }
        return files, info

    # ---------- 本地 ----------
    _LOCAL_KEEP = {MANIFEST_NAME, ROOT_NAME}
    _LOCAL_PRUNE_PREFIX = ("l-", "b-", "s-", "sl-", "root")  # 历代方案生成的分页/索引文件

    def _prune_local(self, local_dir: Path, files: dict[str, bytes]) -> int:
        """删掉上次方案留下的本地分页文件（比如从状态分页换成字母分页后的 b-/s-/sl-）。

        只动我们自己生成过的名字，不碰目录里其它东西。
        """
        removed = 0
        for path in local_dir.iterdir():
            if not path.is_file():
                continue
            name = path.name
            if name in files:
                continue
            if name.startswith(self._LOCAL_PRUNE_PREFIX) or name in (
                LEGACY_TMP, MANIFEST_TMP, "manifest.old.json", "root.check.txt", "_chain.bin",
            ):
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    pass
        return removed

    def _write_local(self, files: dict[str, bytes], info: dict) -> None:
        local_dir = Path(info["local_dir"])
        local_dir.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (local_dir / name).write_bytes(data)
        info["local_pruned"] = self._prune_local(local_dir, files)

    # ---------- 上传 ----------
    @staticmethod
    def _check_cancel(cancel: Callable[[], bool] | None) -> None:
        if cancel and cancel():
            raise OPDSCancelled()

    @staticmethod
    def _ensure_remote_dir(client) -> None:
        """确保 /dav/opds 真的存在。

        Cloudreve 对不存在的目录做 PROPFIND 偶尔回 207（而不是 404），
        client.mkdirs() 里的 exists() 于是误判成"已存在"、跳过 MKCOL，
        紧接着的 PUT 就全部 404 —— 这就是 0.4.120 那次 0/207 的死因。
        这里不信任 exists()，直接 MKCOL 一次（405 表示已存在，视为成功）。
        """
        try:
            client.mkdir(DIR_NAME)
        except Exception:  # noqa: BLE001
            pass
        if not client.exists(DIR_NAME):
            raise RuntimeError(f"云端目录 {DIR_NAME} 不存在且创建失败，OPDS 无法上传")

    # 网关对单个 PUT 有约 30 秒硬超时，实测上行只有几十 KB/s——
    # 超过这个体积的页（C 这类大字母页能到 1.6 MB）走 WebDAV 必 524，
    # 所以大页直接用 Cloudreve 挂载盘（和 HTML 索引同一条通道）。
    MOUNT_THRESHOLD = 512 * 1024

    def _upload_one(
        self,
        client,
        local_dir: Path,
        name: str,
        *,
        overwrite: bool = True,
        router=None,
    ) -> int:
        """单文件上传，失败重试 3 次（2/6/15 秒），返回实际尝试次数。

        router 存在时：大页优先走挂载盘；WebDAV 全部重试仍失败也退回挂载盘。
        """
        local_path = local_dir / name
        remote = f"{DIR_NAME}/{name}"
        try:
            size = local_path.stat().st_size
        except OSError:
            size = 0
        if router is not None and size >= self.MOUNT_THRESHOLD:
            self._upload_by_mount(router, local_path, remote, size, overwrite=overwrite)
            return 1

        last: Exception | None = None
        for attempt, delay in enumerate((0, 2, 6, 15)):
            if attempt:
                time.sleep(delay)
                try:  # 目录可能在上一轮被网关/会话吃掉，重试前补一次
                    client.mkdir(DIR_NAME)
                except Exception:  # noqa: BLE001
                    pass
            try:
                client.upload(
                    local_path,
                    remote,
                    overwrite=overwrite,
                    check_exists=False,
                    check_size=False,
                )
                return attempt + 1
            except Exception as exc:  # noqa: BLE001
                last = exc
        if router is not None:
            # 小文件也可能因为网络抖动卡过 30 秒；挂载盘能传大文件，也能兜住这种
            self._upload_by_mount(router, local_path, remote, size, overwrite=overwrite)
            return 5
        raise last if last else RuntimeError(f"上传失败：{name}")

    @staticmethod
    def _upload_by_mount(router, local_path: Path, remote: str, size: int, *, overwrite: bool) -> None:
        """走 Cloudreve 挂载盘上传并等云端确认；失败抛原始异常。"""
        result = router.upload(
            local_path, remote, size=size, overwrite=overwrite, force_mount=True,
        )
        got = int((result or {}).get("size") or 0)
        if got and got != size:
            raise RuntimeError(
                f"挂载盘上传后云端大小不符：{remote} 应为 {size}B，实际 {got}B"
            )

    def _read_old_manifest(self, client) -> dict | None:
        try:
            if not client.exists(f"{DIR_NAME}/{MANIFEST_NAME}"):
                return None
            path = self.local_dir / "manifest.old.json"
            self.local_dir.mkdir(parents=True, exist_ok=True)
            client.download(f"{DIR_NAME}/{MANIFEST_NAME}", path)
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None

    def export(
        self,
        *,
        push: bool = True,
        progress: Callable[[int, int, str], None] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> tuple[bool, str, dict]:
        info: dict = {}
        try:
            self._check_cancel(cancel)
            if progress:
                progress(0, 1, "读取书库索引…")
            rows, skipped = self._load_rows()
            if not rows:
                return False, "书库里没有「云端已校验」的书，先生成/上传书库再试。", {
                    "books": 0, "skipped_no_cloud": skipped,
                }
            files, info = self.build(rows)
            info["skipped_no_cloud"] = skipped
            self._write_local(files, info)
            info["local_size"] = sum(len(data) for data in files.values())

            if not push:
                return True, (
                    f"已生成 OPDS：{info['books']} 本 / {info['files']} 个文件，"
                    f"{info['bytes'] / 1048576:.2f} MB；本地：{info['local_dir']}"
                ), info

            account = self.ctx.accounts.primary()
            if not account:
                raise ValueError("没有主网盘账户，无法上传 OPDS")
            max_bytes = max(3_000_000, int(float(self.ctx.config.get("webdav_max_mb", 1.9) or 1.9) * 1024 * 1024))
            client = self.ctx.accounts.client(account["id"], max_bytes=max_bytes)
            router = None
            try:  # 大页走挂载盘；挂载不在就只用 WebDAV（小页够用）
                from .upload import UploadRouter

                router = UploadRouter(self.ctx, account["id"])
                if not router.mount.mount_exists():
                    router = None
            except Exception:  # noqa: BLE001
                router = None
            self._ensure_remote_dir(client)
            try:  # 清掉 0.4.120 留下的旧占位名（那边 PUT 必 404，可能压根没建成）
                client.delete(f"{DIR_NAME}/{LEGACY_TMP}")
            except Exception:  # noqa: BLE001
                pass

            old_manifest = self._read_old_manifest(client)
            old_names = set()
            old_sha: dict[str, str] = {}
            if old_manifest:
                for item in old_manifest.get("files") or []:
                    item = item or {}
                    name = str(item.get("name") or "")
                    if not name:
                        continue
                    if name not in (ROOT_NAME, MANIFEST_NAME):
                        old_names.add(name)
                    sha = str(item.get("sha256") or "")
                    if sha:
                        old_sha[name] = sha

            # 上传顺序：manifest.staging → 书目页 → 索引 → 正式 manifest → root
            content_order = (
                [name for name in files if name.startswith("b-")]
                + [name for name in files if name.startswith("l-")]
                + [name for name in files if name.startswith("s-") or name.startswith("sl-")]
            )
            ordered = [MANIFEST_TMP] + content_order + [MANIFEST_NAME, ROOT_NAME]
            # staging 只是占位，真正内容在正式 manifest 里；上传时写同一份清单即可。
            (self.local_dir / MANIFEST_TMP).write_bytes(files[MANIFEST_NAME])
            files[MANIFEST_TMP] = files[MANIFEST_NAME]

            # 内容没变的页不重传：云端每写一个文件要 3–5 秒，省下来的是真时间
            new_sha = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
            unchanged = {
                name for name in ordered
                if name not in (MANIFEST_NAME, ROOT_NAME, MANIFEST_TMP)
                and old_sha.get(name) == new_sha.get(name)
            }

            total = len(ordered)
            failures: list[dict] = []
            done = 0
            for name in ordered:
                self._check_cancel(cancel)
                if name in unchanged:
                    done += 1
                    if progress:
                        progress(done, total, f"未变，跳过 {name}")
                    continue
                if progress:
                    progress(done, total, f"上传 {name}")
                try:
                    self._upload_one(client, self.local_dir, name, overwrite=True, router=router)
                except Exception as exc:  # noqa: BLE001
                    failures.append({"name": name, "error": str(exc)[:240]})
                    info["failures"] = failures
                    return False, (
                        f"OPDS 上传中断：{name} 失败，已停止。\n"
                        f"已成功 {done}/{total} 个文件；旧 root 未覆盖，目录仍保持上一版。\n"
                        f"原因：{exc}"
                    ), info
                done += 1
                if progress:
                    progress(done, total, f"已完成 {name}")

            # 批量上传没有再逐个回读。这里只抽查关键文件核对大小——
            # 整个目录做 Depth:1 PROPFIND 会被网关的 gzip 截断（ContentDecodingError），
            # 所以只能单文件 stat：root / manifest / 各类首尾页，坏了就补传。
            verify_errors = []
            if progress:
                progress(done, total, "核对云端文件…")
            sample = [ROOT_NAME, MANIFEST_NAME]
            for prefix in ("b-", "l-", "s-", "sl-"):
                group = [n for n in content_order if n.startswith(prefix)]
                if group:
                    sample.extend(group[:1] + group[-1:])
            for name in dict.fromkeys(sample):
                self._check_cancel(cancel)
                try:
                    item = client.stat(f"{DIR_NAME}/{name}")
                    if item is None or item.size != len(files.get(name, b"")):
                        self._upload_one(client, self.local_dir, name, overwrite=True, router=router)
                except Exception as exc:  # noqa: BLE001
                    verify_errors.append({"name": name, "error": str(exc)[:180]})
            if verify_errors:
                info["verify_errors"] = verify_errors
            info["uploaded"] = total - len(unchanged)
            info["skipped_unchanged"] = len(unchanged)

            # 新 manifest 已经就位，root 也已覆盖；再清旧版遗留的孤儿文件。
            orphan_errors = []
            if old_names:
                for name in sorted(old_names):
                    if name in files or name in (MANIFEST_NAME, ROOT_NAME, MANIFEST_TMP):
                        continue
                    self._check_cancel(cancel)
                    try:
                        client.delete(f"{DIR_NAME}/{name}")
                    except Exception as exc:  # noqa: BLE001
                        orphan_errors.append({"name": name, "error": str(exc)[:180]})
            if orphan_errors:
                info["orphan_errors"] = orphan_errors
            try:
                client.delete(f"{DIR_NAME}/{MANIFEST_TMP}")
            except Exception:  # noqa: BLE001
                pass

            msg = (
                f"已生成 OPDS：{info['books']} 本 / {info['files']} 个文件，"
                f"{info['bytes'] / 1048576:.2f} MB；已上传到 {info['feed_base']}"
            )
            if info.get("skipped_unchanged"):
                msg += f"（内容未变跳过 {info['skipped_unchanged']} 个）"
            if verify_errors:
                msg += f"；核对后仍有 {len(verify_errors)} 个没传好"
            if skipped:
                msg += f"（跳过 {skipped} 本未上传/无云端路径的书）"
            if orphan_errors:
                msg += f"；清理旧文件失败 {len(orphan_errors)} 个"
            return True, msg, info
        except OPDSCancelled:
            return False, "已取消生成 OPDS 目录（已上传的部分文件保留，root 未覆盖）。", info
        except Exception as exc:  # noqa: BLE001
            return False, f"生成 OPDS 失败：{exc}", info

    def export_async(
        self,
        callback=None,
        *,
        push: bool = True,
        progress=None,
        cancel=None,
    ) -> threading.Thread:
        def run():
            ok, msg, info = self.export(push=push, progress=progress, cancel=cancel)
            if callback:
                callback(ok, msg, info)

        thread = threading.Thread(target=run, name="opds-export", daemon=True)
        thread.start()
        return thread
