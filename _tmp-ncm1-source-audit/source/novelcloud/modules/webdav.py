"""通用 WebDAV 客户端。

设计依据来自对真实服务的实测（小蓝云盘 /dav，后端为 OneDrive 网关）：

* PROPFIND 正常；HEAD 会 302 跳转，所以一切属性读取走 PROPFIND。
* 服务端**忽略** ``Overwrite: F``，会直接覆盖 —— 因此覆盖保护必须由客户端
  先查存在性再决定，不能依赖请求头。
* 服务端**忽略** ``Content-Range`` 部分 PUT，每块都整体替换 —— 没有可分块续传，
  因此不做"假断点续传"，超过网关时限的文件直接拒绝并说明原因。
* 网关有约 30 秒的请求硬超时（超时返回 524），实测吞吐 60–100 KB/s，
  单文件上限约 2.4 MB。上限可通过 ``max_bytes`` 配置。
* DELETE 偶尔返回 423 Locked（OneDrive 正在同步），按可重试处理。
"""
from __future__ import annotations

import base64
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import quote

import requests

from ..core.logs import get_logger
from ..core.util import human_size, sha256_file

NS = {"d": "DAV:"}
PROPFIND_BODY = (
    b'<?xml version="1.0" encoding="utf-8"?>'
    b'<d:propfind xmlns:d="DAV:"><d:prop>'
    b"<d:displayname/><d:getcontentlength/><d:getlastmodified/>"
    b"<d:getetag/><d:resourcetype/>"
    b"<d:quota-available-bytes/><d:quota-used-bytes/>"
    b"</d:prop></d:propfind>"
)

DEFAULT_MAX_BYTES = 2_400_000   # 实测：2.4MB / 25.5s 成功，3MB 起 524
CHUNK = 512 * 1024


class WebDAVError(Exception):
    def __init__(self, message: str, status: int | None = None, detail: str = ""):
        super().__init__(message)
        self.status = status
        self.detail = detail


class WebDAVConflict(WebDAVError):
    """远端已存在同名文件，且未获准覆盖。"""


class WebDAVTooLarge(WebDAVError):
    """超过网关可上传体积上限。"""


@dataclass
class RemoteItem:
    path: str          # 相对根目录的路径（以 / 分隔，不带前缀）
    name: str
    is_dir: bool
    size: int
    etag: str
    modified: str


def _seg(path: str) -> str:
    return "/".join(quote(part, safe="") for part in [p for p in path.strip("/").split("/") if p])


def index_spans(indexes: list[int]) -> str:
    """把字符位置压成 "26-29" / "3、7-9" 这样的短串，用于提示用户。"""
    if not indexes:
        return ""
    spans: list[str] = []
    start = prev = indexes[0]
    for i in indexes[1:]:
        if i == prev + 1:
            prev = i
            continue
        spans.append(f"{start}" if start == prev else f"{start}-{prev}")
        start = prev = i
    spans.append(f"{start}" if start == prev else f"{start}-{prev}")
    return "、".join(spans)


def build_basic_auth(username: str, password: str) -> tuple[str, str]:
    """手工拼 Basic 认证头，返回 (头值, 提示文本)。

    不用 ``requests.auth`` 的原因：它把用户名/密码按 latin-1 编码，只要里面混进
    一个中文或全角字符就抛 ``UnicodeEncodeError``，而用户看到的只是「测试无反应」。
    这里按 UTF-8 编码（RFC 7617 允许 ``charset="UTF-8"``），既不会崩，也能在服务端
    不支持时给出一条说得清的 401，而不是一句 Python 编码报错。
    """
    token = f"{username}:{password}".encode("utf-8")
    header = "Basic " + base64.b64encode(token).decode("ascii")
    for label, value in (("用户名", username), ("密码", password)):
        bad = [i for i, ch in enumerate(value) if ord(ch) > 255]
        if bad:
            notice = (
                f"{label}里有 {len(bad)} 个非英文字符（第 {index_spans(bad)} 位），"
                "像是粘贴时混进了中文、全角符号或空格。已按 UTF-8 发送，"
                f"若服务端仍回 401，请把{label}改成纯英文/数字后再试"
            )
            return header, notice
        ctrl = [i for i, ch in enumerate(value) if ord(ch) < 32 or ord(ch) == 127]
        if ctrl:
            raise WebDAVError(f"{label}里有换行或控制字符（第 {index_spans(ctrl)} 位），无法放进认证头")
    return header, ""


class WebDAVClient:
    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        *,
        verify_tls: bool = True,
        timeout: tuple[float, float] = (15, 90),
        max_bytes: int = DEFAULT_MAX_BYTES,
        session: requests.Session | None = None,
    ):
        if not base_url.rstrip("/").startswith(("http://", "https://")):
            raise WebDAVError("WebDAV 地址必须以 http:// 或 https:// 开头")
        self.base_url = base_url.rstrip("/") + "/"
        self.max_bytes = max_bytes
        self.verify_tls = verify_tls
        self.timeout = timeout
        self.log = get_logger("novelcloud.webdav")
        self.requests = session or requests.Session()
        auth_header, self.auth_notice = build_basic_auth(username, password)
        self.requests.auth = None
        self.requests.headers["Authorization"] = auth_header
        self.requests.headers.setdefault("User-Agent", "NovelCloudManager/0.2 (WebDAV)")
        self.requests.verify = verify_tls

    # ---------- URL ----------
    def url_for(self, remote_path: str = "") -> str:
        rel = _seg(remote_path)
        return self.base_url + (rel + "/" if remote_path.endswith("/") else rel)

    # ---------- 属性 ----------
    def propfind(self, remote_path: str = "", depth: str = "0") -> list[RemoteItem]:
        url = self.url_for(remote_path)
        # 大目录的 PROPFIND 偶发「gzip 解压失败」（服务端压坏了/被中间层改写），
        # 直接要 identity 最省事，宁可多传点字节。
        resp = self.requests.request(
            "PROPFIND", url, data=PROPFIND_BODY,
            headers={"Depth": depth, "Accept-Encoding": "identity"}, timeout=self.timeout,
        )
        if resp.status_code == 404:
            return []
        if resp.status_code in (401, 403):
            raise WebDAVError("认证失败或被拒绝（401/403），请检查账号与应用专用密码", resp.status_code)
        if resp.status_code not in (200, 207):
            raise WebDAVError(f"PROPFIND 失败：HTTP {resp.status_code}", resp.status_code, resp.text[:300])
        return self._parse(resp.content)

    def _parse(self, content: bytes) -> list[RemoteItem]:
        items: list[RemoteItem] = []
        try:
            root = ET.fromstring(content)
        except ET.ParseError:
            # 小蓝云盘列大目录时会「XML 正常收尾 + 后面再拼一句 Internal Server Error」，
            # 整个文档就解析不了。这里把完整的 <D:response> 块抠出来重新组一个文档。
            root = self._salvage(content)
            if root is None:
                return items
        for node in root.findall("d:response", NS):
            href = node.findtext("d:href", "", NS) or ""
            name = href.rstrip("/").rsplit("/", 1)[-1]
            try:
                name = requests.utils.unquote(name)
            except Exception:  # noqa: BLE001
                pass
            is_dir = node.find(".//d:resourcetype/d:collection", NS) is not None
            raw_size = node.findtext(".//d:getcontentlength", "", NS) or ""
            items.append(
                RemoteItem(
                    path=name,
                    name=name,
                    is_dir=is_dir,
                    size=int(raw_size) if raw_size.isdigit() else 0,
                    etag=(node.findtext(".//d:getetag", "", NS) or "").strip('"'),
                    modified=node.findtext(".//d:getlastmodified", "", NS) or "",
                )
            )
        return items

    @staticmethod
    def _salvage(content: bytes) -> ET.Element | None:
        """从被截断/被追加垃圾的 multistatus 里救出完整的 response 块。"""
        text = content.decode("utf-8", "replace")
        blocks = re.findall(r"<D:response>.*?</D:response>", text, flags=re.S)
        if not blocks:
            return None
        rebuilt = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<D:multistatus xmlns:D="DAV:">' + "".join(blocks) + "</D:multistatus>"
        )
        try:
            return ET.fromstring(rebuilt)
        except ET.ParseError:
            return None

    def stat(self, remote_path: str) -> RemoteItem | None:
        items = self.propfind(remote_path, "0")
        return items[0] if items else None

    def exists(self, remote_path: str) -> bool:
        return self.stat(remote_path) is not None

    def list_dir(self, remote_path: str = "") -> list[RemoteItem]:
        return [i for i in self.propfind(remote_path, "1") if i.name]

    def quota(self) -> tuple[int | None, int | None]:
        url = self.url_for("")
        resp = self.requests.request("PROPFIND", url, data=PROPFIND_BODY, headers={"Depth": "0"}, timeout=self.timeout)
        if resp.status_code not in (200, 207):
            return None, None
        try:
            root = ET.fromstring(resp.content)
        except ET.ParseError:
            return None, None
        avail = root.findtext(".//d:quota-available-bytes", "", NS) or ""
        used = root.findtext(".//d:quota-used-bytes", "", NS) or ""
        return (int(avail) if avail.isdigit() else None, int(used) if used.isdigit() else None)

    # ---------- 目录 ----------
    def mkdir(self, remote_path: str) -> bool:
        url = self.url_for(remote_path)
        resp = self.requests.request("MKCOL", url, timeout=self.timeout)
        if resp.status_code in (200, 201, 204, 405):
            return True
        raise WebDAVError(f"创建目录失败：HTTP {resp.status_code}", resp.status_code, remote_path)

    def mkdirs(self, remote_path: str) -> None:
        parts = [p for p in remote_path.strip("/").split("/") if p]
        current: list[str] = []
        for part in parts:
            current.append(part)
            path = "/".join(current)
            if self.exists(path):
                continue
            self.mkdir(path)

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
        """上传单个文件。返回 {size, elapsed, speed_kbps, verified, existed}。

        check_exists / check_size 为 False 时不发那次 PROPFIND，省掉一个往返
        （OPDS 这类批量上传改成最后统一核对目录）。
        """
        local_path = Path(local_path)
        if not local_path.is_file():
            raise WebDAVError(f"本地文件不存在：{local_path}")
        size = local_path.stat().st_size
        if size == 0:
            raise WebDAVError("空文件不参与上传")

        # 覆盖保护：服务端会忽略 Overwrite 头，只能自己先查
        existed = self.exists(remote_path) if check_exists else False
        if existed and not overwrite:
            existing = self.stat(remote_path)
            raise WebDAVConflict(
                f"云端已存在同名文件：{remote_path}",
                detail=f"远端大小 {existing.size if existing else '?'}B，本地 {size}B；默认不覆盖",
            )

        # 网关 30 秒硬超时：超限文件提前拒绝，避免白等 30 秒再失败
        if size > self.max_bytes:
            raise WebDAVTooLarge(
                f"文件 {human_size(size)} 超过当前单文件上限 {human_size(self.max_bytes)}"
                "（该网关单请求约 30 秒超时；上限可在「设置 → 单文件上传上限」调整）"
            )

        payload = local_path.read_bytes()
        started = time.time()
        # 网关约 30 秒回 524，读超时给到 45 秒就够判定，别白等 90 秒
        put_timeout = (min(self.timeout[0], 15.0), min(self.timeout[1], 45.0))
        try:
            resp = self.requests.put(
                self.url_for(remote_path), data=payload, timeout=put_timeout
            )
        except requests.RequestException as exc:
            raise WebDAVError(
                f"上传中断（{human_size(size)} 传了 {time.time() - started:.0f} 秒）：{type(exc).__name__}",
                detail=str(exc)[:300],
            ) from exc
        elapsed = max(time.time() - started, 0.01)
        speed = size / 1024 / elapsed

        if resp.status_code == 524:
            raise WebDAVError(
                f"网关 30 秒超时（HTTP 524）：{human_size(size)} 没能在这个时限内传完。"
                f"可先用网盘官方客户端把它传到「{remote_path}」，再点一次上传 —— "
                "软件发现云端已有同大小文件会直接登记为已校验，不会重传。",
                524,
            )
        if resp.status_code not in (200, 201, 204):
            raise WebDAVError(f"上传失败：HTTP {resp.status_code}", resp.status_code, resp.text[:200])
        if progress:
            progress(size, size)

        # 上传后校验：PROPFIND 读回真实大小，0 字节说明写坏了
        if not check_size:
            return {
                "size": size,
                "elapsed": round(elapsed, 1),
                "speed_kbps": round(speed, 1),
                "verified": None,
                "existed": existed,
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
            except WebDAVError:
                note += "；且未能删除损坏副本"
            raise WebDAVError(f"上传校验失败：{note}", detail=note)

        if verify == "hash":
            try:
                local_sha = sha256_file(local_path)
                remote_sha = self.hash_remote(remote_path)
                if remote_sha != local_sha:
                    raise WebDAVError("云端哈希与本地不一致")
            except WebDAVError:
                raise
            except Exception as exc:  # noqa: BLE001
                note = f"哈希校验跳过：{exc}"

        return {
            "size": size,
            "elapsed": round(elapsed, 1),
            "speed_kbps": round(speed, 1),
            "verified": verified,
            "existed": existed,
            "note": note,
        }

    def _same_hash(self, local_path: Path, remote_path: str) -> bool:
        try:
            return sha256_file(local_path) == self.hash_remote(remote_path)
        except Exception:  # noqa: BLE001
            return False

    # ---------- 下载 ----------
    def download(self, remote_path: str, local_path: Path, progress: Callable[[int, int], None] | None = None) -> Path:
        url = self.url_for(remote_path)
        item = self.stat(remote_path)
        if item is None:
            raise WebDAVError(f"云端文件不存在：{remote_path}")
        local_path = Path(local_path)
        local_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = local_path.with_name(local_path.name + ".part")
        total = 0
        try:
            with self.requests.get(url, stream=True, timeout=self.timeout, allow_redirects=True) as resp:
                if resp.status_code != 200:
                    raise WebDAVError(f"下载失败：HTTP {resp.status_code}", resp.status_code)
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
            raise WebDAVError(f"下载中断：{type(exc).__name__}", detail=str(exc)[:200]) from exc
        except WebDAVError:
            tmp.unlink(missing_ok=True)
            raise
        if item.size and total != item.size:
            tmp.unlink(missing_ok=True)
            raise WebDAVError(f"下载不完整：{total}B / {item.size}B")
        tmp.replace(local_path)
        return local_path

    def hash_remote(self, remote_path: str) -> str:
        """下载到内存算哈希（仅用于小文件校验）。"""
        resp = self.requests.get(self.url_for(remote_path), timeout=self.timeout, allow_redirects=True)
        if resp.status_code != 200:
            raise WebDAVError(f"读取失败：HTTP {resp.status_code}", resp.status_code)
        import hashlib

        return hashlib.sha256(resp.content).hexdigest()

    # ---------- 改名/移动/删除 ----------
    def move(self, src: str, dst: str, *, overwrite: bool = False) -> bool:
        resp = self.requests.request(
            "MOVE",
            self.url_for(src),
            headers={"Destination": self.url_for(dst), "Overwrite": "T" if overwrite else "F"},
            timeout=self.timeout,
        )
        if resp.status_code in (201, 204):
            return True
        if resp.status_code in (301, 302):
            return True
        raise WebDAVError(f"移动失败：HTTP {resp.status_code}", resp.status_code, resp.text[:200])

    def delete(self, remote_path: str, retries: int = 2) -> bool:
        for attempt in range(retries + 1):
            resp = self.requests.delete(self.url_for(remote_path), timeout=self.timeout)
            if resp.status_code in (200, 204, 404):
                return True
            if resp.status_code == 423 and attempt < retries:
                time.sleep(2 * (attempt + 1))   # OneDrive 同步锁，稍后重试
                continue
            raise WebDAVError(f"删除失败：HTTP {resp.status_code}", resp.status_code, resp.text[:200])
        return False

    def recycle(self, remote_path: str) -> bool:
        """有回收站的服务优先走回收站；本网关无此能力时退回普通删除。"""
        return self.delete(remote_path)

    # ---------- 能力探测 ----------
    def probe(self, test_dir: str = "_ncm_probe", budget: float = 90.0, progress=None) -> dict:
        """实测能力清单。用于"连接测试"，不做无依据的乐观假设。

        探测在后台线程里跑（界面不会冻结），这里再收紧单步超时并给总预算：
        服务端不响应时最多耗 budget 秒就收尾，不会一路 90 秒地挂下去。
        progress 回调会逐步收到「正在做什么」，界面上能看清卡在哪一步。
        """
        deadline = time.time() + max(15.0, float(budget))
        saved_timeout = self.timeout
        self.timeout = (min(saved_timeout[0], 8.0), min(saved_timeout[1], 25.0))
        try:
            return self._probe_impl(test_dir, deadline, progress)
        finally:
            self.timeout = saved_timeout

    def _probe_impl(self, test_dir: str, deadline: float, progress=None) -> dict:
        report: dict = {
            "auth": False, "list": False, "mkdir": False, "upload": False,
            "verify_size": False, "download": False, "range": False,
            "move": False, "delete": False, "speed_kbps": None,
            "speed_kbps_big": None, "speed_kbps_used": None, "probe_bytes": 128 * 1024,
            "max_bytes": DEFAULT_MAX_BYTES, "quota_avail": None, "quota_used": None,
            "dav_header": "", "methods": "", "notes": [], "steps": [],
        }

        def step(text: str) -> None:
            report["steps"].append(text)
            if progress is not None:
                try:
                    progress(text)
                except Exception:  # noqa: BLE001
                    pass

        def expired(name: str) -> bool:
            if time.time() < deadline:
                return False
            report["notes"].append(f"探测超时：{name}之前服务端一直没有响应，已提前收尾")
            return True

        tag = f"{test_dir}-{int(time.time())}"
        probe_file = f"{tag}/probe-128k.bin"
        try:
            step("① 读根目录（PROPFIND）")
            if getattr(self, "auth_notice", ""):
                report["notes"].append(self.auth_notice)
            try:
                root = self.propfind("", "0")
                report["auth"] = True
                report["list"] = bool(root)
            except WebDAVError as exc:
                report["notes"].append(f"根目录探测失败：{exc}")
                return report

            step("② 查询服务端支持的方法（OPTIONS）")
            try:
                resp = self.requests.options(self.base_url, timeout=self.timeout)
                report["methods"] = resp.headers.get("Allow", "")
                report["dav_header"] = resp.headers.get("DAV", "")
                if report["methods"] and "PUT" not in report["methods"]:
                    report["notes"].append("OPTIONS 未声明 PUT，但实测可能仍支持（本网关声明不全）")
            except requests.RequestException:
                pass

            if expired("读取配额"):
                return report
            step("③ 读配额")
            try:
                avail, used = self.quota()
                report["quota_avail"], report["quota_used"] = avail, used
            except (WebDAVError, requests.RequestException) as exc:
                report["notes"].append(f"读配额失败：{exc}")

            if not expired("建测试目录"):
                step(f"④ 建测试目录 {tag}")
                try:
                    self.mkdir(tag)
                    report["mkdir"] = True
                except WebDAVError as exc:
                    report["notes"].append(f"建目录失败：{exc}")

            if report["mkdir"] and not expired("上传探针"):
                step("⑤ 上传 128KB 探针")
                blob = b"N" * (128 * 1024)
                started = time.time()
                try:
                    resp = self.requests.put(self.url_for(probe_file), data=blob, timeout=self.timeout)
                    if resp.status_code in (200, 201, 204):
                        report["upload"] = True
                        elapsed = max(time.time() - started, 0.01)
                        speed = len(blob) / 1024 / elapsed
                        report["speed_kbps"] = round(speed, 1)
                        report["max_bytes"] = int(speed * 1024 * 26)
                    else:
                        report["notes"].append(f"上传被拒：HTTP {resp.status_code}")
                except requests.RequestException as exc:
                    report["notes"].append(f"上传失败：{type(exc).__name__}")

            if report["upload"] and not expired("持久速率复测"):
                # 128KB 里含着 TLS 握手和首包延迟，测出来的速度偏低；
                # 再传一次 512KB 看持续吞吐，用它的数算上限才不会把上限压得太小。
                # 只在「慢但还来得及」的区间复测：太快（上限本来就充裕）或太慢（512KB 会超时）都不测。
                if report["speed_kbps"] and 24 <= report["speed_kbps"] < 200:
                    step("⑤b 复测持续速率（512KB）")
                    blob2 = b"N" * (512 * 1024)
                    started = time.time()
                    try:
                        resp = self.requests.put(
                            self.url_for(probe_file), data=blob2, timeout=self.timeout
                        )
                        if resp.status_code in (200, 201, 204):
                            elapsed = max(time.time() - started, 0.01)
                            big = len(blob2) / 1024 / elapsed
                            report["speed_kbps_big"] = round(big, 1)
                            report["probe_bytes"] = 512 * 1024
                            # 取两次里较可信的持续速率，但不让它比小包速率高出一倍以上（防抖）
                            use = min(big, report["speed_kbps"] * 2) if big else report["speed_kbps"]
                            report["speed_kbps_used"] = round(use, 1)
                            report["max_bytes"] = int(use * 1024 * 26)
                    except requests.RequestException:
                        pass

            if report["upload"] and not expired("回读校验"):
                step("⑥ 回读校验（大小 + 下载 + Range + 移动）")
                size = report.get("probe_bytes", 128 * 1024)
                item = self.stat(probe_file)
                report["verify_size"] = bool(item and item.size == size)
                try:
                    resp = self.requests.get(self.url_for(probe_file), timeout=self.timeout)
                    report["download"] = resp.status_code == 200 and len(resp.content) == size
                except requests.RequestException:
                    pass
                try:
                    resp = self.requests.get(
                        self.url_for(probe_file), headers={"Range": "bytes=0-99"}, timeout=self.timeout
                    )
                    report["range"] = resp.status_code == 206 and len(resp.content) == 100
                except requests.RequestException:
                    pass
                try:
                    self.move(probe_file, f"{tag}/probe-renamed.bin")
                    report["move"] = True
                except WebDAVError as exc:
                    report["notes"].append(f"移动失败：{exc}")

            if report["speed_kbps"] and report["speed_kbps"] < 200:
                shown = report.get("speed_kbps_used") or report["speed_kbps"]
                report["notes"].append(
                    f"实测上行 {shown:.0f} KB/s，受 30 秒网关超时限制，"
                    f"30 秒内最多传约 {human_size(report['max_bytes'])}，"
                    "超过的文件会传一半被网关掐断（524），请把上限设成这个数以下"
                )
            return report
        finally:
            # 不管中途怎么退出（含超时提前收尾），都把测试目录清掉，别在网盘里留垃圾
            if report.get("mkdir"):
                step("⑦ 清理测试目录")
                try:
                    self.delete(tag)
                    report["delete"] = True
                except (WebDAVError, requests.RequestException) as exc:
                    report["notes"].append(f"清理测试目录失败（可能已在网盘留下 {tag}）：{exc}")
            else:
                report["delete"] = True  # 目录都没建成，没什么可清
            step("完成")

