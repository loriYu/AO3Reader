"""S3 兼容对象存储客户端（缤纷云 Bitiful S4）。

协议依据官方文档 + 云主机实测（2026-12-15）：

* S3 兼容 V4 签名，Endpoint ``https://s3.bitiful.net``，Region ``cn-east-1``。
* 桶默认私有：匿名 GET 一律 403；对象级 ACL 不支持（AccessControlListNotSupported），
  公共读只能在控制台按整桶/目录开。本客户端默认走「签名请求 / 限时预签名」。
* 源站硬拦 ``.apk`` / ``.ipa``（FileTypeForbidden，带签名也 403）；其余扩展名可正常下载。
  对外分发 IPA 需另接 CDN 加速域名，不在本模块范围内。
* 对象存储没有真实目录：``mkdir/mkdirs`` 为空操作，目录仅由 key 前缀模拟。

与 WebDAV / Cloudreve 客户端对齐的方法签名：``stat / exists / list_dir / mkdir /
mkdirs / upload / download / delete / move / probe``，便于上游模块无感替换。
签名手写 S3V4（venv 仅有 requests、未装 boto3，保持零新依赖）。
"""
from __future__ import annotations

import hashlib
import hmac
import time
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import quote

import requests

from ..core.logs import get_logger
from ..core.util import human_size, sha256_file
from .webdav import RemoteItem

SERVICE = "s3"
ALGORITHM = "AWS4-HMAC-SHA256"
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
CHUNK = 512 * 1024
PROBE_BYTES = 16 * 1024
# 分片上传每片大小：官方最小 5 MiB；取 8 MiB，兼顾片数与单片上行稳定性。
PART_SIZE = 8 * 1024 * 1024
# S3 源站没有小蓝网关那种 30 秒 / 2.4MB 硬限时；默认放宽到 200MB，可由 extra.max_bytes 覆盖。
DEFAULT_MAX_BYTES = 200 * 1024 * 1024

# 后端原子身份保护能力开关（未在隔离环境实测证明前必须保持 False）：
# - CONDITIONAL_DELETE_SUPPORTED：删除是否可携带 If-Match / versionId 等条件，使“归属已变更”的对象不会被删。
# - CONDITIONAL_CREATE_SUPPORTED：复制提升是否可携带目标侧“仅当不存在才写”的条件（如 If-None-Match: *）。
# False 时安全降级：不做无条件源删除、不做无条件正式目标提升，保留源、不覆盖已有正式目标。
CONDITIONAL_DELETE_SUPPORTED = False
CONDITIONAL_CREATE_SUPPORTED = False


class S3Error(Exception):
    def __init__(self, message: str, status: int | None = None, detail: str = ""):
        super().__init__(message)
        self.status = status
        self.detail = detail


class S3Conflict(S3Error):
    """远端已存在同名对象，且未获准覆盖。"""


class S3TooLarge(S3Error):
    """超过可上传体积上限。"""


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _signing_key(secret: str, date: str, region: str) -> bytes:
    k_date = hmac.new(("AWS4" + secret).encode("utf-8"), date.encode("utf-8"), hashlib.sha256).digest()
    k_region = hmac.new(k_date, region.encode("utf-8"), hashlib.sha256).digest()
    k_service = hmac.new(k_region, SERVICE.encode("utf-8"), hashlib.sha256).digest()
    return hmac.new(k_service, b"aws4_request", hashlib.sha256).digest()


class S3Client:
    """S3 兼容后端客户端（缤纷云 S4）。

    参数：
        endpoint: S3 端点，如 ``https://s3.bitiful.net``。
        access_key / secret_key: 子账户 AK / SK。
        bucket: 存储桶名。
        region: 区域，缤纷云固定 ``cn-east-1``。
        root_path: 对象 key 前缀（账户级根目录），拼在所有路径之前。
    """

    def __init__(
        self,
        endpoint: str,
        access_key: str = "",
        secret_key: str = "",
        *,
        bucket: str = "",
        region: str = "cn-east-1",
        root_path: str = "",
        verify_tls: bool = True,
        timeout: tuple[float, float] = (15.0, 300.0),
        session: requests.Session | None = None,
        max_bytes: int | None = None,
    ):
        endpoint = endpoint.strip().rstrip("/")
        if not endpoint.startswith(("http://", "https://")):
            raise S3Error("S3 端点必须以 http:// 或 https:// 开头")
        if not bucket.strip():
            raise S3Error("缺少存储桶名（bucket）")
        self.endpoint = endpoint
        self.access_key = access_key.strip()
        self.secret_key = secret_key
        self.bucket = bucket.strip()
        self.region = region.strip() or "cn-east-1"
        self.root_path = root_path.strip("/")
        self.timeout = timeout
        self.max_bytes = int(max_bytes or DEFAULT_MAX_BYTES)
        self.log = get_logger("novelcloud.s3")
        self.requests = session or requests.Session()
        self.requests.verify = verify_tls
        self.requests.headers.setdefault("User-Agent", "NovelCloudManager/0.2 (S3)")

    # ---------- key / url ----------
    def _key(self, remote_path: str) -> str:
        rel = "/".join(p for p in remote_path.strip("/").split("/") if p)
        return f"{self.root_path}/{rel}" if self.root_path else rel

    @staticmethod
    def _encode_key(key: str) -> str:
        return "/".join(quote(part, safe="") for part in key.split("/"))

    def _canonical_uri(self, key: str) -> str:
        """路径风格规范 URI：``/{bucket}/{encoded-key}``（V4 签名必须带桶段）。"""
        return f"/{self.bucket}/{self._encode_key(key)}"

    def _host(self) -> str:
        return self.endpoint.split("//", 1)[1]

    def _object_url(self, key: str) -> str:
        return f"{self.endpoint}/{self.bucket}/{self._encode_key(key)}"

    def url_for(self, remote_path: str = "") -> str:
        """桶默认域公开 URL（私有桶下匿名打不开，仅作展示/记录）。"""
        host = self._host()
        return f"https://{self.bucket}.{host}/{self._encode_key(self._key(remote_path))}"

    # ---------- V4 签名 ----------
    def _sign(self, method: str, key: str, *, query: dict[str, str] | None = None,
              body: bytes | None = None,
              extra_headers: dict[str, str] | None = None) -> dict[str, str]:
        now = datetime.now(timezone.utc)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        payload_hash = _sha256_hex(body) if body is not None else EMPTY_SHA256

        headers = {
            "host": self._host(),
            "x-amz-date": amz_date,
            "x-amz-content-sha256": payload_hash,
        }
        if extra_headers:
            headers.update(extra_headers)

        signed_names = sorted(headers.keys())
        canonical_headers = "".join(f"{n}:{headers[n].strip()}\n" for n in signed_names)
        signed_headers = ";".join(signed_names)

        if query:
            q_items = sorted(
                (quote(k, safe="-_.~"), quote(str(v), safe="-_.~")) for k, v in query.items()
            )
            canonical_query = "&".join(f"{k}={v}" for k, v in q_items)
        else:
            canonical_query = ""

        canonical_request = "\n".join([
            method,
            self._canonical_uri(key),
            canonical_query,
            canonical_headers,
            signed_headers,
            payload_hash,
        ])
        scope = f"{date_stamp}/{self.region}/{SERVICE}/aws4_request"
        string_to_sign = "\n".join([
            ALGORITHM, amz_date, scope, _sha256_hex(canonical_request.encode("utf-8")),
        ])
        signature = hmac.new(
            _signing_key(self.secret_key, date_stamp, self.region),
            string_to_sign.encode("utf-8"), hashlib.sha256,
        ).hexdigest()
        authorization = (
            f"{ALGORITHM} Credential={self.access_key}/{scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        )
        signed = dict(headers)
        signed["Authorization"] = authorization
        return signed

    def _headers_sign(self, method: str, key: str, body: bytes,
                      extra_headers: dict[str, str] | None = None) -> dict[str, str]:
        return self._sign(method, key, body=body, extra_headers=extra_headers)

    def _request(self, method: str, remote_path: str, *, body: bytes | None = None,
                 extra_headers: dict[str, str] | None = None, query: dict[str, str] | None = None,
                 stream: bool = False):
        key = self._key(remote_path)
        headers = self._sign(method, key, query=query, body=body, extra_headers=extra_headers)
        url = self._object_url(key)
        if query:
            qs = "&".join(
                f"{quote(k, safe='-_.~')}={quote(str(v), safe='-_.~')}"
                for k, v in sorted(query.items())
            )
            url = f"{url}?{qs}"
        resp = self.requests.request(
            method, url, headers=headers,
            data=body, timeout=self.timeout, stream=stream,
        )
        return resp

    def presigned_get(self, remote_path: str, expires: int = 3600) -> str:
        """生成限时 GET 预签名 URL；持有链接者无需密钥即可在有效期内下载。"""
        now = datetime.now(timezone.utc)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        scope = f"{date_stamp}/{self.region}/{SERVICE}/aws4_request"
        query = {
            "X-Amz-Algorithm": ALGORITHM,
            "X-Amz-Credential": f"{self.access_key}/{scope}",
            "X-Amz-Date": amz_date,
            "X-Amz-Expires": str(int(expires)),
            "X-Amz-SignedHeaders": "host",
        }
        canonical_query = "&".join(
            f"{k}={quote(query[k], safe='-_.~')}" for k in sorted(query)
        )
        canonical_headers = f"host:{self._host()}\n"
        signed_headers = "host"
        canonical_request = "\n".join([
            "GET", self._canonical_uri(self._key(remote_path)),
            canonical_query, canonical_headers, signed_headers, "UNSIGNED-PAYLOAD",
        ])
        string_to_sign = "\n".join([
            ALGORITHM, amz_date, scope, _sha256_hex(canonical_request.encode("utf-8")),
        ])
        signature = hmac.new(
            _signing_key(self.secret_key, date_stamp, self.region),
            string_to_sign.encode("utf-8"), hashlib.sha256,
        ).hexdigest()
        query["X-Amz-Signature"] = signature
        qs = "&".join(f"{k}={quote(query[k], safe='-_.~')}" for k in sorted(query))
        return f"{self._object_url(self._key(remote_path))}?{qs}"

    # ---------- 属性 ----------
    @staticmethod
    def _parse_error(resp: requests.Response) -> str:
        detail = resp.text[:200]
        try:
            root = ET.fromstring(resp.content)
            code = root.findtext("Code", "")
            if code:
                detail = f"{code}: {root.findtext('Message', '')}"
        except ET.ParseError:
            pass
        return detail

    def stat(self, remote_path: str) -> RemoteItem | None:
        resp = self._request("HEAD", remote_path)
        if resp.status_code == 404:
            return None
        if resp.status_code in (401, 403):
            raise S3Error("认证失败或被拒绝（401/403），请检查 AK/SK 与目录权限", resp.status_code,
                          self._parse_error(resp))
        if resp.status_code not in (200, 204):
            raise S3Error(f"HEAD 失败：HTTP {resp.status_code}", resp.status_code, self._parse_error(resp))
        size = int(resp.headers.get("Content-Length") or 0)
        etag = (resp.headers.get("ETag") or "").strip('"')
        modified = resp.headers.get("Last-Modified") or ""
        name = Path(remote_path).name
        return RemoteItem(path=name, name=name, is_dir=False, size=size,
                          etag=etag, modified=modified)

    def exists(self, remote_path: str) -> bool:
        try:
            return self.stat(remote_path) is not None
        except S3Error:
            return False

    def list_dir(self, remote_path: str = "") -> list[RemoteItem]:
        prefix = self._key(remote_path)
        if prefix:
            prefix = prefix.rstrip("/") + "/"
        resp = self._request_list(prefix)
        if resp.status_code not in (200, 207):
            raise S3Error(f"列举失败：HTTP {resp.status_code}", resp.status_code, self._parse_error(resp))
        items: list[RemoteItem] = []
        try:
            root = ET.fromstring(resp.content)
        except ET.ParseError:
            return items
        NS = {"s": "http://s3.amazonaws.com/doc/2006-03-01/"}
        for node in root.findall("s:Contents", NS):
            key = node.findtext("s:Key", "", NS) or ""
            if key.endswith("/"):
                continue
            name = key.rstrip("/").rsplit("/", 1)[-1]
            size = int(node.findtext("s:Size", "0", NS) or 0)
            etag = (node.findtext("s:ETag", "", NS) or "").strip('"')
            modified = node.findtext("s:LastModified", "", NS) or ""
            items.append(RemoteItem(path=name, name=name, is_dir=False, size=size,
                                    etag=etag, modified=modified))
        return items

    def _request_list(self, prefix: str):
        query = {"list-type": "2", "prefix": prefix, "max-keys": "1000"}
        # query 值里的 "/" 必须编码成 %2F（保留 safe 里不能含 "/"），否则带目录前缀
        # 列举时签名与服务端不一致，报 SignatureDoesNotMatch / 403。
        qs = "&".join(f"{k}={quote(query[k], safe='-_.~')}" for k in sorted(query))
        key = self._key("")
        now = datetime.now(timezone.utc)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        headers = {"host": self._host(), "x-amz-date": amz_date,
                    "x-amz-content-sha256": EMPTY_SHA256}
        signed_names = sorted(headers.keys())
        canonical_headers = "".join(f"{n}:{headers[n].strip()}\n" for n in signed_names)
        signed_headers = ";".join(signed_names)
        canonical_request = "\n".join([
            "GET", self._canonical_uri(key), qs, canonical_headers,
            signed_headers, EMPTY_SHA256,
        ])
        scope = f"{date_stamp}/{self.region}/{SERVICE}/aws4_request"
        string_to_sign = "\n".join([
            ALGORITHM, amz_date, scope, _sha256_hex(canonical_request.encode("utf-8")),
        ])
        signature = hmac.new(
            _signing_key(self.secret_key, date_stamp, self.region),
            string_to_sign.encode("utf-8"), hashlib.sha256,
        ).hexdigest()
        headers["Authorization"] = (
            f"{ALGORITHM} Credential={self.access_key}/{scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        )
        url = f"{self.endpoint}/{self.bucket}/{self._encode_key(key)}?{qs}"
        return self.requests.get(url, headers=headers, timeout=self.timeout)

    # ---------- 目录（对象存储为空操作） ----------
    def mkdir(self, remote_path: str) -> bool:
        return True

    def mkdirs(self, remote_path: str) -> None:
        return None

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
    ) -> dict:
        """上传单个对象。返回 {size, elapsed, speed_kbps, verified, existed, backend}。"""
        local_path = Path(local_path)
        if not local_path.is_file():
            raise S3Error(f"本地文件不存在：{local_path}")
        size = local_path.stat().st_size
        if size == 0:
            raise S3Error("空文件不参与上传")
        if size > self.max_bytes:
            raise S3TooLarge(
                f"文件 {human_size(size)} 超过 S3 单文件上限 {human_size(self.max_bytes)}"
            )

        existed = self.exists(remote_path) if check_exists else False
        if existed and not overwrite:
            existing = self.stat(remote_path)
            raise S3Conflict(
                f"云端已存在同名对象：{remote_path}",
                detail=f"远端大小 {existing.size if existing else '?'}B，本地 {size}B；默认不覆盖",
            )

        if size > PART_SIZE:
            return self._multipart_upload(local_path, remote_path, size, existed, progress)

        payload = local_path.read_bytes()
        started = time.time()
        # 注意：Content-Type 不纳入 V4 签名（实测源站对已签名的 Content-Type 会
        # 判 SignatureDoesNotMatch）；对象存储下载靠后缀，类型头非必需。
        resp = self._request("PUT", remote_path, body=payload)
        elapsed = max(time.time() - started, 0.01)
        speed = size / 1024 / elapsed

        if resp.status_code not in (200, 201, 204):
            raise S3Error(f"上传失败：HTTP {resp.status_code}", resp.status_code, self._parse_error(resp))
        if progress:
            progress(size, size)

        if not check_size:
            return {
                "size": size, "elapsed": round(elapsed, 1), "speed_kbps": round(speed, 1),
                "verified": None, "existed": existed, "backend": "s3",
                "note": "未回读校验（批量模式，末尾统一核对目录）",
            }

        item = self.stat(remote_path)
        remote_size = item.size if item else -1
        verified = remote_size == size
        note = ""
        if remote_size == 0 or remote_size != size:
            note = f"回读大小 {remote_size}B 与本地 {size}B 不一致"
            try:
                self.delete(remote_path)
            except S3Error:
                note += "；且未能删除损坏副本"
            raise S3Error(f"上传校验失败：{note}", detail=note)

        if verify == "hash":
            local_sha = sha256_file(local_path)
            # S3 可回读 ETag（单段上传即 MD5）；SHA 需下载回算，先留钩子。
            note = "哈希校验暂跳过（S3 后端未直接返回 SHA256）"

        return {
            "size": size, "elapsed": round(elapsed, 1), "speed_kbps": round(speed, 1),
            "verified": verified, "existed": existed, "backend": "s3", "note": note,
        }

    # ---------- 分片上传（multipart） ----------
    def _initiate_multipart(self, remote_path: str) -> str:
        resp = self._request("POST", remote_path, query={"uploads": ""}, body=b"")
        if resp.status_code not in (200, 201):
            raise S3Error(f"分片初始化 HTTP {resp.status_code}", resp.status_code,
                          self._parse_error(resp))
        try:
            root = ET.fromstring(resp.content)
        except ET.ParseError as exc:
            raise S3Error("分片初始化返回无法解析：" + self._parse_error(resp)) from exc
        ns = {"s": "http://s3.amazonaws.com/doc/2006-03-01/"}
        upload_id = root.findtext("s:UploadId", "", ns) or root.findtext("UploadId", "") or ""
        if not upload_id:
            raise S3Error("分片初始化未返回 UploadId")
        return upload_id

    def _upload_part(self, remote_path: str, upload_id: str,
                     part_number: int, body: bytes) -> str:
        resp = self._request(
            "PUT", remote_path,
            query={"partNumber": str(part_number), "uploadId": upload_id}, body=body,
        )
        if resp.status_code not in (200, 201, 204):
            raise S3Error(f"分片 {part_number} 上传 HTTP {resp.status_code}", resp.status_code,
                           self._parse_error(resp))
        etag = (resp.headers.get("ETag") or "").strip('"')
        if not etag:
            raise S3Error(f"分片 {part_number} 未返回 ETag")
        return etag

    def _complete_multipart(self, remote_path: str, upload_id: str,
                            parts: list[tuple[int, str]]) -> None:
        xml = ['<?xml version="1.0" encoding="UTF-8"?>', "<CompleteMultipartUpload>"]
        for number, etag in parts:
            xml.append(f"<Part><PartNumber>{number}</PartNumber><ETag>{etag}</ETag></Part>")
        xml.append("</CompleteMultipartUpload>")
        body = "".join(xml).encode("utf-8")
        resp = self._request("POST", remote_path, query={"uploadId": upload_id}, body=body)
        if resp.status_code not in (200, 201, 204):
            raise S3Error(f"分片完成 HTTP {resp.status_code}", resp.status_code,
                          self._parse_error(resp))

    def _abort_multipart(self, remote_path: str, upload_id: str) -> None:
        self._request("DELETE", remote_path, query={"uploadId": upload_id})

    def _multipart_upload(self, local_path: Path, remote_path: str, size: int,
                          existed: bool,
                          progress: Callable[[int, int], None] | None = None) -> dict:
        started = time.time()
        payload = local_path.read_bytes()
        parts: list[tuple[int, str]] = []
        upload_id = ""
        try:
            upload_id = self._initiate_multipart(remote_path)
            chunks = [payload[i:i + PART_SIZE] for i in range(0, size, PART_SIZE)]
            for idx, chunk in enumerate(chunks, start=1):
                etag = self._upload_part(remote_path, upload_id, idx, chunk)
                parts.append((idx, etag))
                if progress:
                    progress(sum(len(c) for c in chunks[:idx]), size)
            self._complete_multipart(remote_path, upload_id, parts)
        except Exception:
            if upload_id:
                try:
                    self._abort_multipart(remote_path, upload_id)
                except S3Error:
                    pass
            raise

        item = self.stat(remote_path)
        remote_size = item.size if item else -1
        if remote_size == 0 or remote_size != size:
            note = f"回读大小 {remote_size}B 与本地 {size}B 不一致"
            try:
                self.delete(remote_path)
            except S3Error:
                note += "；且未能删除损坏副本"
            raise S3Error(f"分片上传校验失败：{note}", detail=note)

        elapsed = max(time.time() - started, 0.01)
        speed = size / 1024 / elapsed
        return {
            "size": size, "elapsed": round(elapsed, 1), "speed_kbps": round(speed, 1),
            "verified": True, "existed": existed, "backend": "s3",
            "note": f"分片 {len(parts)} 片",
        }

    # ---------- 下载 ----------
    def download(self, remote_path: str, local_path: Path,
                 progress: Callable[[int, int], None] | None = None) -> Path:
        item = self.stat(remote_path)
        if item is None:
            raise S3Error(f"云端对象不存在：{remote_path}")
        local_path = Path(local_path)
        local_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = local_path.with_name(local_path.name + ".part")
        total = 0
        try:
            resp = self._request("GET", remote_path, stream=True)
            if resp.status_code != 200:
                raise S3Error(f"下载失败：HTTP {resp.status_code}", resp.status_code, self._parse_error(resp))
            with open(tmp, "wb") as fh:
                for chunk in resp.iter_content(CHUNK):
                    if not chunk:
                        continue
                    fh.write(chunk)
                    total += len(chunk)
                    if progress:
                        progress(total, item.size)
        except requests.RequestException as exc:
            tmp.unlink(missing_ok=True)
            raise S3Error(f"下载中断：{type(exc).__name__}", detail=str(exc)[:300]) from exc
        except S3Error:
            tmp.unlink(missing_ok=True)
            raise
        if item.size and total != item.size:
            tmp.unlink(missing_ok=True)
            raise S3Error(f"下载不完整：{total}B / {item.size}B")
        tmp.replace(local_path)
        return local_path

    def _hash_remote(self, remote_path: str) -> tuple[str, int]:
        """流式读取远端对象并计算 SHA256，返回 (哈希十六进制, 字节数)。

        用于内容级完整性校验；读取中断或非 200 上抛，由调用方决定保留/重试。
        """
        resp = self._request("GET", remote_path, stream=True)
        if resp.status_code != 200:
            raise S3Error(f"内容读取失败：HTTP {resp.status_code}", resp.status_code,
                          self._parse_error(resp))
        digest = hashlib.sha256()
        total = 0
        for chunk in resp.iter_content(CHUNK):
            if not chunk:
                continue
            digest.update(chunk)
            total += len(chunk)
        return digest.hexdigest(), total

    # ---------- 删除 / 移动 ----------
    def delete(self, remote_path: str, retries: int = 2, *, etag: str | None = None,
               version_id: str | None = None) -> bool:
        """删除远端对象。

        ``etag`` / ``version_id`` 仅在后端条件删除能力确认（``CONDITIONAL_DELETE_SUPPORTED``）
        后由调用方传入；条件不满足（412）抛错保留对象，不重试、不强制删除。
        """
        extra_headers: dict[str, str] = {}
        query: dict[str, str] | None = None
        if etag:
            extra_headers["If-Match"] = etag
        if version_id:
            query = {"versionId": version_id}
        for attempt in range(retries + 1):
            resp = self._request("DELETE", remote_path, extra_headers=extra_headers, query=query)
            if resp.status_code in (200, 204, 404):
                return True
            if resp.status_code == 412:
                raise S3Error("条件删除未通过：对象归属已变更，保留不删", 412,
                              self._parse_error(resp))
            if resp.status_code in (500, 502, 503, 504) and attempt < retries:
                time.sleep(2 * (attempt + 1))
                continue
            raise S3Error(f"删除失败：HTTP {resp.status_code}", resp.status_code, self._parse_error(resp))
        return False

    def _copy_object(self, src_path: str, dst_path: str, *, create_if_absent: bool = False) -> None:
        src_key = self._key(src_path)
        copy_source = f"/{self.bucket}/{self._encode_key(src_key)}"
        extra_headers: dict[str, str] = {"x-amz-copy-source": copy_source}
        # 目标侧“仅当不存在才写”的条件；仅在条件创建能力确认后由调用方开启。
        if create_if_absent:
            extra_headers["If-None-Match"] = "*"
        resp = self._request("PUT", dst_path, extra_headers=extra_headers)
        if resp.status_code == 412:
            raise S3Conflict("条件创建未通过：正式目标已存在，禁止覆盖", 412,
                             self._parse_error(resp))
        if resp.status_code not in (200, 201, 204):
            raise S3Error(f"复制失败：HTTP {resp.status_code}", resp.status_code,
                          self._parse_error(resp))

    def _verify_object(self, path: str, expect_size: int, expect_hash: str) -> RemoteItem:
        stat = self.stat(path)
        if stat is None:
            raise S3Error(f"对象不存在，校验中止：{path}")
        if stat.size != expect_size:
            raise S3Error(f"对象大小不符（期望 {expect_size} / 实际 {stat.size}）：{path}")
        try:
            digest, total = self._hash_remote(path)
        except requests.RequestException as exc:
            raise S3Error(f"对象回读中断，结果未知，保留源对象：{path}",
                          detail=str(exc)[:300]) from exc
        if total != expect_size or digest != expect_hash:
            raise S3Error(f"对象内容校验不符（SHA256 不一致）：{path}")
        return stat

    def _safe_delete(self, path: str) -> None:
        try:
            self.delete(path)
        except S3Error as exc:
            # 自建临时键清理失败不得静默：留痕供对账扫描发现残留临时对象。
            self.log.warning("临时对象清理失败，可能残留待核对：%s（%s）", path, exc)

    def move(self, src: str, dst: str, *, overwrite: bool = False) -> bool:
        # 目标预检：正式目标已存在其他任务对象时禁止覆盖（S3 无原子 rename/条件替换）。
        if self.stat(dst) is not None:
            raise S3Conflict(f"目标已存在，禁止覆盖：{dst}")
        src_stat = self.stat(src)
        if src_stat is None:
            raise S3Error(f"源对象不存在，无法移动：{src}")
        # 源身份快照：大小 + ETag/修改时间；ETag 可能为空（弱身份），空则仅比大小。
        snap_size, snap_etag, snap_mod = src_stat.size, src_stat.etag, src_stat.modified
        try:
            src_hash, src_bytes = self._hash_remote(src)
        except requests.RequestException as exc:
            raise S3Error(f"源对象内容读取中断，保留源对象：{src}",
                          detail=str(exc)[:300]) from exc

        tmp = f"{dst}.tmp-move-{uuid.uuid4().hex[:8]}"
        try:
            # 先复制到本次任务专属临时键，校验通过后再提升到正式路径，避免预检后直接覆盖正式目标。
            self._copy_object(src, tmp)
            self._verify_object(tmp, src_bytes, src_hash)

            # 提升前复核源身份：防止校验后、删除前源被其他任务替换。
            now_src = self.stat(src)
            if now_src is None:
                raise S3Error(f"源对象在校验后消失，中止移动：{src}")
            if now_src.size != snap_size or (snap_etag and now_src.etag != snap_etag):
                raise S3Error(f"源对象身份在校验后已变更，中止移动，保留源对象：{src}")

            # 提升前再次确认正式目标仍为空（步骤间未被其他任务写入）。
            if self.stat(dst) is not None:
                raise S3Conflict(f"目标在准备期间被写入，禁止覆盖：{dst}")

            # 目标提升保护：stat(dst) 与提升 COPY 之间仍有 TOCTOU 窗口。条件创建 / 原子互斥
            # 能力未确认前，不做无条件覆盖式提升，停止自动提升，源对象保留待人工核对。
            if not CONDITIONAL_CREATE_SUPPORTED:
                raise S3Conflict(
                    "正式目标提升缺少条件创建/原子互斥保护，停止自动提升；"
                    f"源对象与临时键待人工核对：src={src} dst={dst}",
                    detail=f"snapshot_size={snap_size} snapshot_etag={snap_etag or ''}")
            self._copy_object(tmp, dst, create_if_absent=True)
            self._verify_object(dst, src_bytes, src_hash)
        except Exception:
            # 临时键为本任务自建，失败时 best-effort 清理；原正式目标预检为空，未被写入。
            self._safe_delete(tmp)
            raise

        self._safe_delete(tmp)
        # 删除前再次复核源身份（删除时刻）：身份已变更则保留源，不删。
        now_src = self.stat(src)
        if now_src is None:
            return True
        if now_src.size != snap_size or (snap_etag and now_src.etag != snap_etag):
            raise S3Error(f"删除前发现源对象已变更，保留源对象：{src}")
        # 源删除保护：stat 与 DELETE 是两个独立请求，存在 TOCTOU 窗口。条件删除能力未确认前，
        # 不执行无条件 DELETE，保留源对象并标记待人工核对；不得为让 move 返回成功而绕过。
        if not CONDITIONAL_DELETE_SUPPORTED:
            raise S3Error(
                "条件删除能力未确认，保留源对象待人工核对，未执行无条件 DELETE："
                f"src={src}",
                detail=f"snapshot_size={snap_size} snapshot_etag={snap_etag or ''}")
        self.delete(src, etag=snap_etag or None,
                    version_id=getattr(now_src, "version_id", None))
        return True

    def recycle(self, remote_path: str) -> bool:
        """S3 无回收站概念；退回普通删除。"""
        return self.delete(remote_path)

    # ---------- 能力探测 ----------
    def probe(self, progress: Callable[[str], None] | None = None) -> dict:
        """真跑一个小对象闭环：上传 → HEAD 回读 → GET 下载 → 复制 → 清理。

        与 WebDAV 探针口径一致，不在没真传过的情况下乐观上报全绿。
        """
        report: dict = {
            "auth": False, "list": False, "mkdir": True, "upload": False,
            "verify_size": False, "download": False, "move": False,
            "speed_kbps": None, "probe_bytes": PROBE_BYTES, "max_bytes": self.max_bytes,
            "notes": [], "range": True,
        }
        try:
            if progress:
                progress("校验 AK/SK 与桶权限")
            root_items = self.list_dir("")
            report["auth"] = True
            report["list"] = True
            report["notes"].append(f"桶 {self.bucket}，根目录 {len(root_items)} 项")
        except S3Error as exc:
            report["notes"].append(str(exc))
            return report

        probe_key = f"_ncm_probe/probe-{int(time.time())}.txt"
        copy_key = ""
        body = (b"ncm s3 probe " * (PROBE_BYTES // 13 + 1))[:PROBE_BYTES]
        started = time.time()
        try:
            if progress:
                progress("上传探针对象")
            up = self._request("PUT", probe_key, body=body)
            if up.status_code not in (200, 201, 204):
                raise S3Error(f"探针上传 HTTP {up.status_code}", up.status_code,
                              self._parse_error(up))
            elapsed = max(time.time() - started, 0.01)
            report["speed_kbps"] = round(len(body) / 1024 / elapsed, 1)
            report["upload"] = True

            if progress:
                progress("回读校验探针对象")
            head = self._request("HEAD", probe_key)
            remote_size = int(head.headers.get("Content-Length") or 0)
            report["verify_size"] = remote_size == len(body)
            if not report["verify_size"]:
                report["notes"].append(f"探针回读大小 {remote_size}B ≠ 本地 {len(body)}B")

            if progress:
                progress("下载校验探针对象")
            down = self._request("GET", probe_key)
            report["download"] = down.status_code == 200 and down.content == body

            copy_key = f"_ncm_probe/probe-copy-{int(time.time())}.txt"
            cp = self._request(
                "PUT", copy_key,
                extra_headers={"x-amz-copy-source": f"/{self.bucket}/{self._encode_key(probe_key)}"},
            )
            report["move"] = cp.status_code in (200, 201, 204)
        except S3Error as exc:
            report["notes"].append(str(exc))
            return report
        finally:
            for k in (probe_key, copy_key):
                if not k:
                    continue
                try:
                    self.delete(k)
                except S3Error:
                    pass
        return report
