"""E4 独立脱敏扩展层（不改 D6 已验收 ``redact``）。

裁决 2 口径：

- 禁止修改 D6 ``security.audit_service.redact`` 的既有实现、事件结构、授权判断或
  审计机制；本扩展层调用既有 ``redact``，再补充既有规则未覆盖的形式：
  1. ``Authorization`` 请求头（Bearer / Basic / Token / Digest / HMAC 等）；
  2. URL query 中的敏感参数值（token / secret / signature / api_key 等）；
  3. 补充敏感字段名：``api_key`` / ``access_token`` / ``refresh_token`` /
     ``client_secret`` / ``app_secret`` / ``signature`` 等。
- 覆盖日志、异常消息、任务详情、审计内容、预览摘要；提供递归结构脱敏，供 dict /
  list / JSON 串统一走同一脱敏出口。
- 测试必须证明原始凭据不会经异常消息、URL 或 Header 形式泄露。

实现要点：D6 既有键值对正则的值面为 ``\\S+``，会把 URL query 中 ``&`` 分隔的
后续参数一并吞掉。为不改动 D6 实现，本层先把 URL 与 ``Authorization`` 头片段抽取
为占位符保护起来，让 D6 只处理占位外的纯文本，再对受保护片段单独做 query / 头 /
补充键值脱敏后还原。
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .audit_service import redact as _d6_redact

_REDACT = "<redacted>"

# 补充敏感键名（D6 既有正则已覆盖 access_key/secret_key/password/passwd/token/
# credential/authorization；这里只补缺口）。键名匹配时把 ``-`` / ``_`` 归一，
# 兼容 ``X-Api-Key`` / ``api_key`` 等写法，按包含命中。
_EXTRA_KEYS = (
    "apikey", "accesstoken", "refreshtoken", "clientsecret",
    "appsecret", "appkey", "signature", "secret", "secrettoken",
)

# URL：带 scheme 的完整地址，或裸路径带 query（/path?a=b）。
_URL_RE = re.compile(r"\S+://\S+|/(?:[\w.-]+/)*[\w.-]+\?\S+")
# Authorization 头片段（整行到空白 / 逗号 / 分号为止）。
_HEADER_RE = re.compile(
    r"authorization\s*[:=]\s*[^\s,;]+(?:\s+[^\s,;]+)?",
    re.IGNORECASE,
)

_EXTRA_PAIR = re.compile(
    r"[\"']?([A-Za-z0-9_-]+)[\"']?\s*[=:]\s*[\"']?\S+",
    re.IGNORECASE,
)

# URL query 中按名脱敏的敏感参数（小写匹配）。
_QUERY_SENSITIVE = frozenset({
    "token", "access_token", "refresh_token", "secret", "secret_key",
    "password", "passwd", "access_key", "api_key", "apikey", "signature",
    "client_secret", "app_secret", "app_key", "authorization", "credential",
    "session", "cookie",
})


def _key_normalized(name: str) -> str:
    return re.sub(r"[-_]", "", name.lower())


def _is_extra_sensitive_key(name: str) -> bool:
    norm = _key_normalized(name)
    return any(k in norm for k in _EXTRA_KEYS)


def _redact_header(text: str) -> str:
    def repl(m: re.Match[str]) -> str:
        head = m.group(0)
        split = re.split(r"[:=]\s*", head, maxsplit=1)
        prefix = split[0] + ": " if len(split) > 1 else head
        return f"{prefix}{_REDACT}"

    return _HEADER_RE.sub(repl, text)


def _redact_extra_pairs(text: str) -> str:
    def repl(m: re.Match[str]) -> str:
        key = m.group(1)
        if _is_extra_sensitive_key(key):
            return f"{key}={_REDACT}"
        return m.group(0)

    return _EXTRA_PAIR.sub(repl, text)


def _redact_url_query(text: str) -> str:
    """脱敏 URL 中 query 敏感参数值；非敏感参数与路径保留。"""
    if "://" not in text and "?" not in text:
        return text
    parts = urlsplit(text)
    if not parts.query:
        return text
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    redacted: list[tuple[str, str]] = []
    for key, value in pairs:
        if key.lower() in _QUERY_SENSITIVE:
            redacted.append((key, _REDACT))
        else:
            redacted.append((key, value))
    new_query = urlencode(redacted)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, parts.fragment))


def _clean_fragment(frag: str) -> str:
    frag = _redact_url_query(frag)
    frag = _redact_header(frag)
    frag = _redact_extra_pairs(frag)
    return frag


def redact_extended(value: Any) -> str:
    """标量脱敏：保护 URL / 头片段 → D6 兜底 → 片段单独脱敏还原。

    非字符串转为字符串；空值返回空串。
    """
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""

    fragments: list[str] = []

    def _capture(m: re.Match[str]) -> str:
        fragments.append(m.group(0))
        return f"\x00{len(fragments) - 1}\x00"

    # 先保护 URL，再保护 Authorization 头片段，避免 D6 贪婪值面吞掉 query 参数。
    text = _URL_RE.sub(_capture, text)
    text = _HEADER_RE.sub(_capture, text)
    # 补充键值对只作用于占位外的纯文本（URL / 头已被保护），避免值面吞掉 query 参数。
    text = _redact_extra_pairs(text)
    text = _d6_redact(text)

    for idx, frag in enumerate(fragments):
        text = text.replace(f"\x00{idx}\x00", _clean_fragment(frag))
    return text


def _redact_container(data: Any, depth: int = 0) -> Any:
    if depth > 8:
        return redact_extended(data)
    if isinstance(data, dict):
        return {
            str(k): (_REDACT if str(k).lower() in _QUERY_SENSITIVE
                     else _redact_container(v, depth + 1))
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [_redact_container(item, depth + 1) for item in data]
    if isinstance(data, tuple):
        return tuple(_redact_container(item, depth + 1) for item in data)
    if isinstance(data, str):
        return redact_extended(data)
    # 非敏感基本标量（int / float / bool / None）原样保留，不转字符串。
    return data


def redact_structure(data: Any) -> Any:
    """递归脱敏 dict / list / tuple / JSON 串；返回与输入同构的脱敏副本。

    用于任务详情、审计 detail、预览摘要等结构化内容；JSON 字符串先解析再脱敏，
    解析失败按标量脱敏处理。
    """
    if isinstance(data, str):
        stripped = data.strip()
        if stripped and stripped[0] in "{[":
            try:
                parsed = json.loads(stripped)
                return json.dumps(_redact_container(parsed), ensure_ascii=False)
            except json.JSONDecodeError:
                return redact_extended(data)
        return redact_extended(data)
    return _redact_container(data)
