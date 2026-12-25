"""百度网盘分享下载（Cookie 会话版）。

说明：
- 百度网盘没有面向「分享链接」的官方开放下载接口；这里走网页分享页 + 转存 +
  PCS 下载的既有能力，只使用账号 Cookie（BDUSS/STOKEN），不要求开发者应用。
- 转存会在你自己的网盘里建一个临时目录，下载完就删；不会把文件永久留在网盘。
- 百度风控会变，接口失败时把服务端 errno 和原始消息带回来，不要吞掉。
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from urllib.parse import parse_qs, quote, urlparse

import requests

from ..core.logs import get_logger

logger = get_logger("novelcloud.baidu.pan")

PAN_APP_ID = "250528"
PCS_APP_ID = "778750"
PAN_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
PCS_UA = "softxm;netdisk"
DEFAULT_TIMEOUT = (10, 120)
DOWNLOAD_CHUNK = 1024 * 1024


class BaiduPanError(RuntimeError):
    """百度接口或本地下载失败，message 直接给用户看。"""

    def __init__(self, message: str, errno: int | None = None):
        super().__init__(message)
        self.errno = errno


@dataclass(frozen=True)
class ShareRef:
    token: str
    url: str
    password: str = ""


@dataclass(frozen=True)
class ShareEntry:
    path: str
    name: str
    is_dir: bool
    size: int
    fs_id: int


def parse_cookie_text(text: str) -> dict[str, str]:
    """把用户从浏览器复制的 Cookie 解析成字典。

    支持 ``BDUSS=...; STOKEN=...``、多行 ``key=value``，也允许只粘两条值。
    """
    raw = (text or "").strip()
    if not raw:
        raise ValueError("Cookie 不能为空")
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("Cookie JSON 解析失败") from exc
        if not isinstance(data, dict):
            raise ValueError("Cookie JSON 必须是对象")
        return {str(k).strip(): str(v).strip() for k, v in data.items() if str(v).strip()}

    cookies: dict[str, str] = {}
    for part in re.split(r"[;\n\r]+", raw):
        part = part.strip()
        if not part or "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"')
        if key:
            cookies[key] = value
    if not cookies:
        raise ValueError("没有解析出 Cookie，请粘成 BDUSS=...; STOKEN=... 的格式")
    return cookies


SHARE_URL_RE = re.compile(r"(?:https?://)?pan\.baidu\.com/s/1[0-9A-Za-z_\-]+", re.I)
SHARE_INIT_RE = re.compile(r"(?:https?://)?pan\.baidu\.com/share/init\?[^\s\u4e00-\u9fff]+", re.I)
PWD_INLINE_RE = re.compile(r"[?&]pwd=([0-9A-Za-z]{4})", re.I)
PWD_TEXT_RE = re.compile(r"(?:提取码|提取密码|访问码|密码)\s*[:：=]?\s*([0-9A-Za-z]{4})", re.I)


def _pick_share_text(raw: str) -> str:
    """从整段分享文案里挑出分享地址。

    用户常见的复制内容长这样：
        通过网盘分享的文件：
        链接: https://pan.baidu.com/s/1xxx?pwd=abcd 提取码: abcd
        复制这段内容后打开百度网盘手机App，操作更方便哦
    这里只取里面第一条 /s/1... 或 /share/init 地址。
    """
    match = SHARE_URL_RE.search(raw)
    if match:
        return match.group(0)
    match = SHARE_INIT_RE.search(raw)
    if match:
        return match.group(0)
    for piece in re.split(r"[\s，,；;]+", raw):
        if "pan.baidu.com" in piece:
            return piece
    return raw


def parse_share_url(url: str, password: str = "") -> ShareRef:
    """兼容 /s/1xxx、/share/init?surl=xxx、带 ?pwd= 的链接，以及整段分享文案。"""
    raw = (url or "").strip()
    if not raw:
        raise ValueError("分享链接不能为空")
    if "pan.baidu.com" not in raw:
        raise ValueError("这不像百度网盘分享链接（应包含 pan.baidu.com）")
    link = _pick_share_text(raw)
    if not link.lower().startswith("http"):
        link = "https://" + link.lstrip("/")
    parsed = urlparse(link)
    token = ""
    if parsed.path.startswith("/s/"):
        token = parsed.path[3:].strip("/")
        if token.startswith("1"):
            token = token[1:]
    elif parsed.path.startswith("/share/init"):
        token = (parse_qs(parsed.query).get("surl") or [""])[0]
        if token.startswith("1"):
            token = token[1:]
    if not token:
        raise ValueError("没有从链接里找到分享码（/s/1... 或 surl=...）")
    pwd = (password or "").strip()
    if not pwd:
        pwd = (parse_qs(parsed.query).get("pwd") or [""])[0]
    if not pwd:
        m = PWD_INLINE_RE.search(raw)
        if m:
            pwd = m.group(1)
    if not pwd:
        m = PWD_TEXT_RE.search(raw)
        if m:
            pwd = m.group(1)
    return ShareRef(token=token, url=f"https://pan.baidu.com/s/1{token}", password=pwd)


def _errno_message(errno: int, fallback: str = "") -> str:
    messages = {
        -1: "百度返回了参数错误",
        -6: "百度账号登录已失效，请重新设置 Cookie",
        -7: "没有权限访问这个文件",
        -8: "目录已存在",
        -9: "文件或目录不存在",
        -10: "网盘空间不足",
        -32: "网盘剩余空间不足，无法转存",
        2: "参数错误",
        4: "转存失败（分享可能已失效或被限制）",
        12: "文件已经存在",
        105: "分享链接已失效",
        110: "分享已过期",
        118: "没有权限访问这个分享",
        257: "百度要求图形验证码（短时间内访问分享太多）；请等几分钟再试，当前版本不做自动过验证码",
    }
    base = messages.get(errno)
    if errno == 2 and fallback:
        # 百度的 errno=2 有多种含义（目录不存在、同名文件、参数错误），
        # 服务端给的 show_msg 比本地映射准，优先用它。
        return fallback
    if base:
        return base
    return fallback or f"百度接口返回错误 errno={errno}"


class BaiduPanClient:
    """最小可用的百度网盘客户端，只依赖 requests。"""

    def __init__(self, cookies: dict[str, str], timeout=DEFAULT_TIMEOUT):
        if not cookies.get("BDUSS"):
            raise ValueError("百度 Cookie 缺少 BDUSS")
        if not cookies.get("STOKEN"):
            raise ValueError("百度 Cookie 缺少 STOKEN（分享转存需要）")
        self.session = requests.Session()
        self.session.cookies.update(cookies)
        self.timeout = timeout
        self._bdstoken = ""
        self._share_info: dict = {}
        self._share_meta: dict = {}
        self._my_uk: int = 0

    # ---------- 基础请求 ----------
    def _request(self, method: str, url: str, *, params=None, data=None, headers=None, **kwargs):
        # 百度部分节点会声明 gzip 但响应体并不是 gzip，requests 自动解压会直接抛
        # ContentDecodingError；明确要求 identity，避免分享页还没解析就先失败。
        hdrs = {"User-Agent": PAN_UA, "Accept-Encoding": "identity"}
        if headers:
            hdrs.update(headers)
        if params is not None:
            params = dict(params)
            params.setdefault("app_id", PCS_APP_ID if "pcs.baidu.com" in url else PAN_APP_ID)
        try:
            resp = self.session.request(
                method, url, params=params, data=data, headers=hdrs,
                timeout=kwargs.pop("timeout", self.timeout), **kwargs,
            )
        except requests.RequestException as exc:
            raise BaiduPanError(f"连接百度失败：{exc}") from exc
        return resp

    @staticmethod
    def _json(resp: requests.Response) -> dict:
        try:
            data = resp.json()
        except ValueError as exc:
            snippet = (resp.text or "")[:200].replace("\n", " ")
            raise BaiduPanError(f"百度返回的不是 JSON（HTTP {resp.status_code}）：{snippet}") from exc
        if not isinstance(data, dict):
            raise BaiduPanError("百度返回格式异常")
        return data

    @staticmethod
    def _check(data: dict) -> dict:
        errno = data.get("errno", 0)
        if errno not in (0, "0", None):
            try:
                code = int(errno)
            except (TypeError, ValueError):
                code = None
            raise BaiduPanError(_errno_message(code, str(
                data.get("show_msg") or data.get("error") or data.get("errmsg") or ""
            )), code)
        info = data.get("info")
        if isinstance(info, list) and info and isinstance(info[0], dict):
            sub = info[0].get("errno")
            if sub not in (0, "0", None):
                try:
                    code = int(sub)
                except (TypeError, ValueError):
                    code = None
                raise BaiduPanError(_errno_message(code, str(info[0].get("errmsg") or "")), code)
        return data

    def verify_login(self) -> None:
        """确认 Cookie 还有效；失效时给明确提示，不要等到下载才报 403。"""
        resp = self._request("GET", "https://pan.baidu.com/disk/home", timeout=(10, 30))
        if resp.status_code >= 400 or "passport.baidu.com" in resp.url or "/login" in resp.url:
            raise BaiduPanError("百度账号 Cookie 已失效，请重新复制 BDUSS / STOKEN")
        if "bdstoken" not in (resp.text or ""):
            # 首页有时是精简页，继续尝试分享接口时还会再校验
            return

    def bdstoken(self) -> str:
        if self._bdstoken:
            return self._bdstoken
        try:
            resp = self._request(
                "GET", "https://pan.baidu.com/api/gettemplatevariable",
                params={"fields": '["bdstoken"]'}, timeout=(10, 30),
            )
            data = self._json(resp)
            result = data.get("result") or {}
            token = result.get("bdstoken") or data.get("bdstoken") or ""
            if token:
                self._bdstoken = str(token)
                return self._bdstoken
        except Exception:
            pass
        resp = self._request("GET", "https://pan.baidu.com/disk/home", timeout=(10, 30))
        m = re.search(r'bdstoken[\'":\s]+([0-9a-f]{32})', resp.text or "")
        if m:
            self._bdstoken = m.group(1)
        return self._bdstoken

    def my_uk(self) -> int:
        """当前 Cookie 对应账号的 uk；用来判断分享是不是「自己的分享」。"""
        if self._my_uk:
            return self._my_uk
        try:
            resp = self._request(
                "GET", "https://pan.baidu.com/api/gettemplatevariable",
                params={"fields": '["uk"]'}, timeout=(10, 30),
            )
            data = self._json(resp)
            result = data.get("result") or {}
            self._my_uk = int(result.get("uk") or data.get("uk") or 0)
        except Exception:  # noqa: BLE001
            self._my_uk = 0
        return self._my_uk

    # ---------- 分享页 ----------
    def verify_share(self, ref: ShareRef) -> None:
        if not ref.password:
            return
        init_url = f"https://pan.baidu.com/share/init?surl={ref.token}"
        resp = self._request(
            "POST", "https://pan.baidu.com/share/verify",
            params={
                "surl": ref.token, "t": str(int(time.time() * 1000)),
                "channel": "chunlei", "web": "1", "bdstoken": "null", "clienttype": "0",
            },
            data={"pwd": ref.password, "vcode": "", "vcode_str": ""},
            headers={"Referer": init_url, "X-Requested-With": "XMLHttpRequest"},
            timeout=(10, 30),
        )
        data = self._json(resp)
        if data.get("errno") not in (0, "0", None):
            try:
                code = int(data.get("errno"))
            except (TypeError, ValueError):
                code = None
            raise BaiduPanError(_errno_message(code, str(data.get("error") or "")), code)
        self.session.cookies.update(resp.cookies.get_dict())

    @staticmethod
    def _extract_share_ids(html: str) -> dict:
        """新版分享页可能只给 window.yunData={...}，不带 yunData.setData。

        这里只抽取转存必需的两个 id；文件列表统一走 share/list 接口，
        不要依赖页面里是否还带 file_list。
        """
        info: dict[str, str] = {}
        patterns = {
            "share_uk": r"share_uk\s*[:=]\s*[\"']?([0-9]+)",
            "shareid": r"shareid\s*[:=]\s*[\"']?([0-9]+)",
            "bdstoken": r"bdstoken\s*[:=]\s*[\"']([0-9a-zA-Z]+)",
        }
        for key, pattern in patterns.items():
            m = re.search(pattern, html)
            if m:
                info[key] = m.group(1)
        if info.get("share_uk") and info.get("shareid"):
            return info
        return {}

    @staticmethod
    def _parse_locals_data(html: str) -> dict | None:
        """2026 版分享页把整包数据放在 <script id="locals-data"> 的 JSON 里。

        典型结构：<script id="locals-data" type="application/json">
        {"share_uk":..., "shareid":..., "file_list":[...]} </script>
        """
        m = re.search(
            r'<script[^>]*\bid=["\']locals-data["\'][^>]*>(.*?)</script>',
            html, re.S | re.I,
        )
        if not m:
            return None
        try:
            data = json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    @staticmethod
    def _parse_yun_data(html: str) -> dict | None:
        """新版分享页是 ``window.yunData = { ... };``，里面是标准 JSON。

        旧版是 ``yunData.setData(...)`` / ``locals.mset(...)``。先从 yunData
        的完整 JSON 里拿 file_list，拿不到再用 shareid/share_uk 走接口。
        """
        pos = 0
        decoder = json.JSONDecoder()
        while True:
            idx = html.find("yunData", pos)
            if idx < 0:
                return None
            brace = html.find("{", idx, idx + 200)
            if brace < 0:
                return None
            try:
                obj, _ = decoder.raw_decode(html[brace:])
            except json.JSONDecodeError:
                pos = idx + 1
                continue
            if isinstance(obj, dict):
                return obj
            pos = idx + 1

    def share_info(self, ref: ShareRef) -> dict:
        if self._share_info:
            return self._share_info
        self.verify_share(ref)
        resp = self._request("GET", ref.url, timeout=(10, 45))
        if "passport.baidu.com" in resp.url or "/login" in resp.url:
            raise BaiduPanError("百度账号 Cookie 已失效，请重新复制 BDUSS / STOKEN")
        html = resp.text or ""
        info: dict | None = self._parse_locals_data(html)
        if info is None:
            info = self._parse_yun_data(html)
        if info is None:
            m = re.search(r"(?:yunData\.setData|locals\.mset)\((.+?)\);", html)
            if m:
                try:
                    parsed = json.loads(m.group(1))
                except json.JSONDecodeError:
                    parsed = None
                if isinstance(parsed, dict):
                    info = parsed
        if info is None:
            # 页面没有完整对象时，至少抽 shareid/share_uk 走 share/list。
            ids = self._extract_share_ids(html)
            if ids:
                info = ids
        if info is not None:
            # 老页面把文件列表放在 locals.mset，新页面可能没有；缺 id 时从
            # yunData 里补，后面 share_entries 会走 share/list 根目录接口。
            for key, value in self._extract_share_ids(html).items():
                if not info.get(key):
                    info[key] = value
            self._share_info = info
            self.session.cookies.update(resp.cookies.get_dict())
            return info
        if "请输入提取码" in html or "提取码" in html:
            raise BaiduPanError("这个分享需要提取码，或者提取码不对")
        if "分享已过期" in html or "链接错误" in html or "不存在" in html:
            raise BaiduPanError("分享链接已失效或不存在")
        raise BaiduPanError("百度分享页里没解析出文件列表（页面结构可能变了）")

    def share_meta(self, ref: ShareRef) -> tuple[int, int, str]:
        info = self.share_info(ref)
        try:
            uk = int(info.get("share_uk") or info.get("uk") or 0)
        except (TypeError, ValueError):
            uk = 0
        try:
            shareid = int(info.get("shareid") or 0)
        except (TypeError, ValueError):
            shareid = 0
        if not uk or not shareid:
            raise BaiduPanError("分享页缺少 uk/shareid，无法转存")
        return uk, shareid, str(info.get("bdstoken") or "")

    @staticmethod
    def _normalize_entry(raw: dict) -> ShareEntry:
        name = str(raw.get("server_filename") or raw.get("name") or "").strip()
        path = str(raw.get("path") or ("/" + name)).strip()
        is_dir = bool(raw.get("isdir"))
        try:
            size = int(raw.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        try:
            fs_id = int(raw.get("fs_id") or 0)
        except (TypeError, ValueError):
            fs_id = 0
        return ShareEntry(path=path, name=name or path.rsplit("/", 1)[-1], is_dir=is_dir, size=size, fs_id=fs_id)

    def share_entries(self, ref: ShareRef) -> list[ShareEntry]:
        """分享根目录条目（文件夹只返回目录本身，不递归）。"""
        info = self.share_info(ref)
        raw_list = info.get("file_list")
        if isinstance(raw_list, dict):
            raw_list = raw_list.get("list") or []
        if not isinstance(raw_list, list):
            raw_list = []
        if not raw_list:
            # 新版分享页只给 shareid/share_uk，不给 file_list：直接走 share/list
            # 根目录接口。接口报错要原样抛出，不要伪装成“分享里没有文件”。
            return self._list_share_dir(ref, "/")
        return [self._normalize_entry(item) for item in raw_list if isinstance(item, dict)]

    def _list_share_dir(self, ref: ShareRef, path: str, page: int = 1, size: int = 100) -> list[ShareEntry]:
        uk, shareid, _ = self.share_meta(ref)
        resp = self._request(
            "GET", "https://pan.baidu.com/share/list",
            params={
                "uk": str(uk), "shareid": str(shareid), "dir": path,
                "page": str(page), "num": str(size), "desc": "1", "order": "other",
                "bdstoken": "null", "channel": "chunlei", "clienttype": "0",
                "web": "1", "showempty": "0",
            },
            headers={"Referer": ref.url},
            timeout=(10, 60),
        )
        data = self._check(self._json(resp))
        items = data.get("list") or []
        if not isinstance(items, list):
            return []
        return [self._normalize_entry(item) for item in items if isinstance(item, dict)]

    def all_share_entries(self, ref: ShareRef) -> list[ShareEntry]:
        """递归展开分享里的所有条目（含目录本身，便于转存）。"""
        root = self.share_entries(ref)
        result: list[ShareEntry] = []
        for entry in root:
            result.append(entry)
            if entry.is_dir:
                result.extend(self._walk_share_dir(ref, entry.path))
        return result

    def _walk_share_dir(self, ref: ShareRef, path: str) -> list[ShareEntry]:
        out: list[ShareEntry] = []
        page = 1
        while True:
            batch = self._list_share_dir(ref, path, page=page, size=100)
            if not batch:
                break
            for entry in batch:
                out.append(entry)
                if entry.is_dir:
                    out.extend(self._walk_share_dir(ref, entry.path))
            if len(batch) < 100:
                break
            page += 1
        return out

    # ---------- 自己的网盘 ----------
    def _mkdir_web(self, remote_path: str) -> None:
        """用网页端同款建目录接口。

        PCS 的 mkdir 带第三方 app_id 时，某些账号会把目录建在应用命名空间，
        网页转存按根目录路径找不到，表现为 errno=2「目标目录不存在」。
        先用网页接口在真正的网盘根下建目录，再让 PCS 兜底。
        """
        token = self.bdstoken()
        if not token:
            raise BaiduPanError("拿不到百度 bdstoken，无法建临时目录")
        resp = self._request(
            "POST", "https://pan.baidu.com/api/create",
            params={
                "a": "commit", "bdstoken": token, "channel": "chunlei",
                "web": "1", "clienttype": "0",
            },
            data={"path": remote_path, "isdir": "1", "block_list": "[]", "size": "0"},
            headers={
                "Referer": "https://pan.baidu.com/disk/main",
                "Origin": "https://pan.baidu.com",
                "X-Requested-With": "XMLHttpRequest",
            },
            timeout=(10, 30),
        )
        data = self._json(resp)
        code = data.get("errno")
        if code in (0, "0", None, -8, "-8"):
            return
        try:
            code = int(code)
        except (TypeError, ValueError):
            code = None
        raise BaiduPanError(_errno_message(code, str(data.get("error") or "")), code)

    def mkdir(self, remote_path: str) -> None:
        if not remote_path.startswith("/"):
            raise ValueError("网盘目录必须是绝对路径")
        try:
            self._mkdir_web(remote_path)
            return
        except BaiduPanError:
            pass
        # 老账号/网页接口变动时退回 PCS。
        resp = self._request(
            "GET", "https://pcs.baidu.com/rest/2.0/pcs/file",
            params={"method": "mkdir", "path": remote_path}, timeout=(10, 30),
        )
        data = self._json(resp)
        if data.get("errno") in (0, "0", None, -8, "-8"):
            return
        try:
            code = int(data.get("errno"))
        except (TypeError, ValueError):
            code = None
        raise BaiduPanError(_errno_message(code, str(data.get("error") or "")), code)

    def list_dir(self, remote_path: str) -> list[ShareEntry]:
        resp = self._request(
            "GET", "https://pcs.baidu.com/rest/2.0/pcs/file",
            params={
                "method": "list", "by": "name", "limit": "0-2147483647",
                "order": "asc", "path": remote_path,
            },
            timeout=(10, 60),
        )
        data = self._check(self._json(resp))
        items = data.get("list") or []
        if not isinstance(items, list):
            return []
        return [self._normalize_entry(item) for item in items if isinstance(item, dict)]

    def _list_web(self, remote_path: str) -> list[ShareEntry]:
        """网页端目录列表。

        PCS 的 list 在部分账号上只认应用命名空间，看不到网页端刚建的目录；
        用网页 api/list 判断目录是否真的可见，避免转存到不存在的路径。
        """
        token = self.bdstoken()
        resp = self._request(
            "GET", "https://pan.baidu.com/api/list",
            params={
                "dir": remote_path, "order": "name", "by": "name",
                "num": "1000", "page": "1", "channel": "chunlei",
                "web": "1", "app_id": PAN_APP_ID, "clienttype": "0",
                "bdstoken": token,
            },
            headers={"Referer": "https://pan.baidu.com/disk/home"},
            timeout=(10, 60),
        )
        data = self._check(self._json(resp))
        items = data.get("list") or []
        if not isinstance(items, list):
            return []
        return [self._normalize_entry(item) for item in items if isinstance(item, dict)]

    def _search_web(self, key: str) -> list[ShareEntry]:
        """按文件名在网盘里搜索，用来找分享转存后落在其他目录的文件。"""
        token = self.bdstoken()
        resp = self._request(
            "GET", "https://pan.baidu.com/api/search",
            params={
                "key": key, "dir": "/", "recursion": "1", "page": "1",
                "num": "100", "channel": "chunlei", "web": "1",
                "app_id": PAN_APP_ID, "clienttype": "0", "bdstoken": token,
            },
            headers={"Referer": "https://pan.baidu.com/disk/home"},
            timeout=(10, 60),
        )
        data = self._check(self._json(resp))
        items = data.get("list") or []
        if not isinstance(items, list):
            return []
        return [self._normalize_entry(item) for item in items if isinstance(item, dict)]

    def _all_web_entries(self, remote_path: str) -> list[ShareEntry]:
        out: list[ShareEntry] = []
        for entry in self._list_web(remote_path):
            out.append(entry)
            if entry.is_dir:
                out.extend(self._all_web_entries(entry.path))
        return out

    def all_dir_entries(self, remote_path: str) -> list[ShareEntry]:
        out: list[ShareEntry] = []
        for entry in self.list_dir(remote_path):
            out.append(entry)
            if entry.is_dir:
                out.extend(self.all_dir_entries(entry.path))
        return out

    def remove(self, remote_paths: Iterable[str]) -> None:
        paths = [p for p in remote_paths if p]
        if not paths:
            return
        # PCS delete 在实测账号上可用（list 不可用但 delete 可以）；网页
        # filemanager 的删除接口对新版目录会返回 errno=132，只作兜底。
        try:
            resp = self._request(
                "POST", "https://pcs.baidu.com/rest/2.0/pcs/file",
                params={"method": "delete"},
                data={"param": json.dumps({"list": [{"path": p} for p in paths]}, ensure_ascii=False)},
                timeout=(10, 30),
            )
            if resp.status_code < 400:
                return
        except Exception as exc:  # noqa: BLE001
            logger.info("pcs delete failed, try web: %s", exc)
        try:
            self._delete_web(paths)
        except Exception as exc:  # noqa: BLE001
            # 清理失败不影响本地入库，不要把整个任务带失败
            logger.info("web delete fallback failed: %s", exc)

    def _delete_web(self, remote_paths: Iterable[str]) -> None:
        paths = [p for p in remote_paths if p]
        if not paths:
            return
        # 百度网页端删目录要求 filelist 里带 isdir=1，删文件是 isdir=0；
        # 不清楚类型时两种都试，别让一个空临时目录卡在网盘里删不掉。
        variants: list[list[dict]] = [
            [{"path": p, "isdir": 1} for p in paths],
            [{"path": p, "isdir": 0} for p in paths],
            [{"path": p} for p in paths],
        ]
        errors = []
        for index, payload in enumerate(variants, 1):
            resp = self._request(
                "POST", "https://pan.baidu.com/api/filemanager",
                params={
                    "opera": "delete", "async": "0", "onnest": "fail",
                    "channel": "chunlei", "web": "1", "bdstoken": self.bdstoken(),
                    "clienttype": "0", "app_id": PAN_APP_ID,
                },
                data={"filelist": json.dumps(payload, ensure_ascii=False)},
                headers={"Referer": "https://pan.baidu.com/disk/home",
                         "X-Requested-With": "XMLHttpRequest"},
                timeout=(10, 60),
            )
            data = self._json(resp)
            errno = data.get("errno")
            logger.info("web delete variant=%s errno=%s body=%s", index, errno,
                        (resp.text or "")[:200])
            if errno in (0, "0", None):
                return
            try:
                code = int(errno)
            except (TypeError, ValueError):
                code = None
            errors.append(_errno_message(code, str(data.get("errmsg") or data.get("error") or "")))
        raise BaiduPanError("删除网盘临时目录失败：" + "；".join(errors))

    def transfer(
        self, ref: ShareRef, fs_ids: list[int], remote_dir: str,
        file_paths: list[str] | None = None,
    ) -> dict:
        uk, shareid, share_token = self.share_meta(ref)
        # 分享页里的 bdstoken 可能是匿名页/旧会话留下的；优先用当前 Cookie
        # 重新取一次，失败再退回分享页值。转存是写操作，token 必须和 Cookie 同源。
        token = self.bdstoken() or share_token
        if not token:
            raise BaiduPanError("拿不到百度 bdstoken，无法转存（Cookie 可能不完整）")
        headers = {
            "Referer": ref.url, "Origin": "https://pan.baidu.com",
            "X-Requested-With": "XMLHttpRequest",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        }
        base_params = {
            "shareid": str(shareid), "from": str(uk), "bdstoken": token,
            "channel": "chunlei", "clienttype": "0", "web": "1",
            "app_id": PAN_APP_ID,
        }
        # 网页端的 filelist 是「分享里的文件路径」，不是 fs_id；客户端接口
        # 才用 fsidlist。之前把 fs_id 塞进 filelist 会稳定报「参数错误」。
        variants = []
        paths = [str(p) for p in (file_paths or []) if p]
        if paths:
            variants.append((
                {"ondup": "newcopy", "async": "1"},
                {"filelist": json.dumps(paths, ensure_ascii=False), "path": remote_dir},
            ))
        variants.append((
            {},
            {"fsidlist": json.dumps(fs_ids), "path": remote_dir},
        ))
        if paths:
            # 某些节点把 path 当文件路径而不是目录，末尾带 / 再试一次。
            variants.append((
                {"ondup": "newcopy", "async": "1"},
                {"filelist": json.dumps(paths, ensure_ascii=False),
                 "path": remote_dir.rstrip("/") + "/"},
            ))
            # 最后兜底：网页和客户端字段一起带，兼容会忽略未知字段的节点。
            variants.append((
                {"ondup": "newcopy", "async": "1"},
                {"filelist": json.dumps(paths, ensure_ascii=False),
                 "fsidlist": json.dumps(fs_ids), "path": remote_dir},
            ))
        errors: list[str] = []
        seen_exists = False
        logger.info(
            "transfer shareid=%s from=%s dir=%s paths=%s ids=%s variants=%s",
            shareid, uk, remote_dir, paths, fs_ids, len(variants),
        )
        for index, (extra, data) in enumerate(variants):
            params = {**base_params, **extra}
            resp = self._request(
                "POST", "https://pan.baidu.com/share/transfer",
                params=params, data=data, headers=headers, timeout=(10, 60),
            )
            logger.info(
                "transfer variant=%s status=%s body=%s",
                index + 1, getattr(resp, "status_code", ""),
                (getattr(resp, "text", "") or "")[:300],
            )
            try:
                result = self._check(self._json(resp))
                logger.info("transfer ok variant=%s dir=%s result=%s", index + 1, remote_dir, result)
                return result
            except BaiduPanError as exc:
                errors.append(f"第{index + 1}种参数：{exc}")
                logger.warning("transfer variant %s failed: %s", index + 1, exc)
                if exc.errno == 2 and "文件已存在" in str(exc):
                    seen_exists = True
                    # 百度对同名文件默认不覆盖。先确认目标目录里是不是真的
                    # 已经有这个文件：有就直接复用；目录还是空的，说明 path
                    # 被当成了文件名（和目录同名），换带斜杠的 path 再试。
                    if remote_dir and remote_dir != "/":
                        try:
                            entries = self._list_web(remote_dir)
                        except BaiduPanError:
                            entries = []
                        name = (paths[0] if paths else "").rsplit("/", 1)[-1]
                        if not any(e.name == name for e in entries):
                            logger.info(
                                "transfer says exists but dir empty, retry with slash dir=%s",
                                remote_dir,
                            )
                            continue
                    name = (paths[0] if paths else "").rsplit("/", 1)[-1]
                    if name:
                        base = remote_dir.rstrip("/")
                        path = f"{base}/{name}" if base else f"/{name}"
                        logger.info("transfer treat exists as ok path=%s", path)
                        return {"errno": 0, "info": [{"path": path}]}
                # token/目录非法等硬错误换字段也没用，直接抛。
                elif exc.errno not in (2, -7):
                    raise
        if seen_exists and paths:
            # 所有参数都报「文件已存在」但目标目录是空的：可能是自己的分享，
            # 或文件落在别的目录。交给下载阶段按原文件路径/根目录核对复用。
            name = paths[0].rsplit("/", 1)[-1]
            base = remote_dir.rstrip("/")
            path = f"{base}/{name}" if base else f"/{name}"
            logger.info("transfer exists; hand over to reuse check path=%s", path)
            return {"errno": 0, "info": [{"path": path}]}
        raise BaiduPanError("转存失败（网页 filelist 与客户端 fsidlist 都试过）：" + "；".join(errors))

    def download_link(self, remote_path: str) -> str:
        """PCS 直链（带 Cookie 下载），不依赖 uid/sign 接口。"""
        params = {
            "method": "download", "app_id": PCS_APP_ID, "path": remote_path,
            "ver": "2.0", "clienttype": "1",
        }
        return "https://c.pcs.baidu.com/rest/2.0/pcs/file?" + "&".join(
            f"{k}={quote(str(v), safe='')}" for k, v in params.items()
        )

    def download_file(
        self,
        remote_path: str,
        local_path: Path,
        expected_size: int = 0,
        progress=None,
        checkpoint=None,
    ) -> Path:
        """流式下载，支持断点续传；每 1MB 检查一次取消。"""
        local_path.parent.mkdir(parents=True, exist_ok=True)
        existing = local_path.stat().st_size if local_path.exists() else 0
        headers = {"User-Agent": PCS_UA}
        if existing:
            headers["Range"] = f"bytes={existing}-"
        resp = self.session.get(
            self.download_link(remote_path), headers=headers, stream=True,
            timeout=self.timeout, allow_redirects=True,
        )
        if resp.status_code == 416:
            if expected_size and existing == expected_size:
                return local_path
            raise BaiduPanError("断点续传位置超出文件大小，请重试")
        if resp.status_code == 403:
            raise BaiduPanError("百度拒绝下载（403）：Cookie 可能已失效，或账号没有下载权限")
        if resp.status_code >= 400:
            raise BaiduPanError(f"百度下载失败（HTTP {resp.status_code}）")
        append = bool(existing and resp.status_code == 206)
        base = existing if append else 0
        try:
            total = int(resp.headers.get("Content-Length") or 0) + base
        except (TypeError, ValueError):
            total = expected_size or 0
        if expected_size and not total:
            total = expected_size
        done = base
        mode = "ab" if append else "wb"
        with open(local_path, mode) as fh:
            for chunk in resp.iter_content(chunk_size=DOWNLOAD_CHUNK):
                if not chunk:
                    continue
                if checkpoint:
                    checkpoint()
                fh.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total, local_path.name)
        if expected_size and local_path.stat().st_size < expected_size:
            raise BaiduPanError(
                f"下载不完整：{local_path.name} 只拿到 {local_path.stat().st_size}/{expected_size} 字节"
            )
        return local_path

    # ---------- 整体流程 ----------
    def download_share(
        self,
        share_url: str,
        password: str,
        dest_dir: Path,
        progress=None,
        checkpoint=None,
        cleanup: bool = True,
    ) -> list[Path]:
        ref = parse_share_url(share_url, password)
        self.verify_login()
        # 先读分享页，确认链接/提取码有效，并拿到目录结构
        entries = self.all_share_entries(ref)
        roots = self.share_entries(ref)
        if not entries or not roots:
            raise BaiduPanError("这个分享里没有可下载的文件")

        # 自己发起的分享：百度不会把同账号文件「转存」到自己的另一个目录，
        # 要么报 errno=2「文件已存在」，要么返回成功但目标目录始终是空的。
        # 这种情况跳过转存，直接在网盘里按文件名+大小定位原文件再下载。
        share_uk, _shareid, _token = self.share_meta(ref)
        if share_uk and share_uk == self.my_uk():
            logger.info(
                "download_share self-share uk=%s roots=%s",
                share_uk, [r.name for r in roots],
            )
            return self._download_own_share(roots, entries, dest_dir, progress, checkpoint)

        stamp = time.strftime("%Y%m%d_%H%M%S")
        remote_dir = f"/novelcloud_baidu_{stamp}"
        logger.info("download_share start roots=%s remote_dir=%s", [r.name for r in roots], remote_dir)
        self.mkdir(remote_dir)
        target_dir = remote_dir
        # PCS 的 mkdir 在部分账号下只对 PCS 命名空间可见，网页转存会报
        # errno=2「目标目录不存在」。目录确实看不到时直接转存到根目录，
        # 再用转存响应里的真实 path 下载和清理，避免在根目录猜文件名。
        try:
            self._list_web(remote_dir)
        except BaiduPanError as exc:
            if exc.errno in (-9, 2):
                target_dir = "/"
            else:
                raise
        local_files: list[Path] = []
        cleanup_paths: set[str] = set()
        try:
            for root in roots:
                if not root.fs_id:
                    raise BaiduPanError(f"分享条目缺少 fs_id：{root.name}")
                try:
                    result = self.transfer(
                        ref, [root.fs_id], target_dir,
                        file_paths=[self._share_path(root)],
                    )
                except BaiduPanError as exc:
                    if exc.errno == 2 and target_dir != "/":
                        target_dir = "/"
                        result = self.transfer(
                            ref, [root.fs_id], target_dir,
                            file_paths=[self._share_path(root)],
                        )
                    else:
                        raise
                cleanup_paths.update(self._transfer_paths(result, target_dir, root))
                logger.info("transfer paths=%s target_dir=%s", cleanup_paths, target_dir)

            # 转存有时不是瞬时完成，等目录出现文件
            remote_entries: list[ShareEntry] = []
            if target_dir != "/":
                for _ in range(8):
                    try:
                        remote_entries = self._all_web_entries(remote_dir)
                    except BaiduPanError:
                        remote_entries = []
                    logger.info(
                        "target dir %s entries=%s", remote_dir,
                        [(e.name, e.size) for e in remote_entries],
                    )
                    if remote_entries:
                        break
                    time.sleep(1)
            for path in cleanup_paths:
                # 转存到根目录时，响应里才会给出实际落盘路径（同名时可能带副本后缀）；
                # 临时目录场景已经在上面 all_dir_entries 里收过，避免重复下载。
                if target_dir == "/":
                    remote_entries.extend(self._entries_at_path(path))
            if not remote_entries:
                # 百度对同名文件返回 errno=2「文件已存在」，但有时 path 参数没
                # 生效，文件其实落在根目录；按原始文件名和大小核对一次，确认
                # 是同一个分享文件再复用，避免误抓用户根目录里的同名文件。
                for root in roots:
                    for entry in self._entries_at_path("/" + root.name.lstrip("/")):
                        if not entry.is_dir and entry.size == root.size:
                            remote_entries.append(entry)
                            logger.info("reuse existing root file=%s size=%s", entry.path, entry.size)
            if not remote_entries and roots:
                # 自己的分享转存到自己账号时，百度会直接报「文件已存在」，
                # 但目标目录里什么都没有。分享页的 parent_path 指向
                # /sharelink{uk}-{fs_id}，先确认这个原文件在当前账号可见，
                # 能看见就直接下载，不再依赖转存。
                uk, _, _ = self.share_meta(ref)
                for root in roots:
                    path = f"/sharelink{uk}-{root.fs_id}/{root.name}"
                    for entry in self._entries_at_path(path):
                        if not entry.is_dir and entry.size == root.size:
                            remote_entries.append(entry)
                            logger.info("reuse self-share file=%s size=%s", entry.path, entry.size)
            if not remote_entries and roots:
                # 还找不到就按文件名搜一次，核对大小，防止目录列表分页漏掉。
                for root in roots:
                    try:
                        found = self._search_web(root.name)
                    except BaiduPanError as exc:
                        logger.info("search fallback failed: %s", exc)
                        found = []
                    for entry in found:
                        if not entry.is_dir and entry.name == root.name and entry.size == root.size:
                            remote_entries.append(entry)
                            logger.info("reuse searched file=%s size=%s", entry.path, entry.size)
            files = [e for e in remote_entries if not e.is_dir]
            logger.info("download_share files=%s", [(e.name, e.size) for e in files])
            if not files:
                # 兜底：转存没落盘（自有分享，或百度拦了转存）时，直接在网盘里
                # 按文件名+大小定位原文件，用 PCS 直链下载。
                try:
                    plan = self._locate_share_in_disk(roots, entries)
                except BaiduPanError as exc:
                    logger.info("locate in disk failed: %s", exc)
                    plan = None
                if plan:
                    logger.info(
                        "download_share fallback in-disk plan=%s",
                        [(s, len(i)) for s, i in plan],
                    )
                    return self._download_plan(plan, dest_dir, progress, checkpoint)
                raise BaiduPanError(
                    "转存后临时目录里没有文件，这个分享的内容也没能在你网盘里定位到"
                    "（可能分享被限制，或网盘空间不足）"
                )

            dest_dir.mkdir(parents=True, exist_ok=True)
            total_files = len(files)
            for index, entry in enumerate(files, 1):
                rel = entry.path[len(remote_dir):].lstrip("/") if entry.path.startswith(remote_dir) else entry.name
                rel = _safe_relative(rel)
                target = dest_dir / rel
                label = f"[{index}/{total_files}] {entry.name}"
                self.download_file(
                    entry.path, target, expected_size=entry.size,
                    progress=(lambda d, t, n, _label=label: progress(d, t, _label)) if progress else None,
                    checkpoint=checkpoint,
                )
                local_files.append(target)
        finally:
            if cleanup:
                if cleanup_paths:
                    self.remove(sorted(cleanup_paths))
                if target_dir != "/":
                    self.remove([remote_dir])
        return local_files

    # ---------- 自有分享 / 网盘内定位 ----------
    @staticmethod
    def _rel_in_root(entry_path: str, root: ShareEntry) -> str:
        """分享条目相对根目录的路径；不属于这个根目录时返回空串。"""
        marker = f"/{root.name}/"
        idx = entry_path.find(marker)
        if idx >= 0:
            return entry_path[idx + len(marker):]
        return ""

    def _locate_share_in_disk(
        self, roots: list[ShareEntry], entries: list[ShareEntry],
    ) -> list[tuple[str, list[tuple[str, ShareEntry]]]]:
        """在用户自己的网盘里定位分享内容。

        按「文件名 + 字节数」核对，返回 [(根名, [(相对路径, 真实条目)])]。
        网盘里同一份内容可能改了目录位置，所以先搜目录名再逐文件比对；
        一个都对不上就报错，不去猜、也不下载别人的同名文件。
        """
        plan: list[tuple[str, list[tuple[str, ShareEntry]]]] = []
        for root in roots:
            if root.is_dir:
                kids: list[tuple[str, ShareEntry]] = []
                for e in entries:
                    if e.is_dir or not e.path.startswith("/sharelink"):
                        continue
                    rel = self._rel_in_root(e.path, root)
                    if rel:
                        kids.append((rel, e))
                if not kids:
                    continue
                best: list[tuple[str, ShareEntry]] | None = None
                for cand in self._search_web(root.name):
                    if not cand.is_dir or cand.name != root.name:
                        continue
                    try:
                        real = self._all_web_entries(cand.path)
                    except BaiduPanError:
                        continue
                    index: dict[tuple[str, int], ShareEntry] = {}
                    for x in real:
                        if x.is_dir:
                            continue
                        index.setdefault((x.name, int(x.size or 0)), x)
                    hits = [
                        (rel, index[(f.name, int(f.size or 0))])
                        for rel, f in kids if (f.name, int(f.size or 0)) in index
                    ]
                    if not hits:
                        continue
                    if len(hits) == len(kids):
                        best = hits
                        break
                    if best is None or len(hits) > len(best):
                        best = hits
                if best:
                    logger.info("locate dir %s files=%s/%s", root.name, len(best), len(kids))
                    plan.append((root.name, best))
                else:
                    raise BaiduPanError(
                        f"这是你自己的分享，但没能在网盘里定位到「{root.name}」"
                        "（可能已经改名或挪了位置）"
                    )
            else:
                hits = [
                    e for e in self._search_web(root.name)
                    if not e.is_dir and e.name == root.name
                    and int(e.size or 0) == int(root.size or 0)
                ]
                if not hits:
                    raise BaiduPanError(
                        f"这是你自己的分享，但没能在网盘里定位到「{root.name}」"
                        "（可能已经改名或挪了位置）"
                    )
                plan.append(("", [(root.name, hits[0])]))
        return plan

    def _download_plan(
        self,
        plan: list[tuple[str, list[tuple[str, ShareEntry]]]],
        dest_dir: Path,
        progress=None,
        checkpoint=None,
    ) -> list[Path]:
        dest_dir.mkdir(parents=True, exist_ok=True)
        jobs: list[tuple[Path, ShareEntry]] = []
        for sub, items in plan:
            for rel, entry in items:
                target = dest_dir / sub / rel if sub else dest_dir / rel
                jobs.append((target, entry))
        total = len(jobs)
        logger.info("download plan total=%s dest=%s", total, dest_dir)
        out: list[Path] = []
        for index, (target, entry) in enumerate(jobs, 1):
            label = f"[{index}/{total}] {entry.name}"
            self.download_file(
                entry.path, target, expected_size=int(entry.size or 0),
                progress=(lambda d, t, n, _l=label: progress(d, t, _l)) if progress else None,
                checkpoint=checkpoint,
            )
            out.append(target)
        return out

    def _download_own_share(
        self,
        roots: list[ShareEntry],
        entries: list[ShareEntry],
        dest_dir: Path,
        progress=None,
        checkpoint=None,
    ) -> list[Path]:
        plan = self._locate_share_in_disk(roots, entries)
        return self._download_plan(plan, dest_dir, progress, checkpoint)

    @staticmethod
    def _share_path(entry: ShareEntry) -> str:
        """分享根目录条目在分享里的绝对路径。

        2026 版分享页的 file_list 有时只给 ``.zip`` 这种残缺 path，但
        server_filename 是完整的；网页端 filelist 要的是路径而不是 fs_id。
        """
        name = entry.name or entry.path.rsplit("/", 1)[-1]
        return "/" + name.lstrip("/")

    @staticmethod
    def _transfer_paths(result: dict, target_dir: str, root: ShareEntry) -> list[str]:
        paths = []
        info = result.get("info")
        if isinstance(info, list):
            for item in info:
                if isinstance(item, dict) and item.get("path"):
                    paths.append(str(item["path"]))
        if not paths:
            # 旧接口成功时可能不带 info；临时目录/根目录下路径可推断。
            base = target_dir.rstrip("/")
            paths.append(f"{base}/{root.name}" if base else f"/{root.name}")
        return paths

    def _entries_at_path(self, remote_path: str) -> list[ShareEntry]:
        parent, _, name = remote_path.rpartition("/")
        parent = parent or "/"
        try:
            entries = self._list_web(parent)
        except BaiduPanError:
            return []
        found = [e for e in entries if e.path == remote_path or e.name == name]
        if not found:
            return []
        out = list(found)
        for entry in found:
            if entry.is_dir:
                out.extend(self.all_dir_entries(entry.path))
        return out


def _safe_relative(rel: str) -> Path:
    parts = []
    for part in Path(rel).parts:
        if part in ("", ".", "..") or part.startswith("/"):
            continue
        parts.append(part)
    if not parts:
        raise BaiduPanError("转存文件路径为空")
    return Path(*parts)
