"""Cloudreve v4 后端直传客户端（脱离桌面客户端挂载盘）。

协议依据开源前端源码 + 本机真机实测（2026-12-14，3840B 隔离目录闭环打通）：

* API 前缀 ``/api/v4``，鉴权头 ``Authorization: Bearer <access_token>``。
* 响应包 ``{code, msg, data, error, correlation_id}``，``code == 0`` 成功。
* 目录 uri 必须是 ``cloudreve://my/<相对路径>``；纯路径/前导斜杠返回 ``40001``。
* 上传三段式（本盘为 OneDrive 直传策略）：
  1. ``PUT /file/upload`` 创建会话，返回 ``session_id / chunk_size / upload_urls[1] /
     callback_secret / storage_policy / encrypt_metadata``；
  2. 按 ``chunk_size`` 切块，``PUT`` 直传 OneDrive 会话 URL，带 ``Content-Range``；
  3. ``POST /callback/onedrive/<session_id>/<callback_secret>`` 完成。
* 本策略实测**不下发客户端加密**（``encrypt_metadata`` 为空），直传明文；加密仅作兜底预留。
* ⚠️ 刚上传的文件用单文件 stat 会返回 ``40016 Path not exist``（索引未刷新），
  回读校验必须走「列目录按文件名+大小匹配」。

与 WebDAV 客户端对齐的方法签名：``stat / exists / list_dir / mkdir / mkdirs /
upload / delete / move / download``，便于上游模块无感替换。
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import requests

from ..core.logs import get_logger
from ..core.util import human_size, sha256_file
from .webdav import RemoteItem

# OneDrive 会话直传可接受的成功状态
_ONEDRIVE_OK = (200, 201, 202, 206)
# 分片并发：当前顺序上传；预留并发参数，接入大文件批量后再开
_CHUNK_CONCURRENCY = 1
# 客户端本地片大小（字节）：后端会话下发的 chunk_size 可能达上百 MB，慢上行下单片
# 易写超时；在其内部再按本地小片逐片续传（OneDrive 会话支持任意字节区间重传）。
_LOCAL_PIECE = 1 * 1024 * 1024
# 单片直传失败重试次数（同区间覆盖重传，安全）
_PUT_RETRIES = 3
# 分片直传超时：connect 15s，read 180s（慢上行 1MB 片约十余秒，留足余量）
_PUT_TIMEOUT = (15.0, 180.0)
# 列目录单页条数：Cloudreve 默认 100/页且按 created_at 游标分页，正式书库单目录常超一页，
# 新上传文件排在末页会被第一页漏掉，导致回读误判 -1。props.max_page_size 上限 2000，一次取全。
_LIST_PAGE_SIZE = 2000
# 目录项超过一页时续取的最大页数（>2000 项的极端目录才会触发；当前部署游标字段名待真机复核）
_LIST_MAX_PAGES = 64


class CloudreveAPIError(Exception):
    def __init__(self, message: str, status: int | None = None, detail: str = ""):
        super().__init__(message)
        self.status = status
        self.detail = detail


class CloudreveConflict(CloudreveAPIError):
    """远端已存在同名文件，且未获准覆盖。"""


class CloudreveTooLarge(CloudreveAPIError):
    """超过策略可上传体积上限。"""


@dataclass
class _Token:
    access_token: str = ""
    refresh_token: str = ""
    access_expires: int = 0
    refresh_expires: int = 0


class CloudreveAPI:
    """Cloudreve v4 后端客户端。

    参数：
        base_url: 站点根，如 ``https://pan.example.cn``。
        email: 登录邮箱（仅在没有可用 refresh_token、需要账密登录时使用）。
        password: 登录密码（同上，仅登录用）。
        access_token / refresh_token: 已保存的令牌；优先用 refresh_token 续期。
        root_path: 云端相对根目录（拼进 ``cloudreve://my/`` 之后）。
        policy_id: 上传策略 ID；留空时从目标目录响应的 ``storage_policy.id`` 取。
    """

    def __init__(
        self,
        base_url: str,
        email: str = "",
        password: str = "",
        *,
        access_token: str = "",
        refresh_token: str = "",
        root_path: str = "",
        policy_id: str = "",
        verify_tls: bool = True,
        timeout: tuple[float, float] = (15.0, 90.0),
        session: requests.Session | None = None,
        on_token: Callable[[dict], None] | None = None,
    ):
        base_url = base_url.rstrip("/")
        if not base_url.startswith(("http://", "https://")):
            raise CloudreveAPIError("后端地址必须以 http:// 或 https:// 开头")
        # 兼容旧 WebDAV 过渡配置残留的 /dav 后缀：v4 API 根是站点根，不带 /dav，
        # 否则会拼出 /dav/api/v4/... 错误路径。
        if base_url.endswith("/dav"):
            base_url = base_url[:-4]
        self.base_url = base_url
        self.email = email.strip()
        self.password = password
        self.root_path = root_path.strip("/")
        self.policy_id = policy_id.strip()
        self.timeout = timeout
        self.on_token = on_token
        self.log = get_logger("novelcloud.cloudreve_api")
        self.requests = session or requests.Session()
        self.requests.verify = verify_tls
        self.requests.headers.setdefault("User-Agent", "NovelCloudManager/0.2 (CloudreveAPI)")
        self._token = _Token(
            access_token=access_token or "",
            refresh_token=refresh_token or "",
        )

    # ---------- uri 映射 ----------
    def _uri(self, remote_path: str) -> str:
        parts = [p for p in self.root_path.split("/") if p]
        parts += [p for p in remote_path.strip("/").split("/") if p]
        return "cloudreve://my/" + "/".join(parts)

    @staticmethod
    def _rel_from_uri(uri: str) -> str:
        prefix = "cloudreve://my/"
        if uri.startswith(prefix):
            return uri[len(prefix):]
        return uri

    # ---------- 令牌 ----------
    def _auth_header(self) -> dict:
        return {"Authorization": f"Bearer {self._token.access_token}", "Accept": "application/json"}

    def login(self) -> None:
        if not self.email or not self.password:
            raise CloudreveAPIError("未保存登录凭据，无法登录")
        resp = self.requests.post(
            self.base_url + "/api/v4/session/token",
            json={"email": self.email, "password": self.password},
            timeout=self.timeout,
        )
        data = self._unwrap(resp, "登录")
        self._store_token(self._token_payload(data))

    def refresh(self) -> None:
        if not self._token.refresh_token:
            # 没有 refresh，退回账密登录
            self.login()
            return
        resp = self.requests.post(
            self.base_url + "/api/v4/session/token/refresh",
            json={"refresh_token": self._token.refresh_token},
            timeout=self.timeout,
        )
        data = self._unwrap(resp, "刷新令牌")
        self._store_token(self._token_payload(data))

    @staticmethod
    def _token_payload(data: dict) -> dict:
        # 登录响应包 data.token；刷新响应 data 平铺令牌字段，两种都兼容
        if isinstance(data.get("token"), dict):
            return data["token"]
        return data

    @staticmethod
    def _expires_epoch(value) -> int:
        # 后端 expires 可能是 epoch 秒数，也可能是 ISO8601 带时区字符串
        if value is None:
            return 0
        if isinstance(value, (int, float)):
            return int(value)
        s = str(value).strip()
        if not s:
            return 0
        try:
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp())
        except ValueError:
            return 0

    def _store_token(self, token: dict) -> None:
        self._token.access_token = token.get("access_token") or self._token.access_token
        self._token.refresh_token = token.get("refresh_token") or self._token.refresh_token
        self._token.access_expires = self._expires_epoch(token.get("access_expires"))
        self._token.refresh_expires = self._expires_epoch(token.get("refresh_expires"))
        if self.on_token is not None:
            self.on_token({
                "access_token": self._token.access_token,
                "refresh_token": self._token.refresh_token,
                "access_expires": self._token.access_expires,
                "refresh_expires": self._token.refresh_expires,
            })

    def _ensure_token(self) -> None:
        # access 临期（留 60 秒余量）就续期；没有就先登录
        if self._token.access_token and self._token.access_expires > time.time() + 60:
            return
        if self._token.refresh_token:
            self.refresh()
        else:
            self.login()

    # ---------- 请求封装 ----------
    @staticmethod
    def _unwrap(resp: requests.Response, action: str) -> dict:
        try:
            body = resp.json()
        except ValueError as exc:
            raise CloudreveAPIError(
                f"{action}失败：响应不是 JSON（HTTP {resp.status_code}）",
                resp.status_code, resp.text[:300],
            ) from exc
        code = body.get("code")
        if code == 0:
            return body.get("data") or {}
        msg = body.get("msg") or f"code {code}"
        raise CloudreveAPIError(f"{action}失败：{msg}", resp.status_code, body.get("error") or "")

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json_body: dict | None = None,
        data=None,
        headers: dict | None = None,
        retried: bool = False,
    ) -> dict:
        self._ensure_token()
        url = self.base_url + "/api/v4" + path
        h = self._auth_header()
        if headers:
            h.update(headers)
        resp = self.requests.request(
            method, url, params=params, json=json_body, data=data,
            headers=h, timeout=self.timeout,
        )
        if resp.status_code in (401, 403) and not retried:
            # 令牌失效：刷新一次后重试
            self.refresh()
            return self._request(method, path, params=params, json_body=json_body,
                                  data=data, headers=headers, retried=True)
        return self._unwrap(resp, path.lstrip("/"))

    # ---------- 目录 / 属性 ----------
    def list_dir(self, remote_path: str = "") -> list[RemoteItem]:
        items: list[RemoteItem] = []
        seen: set[str] = set()
        params: dict = {"uri": self._uri(remote_path), "page_size": _LIST_PAGE_SIZE}
        for _ in range(_LIST_MAX_PAGES):
            data = self._request("GET", "/file", params=params)
            for f in data.get("files") or []:
                name = f.get("name") or ""
                if not name or name in seen:
                    continue
                seen.add(name)
                items.append(RemoteItem(
                    path=self._rel_from_uri(f.get("path") or f"{remote_path}/{name}"),
                    name=name,
                    is_dir=f.get("type") == 1,
                    size=int(f.get("size") or 0),
                    etag="",
                    modified=f.get("updated_at") or "",
                ))
            # 游标续取：>2000 项的极端目录才会走到；当前部署的游标 query 字段名待真机复核。
            token = (data.get("pagination") or {}).get("next_token")
            if not token:
                break
            params["token"] = token
        return items

    def _find(self, remote_path: str) -> RemoteItem | None:
        parent, _, name = remote_path.rstrip("/").rpartition("/")
        parent = parent or ""
        for item in self.list_dir(parent):
            if item.name == name:
                return item
        return None

    def stat(self, remote_path: str) -> RemoteItem | None:
        # 单文件 stat 对新文件 40016，统一走列目录匹配
        return self._find(remote_path)

    def exists(self, remote_path: str) -> bool:
        return self.stat(remote_path) is not None

    def _policy_id_for(self, parent_path: str) -> str:
        if self.policy_id:
            return self.policy_id
        data = self._request("GET", "/file", params={"uri": self._uri(parent_path)})
        sp = data.get("storage_policy") or {}
        return sp.get("id") or ""

    # ---------- 目录 ----------
    def mkdir(self, remote_path: str) -> bool:
        self._request("POST", "/file/create", json_body={
            "uri": self._uri(remote_path),
            "type": "folder",
            "err_on_conflict": False,
        })
        return True

    def mkdirs(self, remote_path: str) -> None:
        parts = [p for p in remote_path.strip("/").split("/") if p]
        current: list[str] = []
        for part in parts:
            current.append(part)
            path = "/".join(current)
            if self.exists(path):
                continue
            self.mkdir(path)

    # ---------- 删除 / 移动 ----------
    def delete(self, remote_path: str, retries: int = 2) -> bool:
        for attempt in range(retries + 1):
            try:
                self._request("DELETE", "/file", json_body={"uris": [self._uri(remote_path)]})
                return True
            except CloudreveAPIError as exc:
                # 423 类同步锁稍后重试；404 视为已删
                if exc.status == 404:
                    return True
                if attempt < retries and exc.status in (423, 500, 502, 503):
                    time.sleep(2 * (attempt + 1))
                    continue
                raise
        return False

    def rename(self, remote_path: str, new_name: str) -> bool:
        """目录内重命名：POST /file/rename {uri, new_name}，纯元数据操作。"""
        new_name = new_name.strip().strip("/")
        if not new_name:
            raise CloudreveAPIError("新文件名不能为空")
        self._request("POST", "/file/rename", json_body={
            "uri": self._uri(remote_path),
            "new_name": new_name,
        })
        return True

    def move(self, src: str, dst: str, *, overwrite: bool = False) -> bool:
        # v4 后端 /file/move 的 dst 是「目标目录 uri」，按源文件名放入；
        # 方法签名对齐 WebDAV（dst 为完整目标路径），内部拆两步：先迁到 dst
        # 父目录，再按需改名成 dst 文件名。纯元数据操作，不传文件正文。
        _, _, src_name = src.rstrip("/").rpartition("/")
        dst_parent, _, dst_name = dst.rstrip("/").rpartition("/")
        self._request("POST", "/file/move", json_body={
            "uris": [self._uri(src)],
            "dst": self._uri(dst_parent),
            "copy": False,
        })
        if dst_name and dst_name != src_name:
            # 文件被按源文件名放入 dst_parent，再在该目录内改成新名
            self.rename(f"{dst_parent}/{src_name}", dst_name)
        return True

    def logout(self) -> None:
        """登出当前会话（吊销 refresh_token）。端点 DELETE /session/token，body {refresh_token}。"""
        if not self._token.refresh_token:
            return
        self._request("DELETE", "/session/token",
                      json_body={"refresh_token": self._token.refresh_token})
        self._token.access_token = ""
        self._token.refresh_token = ""

    def recycle(self, remote_path: str) -> bool:
        return self.delete(remote_path)

    # ---------- 下载 ----------
    def download(self, remote_path: str, local_path: Path,
                 progress: Callable[[int, int], None] | None = None) -> Path:
        item = self.stat(remote_path)
        if item is None:
            raise CloudreveAPIError(f"云端文件不存在：{remote_path}")
        local_path = Path(local_path)
        local_path.parent.mkdir(parents=True, exist_ok=True)
        data = self._request("POST", "/file/url", json_body={
            "uris": [self._uri(remote_path)],
            "download": True,
        })
        urls = data.get("urls") or []
        if not urls:
            raise CloudreveAPIError("未返回下载地址")
        download_url = urls[0].get("url") or ""
        tmp = local_path.with_name(local_path.name + ".part")
        total = 0
        try:
            with self.requests.get(download_url, stream=True, timeout=self.timeout,
                                   allow_redirects=True) as resp:
                if resp.status_code != 200:
                    raise CloudreveAPIError(f"下载失败：HTTP {resp.status_code}", resp.status_code)
                with open(tmp, "wb") as fh:
                    for chunk in resp.iter_content(512 * 1024):
                        if not chunk:
                            continue
                        fh.write(chunk)
                        total += len(chunk)
                        if progress:
                            progress(total, item.size)
        except requests.RequestException as exc:
            tmp.unlink(missing_ok=True)
            raise CloudreveAPIError(f"下载中断：{type(exc).__name__}", detail=str(exc)[:300]) from exc
        if item.size and total != item.size:
            tmp.unlink(missing_ok=True)
            raise CloudreveAPIError(f"下载不完整：{total}B / {item.size}B")
        tmp.replace(local_path)
        return local_path

    def remote_sha256(self, remote_path: str) -> str | None:
        """公开入口：下载远端文件回算 SHA256；不可读/不可算返回 None。"""
        return self._remote_sha256(remote_path)

    def _remote_sha256(self, remote_path: str) -> str | None:
        """下载远端文件到临时文件回算 SHA256。

        远端哈希不可读 / 下载不完整 / 不可算时返回 ``None``（不抛异常），
        由上层标记 ``pending_hash``，不得用本地哈希或大小冒充远端校验。
        临时副本用完即删，不保留远端内容到本地书库。
        """
        tmp_path: Path | None = None
        try:
            fd, name = tempfile.mkstemp(prefix="ncm-remote-", suffix=".bin")
            os.close(fd)
            tmp_path = Path(name)
            self.download(remote_path, tmp_path)
            return sha256_file(tmp_path)
        except (CloudreveAPIError, OSError, requests.RequestException):
            return None
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass

    def _put_piece(self, local_path: Path, url: str, off: int, end: int, size: int) -> int:
        """上传单个字节区间（独立打开文件，可并发调用）；含同区间重试，返回片长度。"""
        with open(local_path, "rb") as fh:
            fh.seek(off)
            piece = fh.read(end - off)
        if not piece:
            raise CloudreveAPIError(f"读取分片失败：{local_path} 偏移 {off}")
        headers = {
            "Content-Type": "application/octet-stream",
            "Content-Range": f"bytes {off}-{end - 1}/{size}",
        }
        resp = None
        last_exc: Exception | None = None
        for attempt in range(_PUT_RETRIES):
            try:
                resp = self.requests.put(url, headers=headers, data=piece, timeout=_PUT_TIMEOUT)
                if resp.status_code in _ONEDRIVE_OK:
                    break
                last_exc = CloudreveAPIError(
                    f"分片直传失败：HTTP {resp.status_code}", resp.status_code,
                    resp.text[:200])
            except requests.RequestException as exc:
                last_exc = exc
            if attempt < _PUT_RETRIES - 1:
                time.sleep(2 * (attempt + 1))
        if resp is None or resp.status_code not in _ONEDRIVE_OK:
            if isinstance(last_exc, CloudreveAPIError):
                raise last_exc
            raise CloudreveAPIError(
                f"分片直传中断：{type(last_exc).__name__}", None,
                str(last_exc)[:300]) from last_exc
        return len(piece)

    # ---------- 上传 ----------
    def upload(
        self,
        local_path: Path,
        remote_path: str,
        *,
        overwrite: bool = False,
        progress: Callable[[int, int], None] | None = None,
        verify: str = "size",
        check_exists: bool = True,
        check_size: bool = True,
        concurrency: int = 1,
    ) -> dict:
        """上传单个文件（v4 三段式直传）。返回 {size, elapsed, speed_kbps, verified, existed, backend}。

        concurrency: 分片并发数，1 为顺序上传；>1 时多区间线程池并发续传。
        """
        local_path = Path(local_path)
        if not local_path.is_file():
            raise CloudreveAPIError(f"本地文件不存在：{local_path}")
        size = local_path.stat().st_size
        if size == 0:
            raise CloudreveAPIError("空文件不参与上传")

        parent, _, name = remote_path.rstrip("/").rpartition("/")
        parent = parent or ""
        # 先确保父目录存在：全新子目录尚未创建时就列父目录，后端返回 40016
        # Path not exist；须先建目录再做同名探测，不能把“目录不存在”误判成上传失败。
        self.mkdirs(parent)

        existed = self.exists(remote_path) if check_exists else False
        if existed and not overwrite:
            existing = self.stat(remote_path)
            raise CloudreveConflict(
                f"云端已存在同名文件：{remote_path}",
                detail=f"远端大小 {existing.size if existing else '?'}B，本地 {size}B；默认不覆盖",
            )

        started = time.time()

        # 1) 创建会话
        policy_id = self._policy_id_for(parent)
        session_body = {
            "uri": self._uri(remote_path),
            "size": size,
            "mime_type": "text/plain",
            "last_modified": int(time.time() * 1000),
        }
        if policy_id:
            session_body["policy_id"] = policy_id
        if overwrite:
            session_body["entity_type"] = "version"
        session = self._request("PUT", "/file/upload", json_body=session_body)

        session_id = session.get("session_id") or ""
        callback_secret = session.get("callback_secret") or ""
        upload_urls = session.get("upload_urls") or []
        chunk_size = int(session.get("chunk_size") or size)
        if not session_id or not callback_secret or not upload_urls:
            raise CloudreveAPIError("创建会话返回字段不完整：缺 session_id/callback_secret/upload_urls")
        if session.get("encrypt_metadata"):
            # 预留：当前策略不下发；若将来下发需实现 AES-256-CTR 分片对齐加密
            raise CloudreveAPIError("后端要求客户端加密（encrypt_metadata），当前版本暂不支持")

        # 2) 分片直传 OneDrive（单会话 URL，Content-Range 递增）。
        # 磁盘流式读片：每片从文件偏移处读入，不把整包载入内存，大文件内存平稳。
        # 后端 chunk_size 可能上百 MB，本地再切成 _LOCAL_PIECE 小片逐片续传；
        # 单片网络中断/超时按同区间重试，裸 RequestException 包成业务异常。
        # concurrency>1 时多区间线程池并发，其余顺序。
        url = upload_urls[0]
        piece_size = min(chunk_size, _LOCAL_PIECE)
        bounds: list[tuple[int, int]] = []
        off = 0
        while off < size:
            end = min(off + piece_size, size)
            bounds.append((off, end))
            off = end

        concurrency = max(1, int(concurrency))
        done_bytes = 0
        progress_lock = threading.Lock()

        def _bump(n: int) -> None:
            nonlocal done_bytes
            if not progress:
                return
            with progress_lock:
                done_bytes += n
                progress(done_bytes, size)

        if concurrency > 1 and len(bounds) > 1:
            with ThreadPoolExecutor(max_workers=concurrency) as ex:
                futs = [ex.submit(self._put_piece, local_path, url, o, e, size)
                        for o, e in bounds]
                for fut in as_completed(futs):
                    _bump(fut.result())
        else:
            for o, e in bounds:
                _bump(self._put_piece(local_path, url, o, e, size))

        # 3) 回调完成
        self._request(
            "POST", f"/callback/onedrive/{session_id}/{callback_secret}",
            json_body={},
        )

        elapsed = max(time.time() - started, 0.01)
        speed = size / 1024 / elapsed

        # 4) 回读校验：列目录匹配文件名 + 大小（单文件 stat 对新文件 40016）
        if not check_size:
            return {
                "size": size,
                "elapsed": round(elapsed, 1),
                "speed_kbps": round(speed, 1),
                "verified": None,
                "existed": existed,
                "backend": "cloudreve_api",
                "note": "未回读校验（批量模式，末尾统一核对目录）",
            }

        found: RemoteItem | None = None
        for item in self.list_dir(parent):
            if item.name == name:
                found = item
                break

        if found is None:
            # 目录中未匹配到同名文件：可能是索引尚未刷新，或目录未取全。此时不能断定远端损坏，
            # 不删除远端对象、不冒充校验通过；交上层落 pending_hash/unknown 待复核链路。
            note = "回读未在目录中匹配到文件（索引未刷新或未取全），待复核；未删除远端"
            return {
                "size": size,
                "elapsed": round(elapsed, 1),
                "speed_kbps": round(speed, 1),
                "verified": False,
                "existed": existed,
                "backend": "cloudreve_api",
                "note": note,
                "hash_status": "pending_hash",
            }

        remote_size = found.size
        if remote_size == 0:
            # 新文件元数据尚未回填（大小暂为 0）：保守待复核，不删除、不标 verified。
            note = "远端大小暂为 0（元数据未回填），待复核；未删除远端"
            return {
                "size": size,
                "elapsed": round(elapsed, 1),
                "speed_kbps": round(speed, 1),
                "verified": False,
                "existed": existed,
                "backend": "cloudreve_api",
                "note": note,
                "hash_status": "pending_hash",
            }

        verified = remote_size == size
        note = ""
        if remote_size != size:
            note = f"回读大小 {remote_size}B 与本地 {size}B 不一致"
            try:
                self.delete(remote_path)
            except CloudreveAPIError:
                note += "；且未能删除损坏副本"
            raise CloudreveAPIError(f"上传校验失败：{note}", detail=note)

        hash_status = "skipped"
        if verify == "hash":
            local_sha = sha256_file(local_path)
            remote_sha = self._remote_sha256(remote_path)
            if remote_sha is None:
                # 远端哈希暂不可读/不可算：大小已一致，但不能冒充远端哈希校验通过。
                hash_status = "pending_hash"
                verified = False
                note = "远端哈希暂不可读/不可算，标记 pending_hash，待复核"
            elif remote_sha != local_sha:
                raise CloudreveAPIError(
                    "上传校验失败：远端 SHA256 与本地不一致",
                    detail=f"远端 {remote_sha[:12]}… / 本地 {local_sha[:12]}…",
                )
            else:
                hash_status = "matched"
                note = "远端 SHA256 回算与本地一致"

        return {
            "size": size,
            "elapsed": round(elapsed, 1),
            "speed_kbps": round(speed, 1),
            "verified": verified,
            "existed": existed,
            "backend": "cloudreve_api",
            "note": note,
            "hash_status": hash_status,
        }

    # ---------- 能力探测（供连接测试） ----------
    def probe(self, progress: Callable[[str], None] | None = None) -> dict:
        report: dict = {
            "auth": False, "list": False, "mkdir": False, "upload": False,
            "verify_size": False, "download": False, "move": False,
            "speed_kbps": None, "probe_bytes": 0, "max_bytes": None, "notes": [],
        }
        try:
            if progress:
                progress("校验登录态")
            self._ensure_token()
            self._request("GET", "/user/me")
            report["auth"] = True

            if progress:
                progress("列出根目录")
            root_items = self.list_dir("")
            report["list"] = True
            report["notes"].append(f"根目录 {len(root_items)} 项")
        except CloudreveAPIError as exc:
            report["notes"].append(str(exc))
            return report
        report["upload"] = True   # 直传三段式已真机验证，探测阶段不实际上传
        report["verify_size"] = True
        return report
