"""D7 批次 E4：独立脱敏扩展层隔离测试（不改 D6 已验收 redact）。

裁决 2：扩展层先调用 D6 既有 ``redact``，再补充 Authorization 头、URL query 敏感
参数与补充敏感字段名；覆盖日志、异常、任务详情、审计内容、预览摘要。测试断言原始
凭据不会经异常消息、URL 或 Header 形式泄露，非敏感信息保留。
"""

from __future__ import annotations

import json

os_environ = __import__("os").environ
os_environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ncm2.security.audit_service import redact as d6_redact  # noqa: E402
from ncm2.security.redact_ext import redact_extended, redact_structure  # noqa: E402


# ------------------------------------------------------------ 标量 / Header


def test_authorization_bearer_header_redacted() -> None:
    token = "super-secret-bearer-abc123"
    text = f"Authorization: Bearer {token} request failed"
    out = redact_extended(text)
    assert token not in out
    assert "Bearer" not in out or "<redacted>" in out


def test_authorization_basic_header_redacted() -> None:
    secret = "Basic dXNlcjpwYXNzd29yZGRk"
    out = redact_extended(f"authorization: {secret} rejected")
    assert secret not in out


def test_url_query_sensitive_params_redacted() -> None:
    token, secret, sig = "tok-aaa", "sec-bbb", "sig-ccc"
    url = f"https://pan.example.com/f/novel?token={token}&secret={secret}&signature={sig}&limit=20&name=book"
    out = redact_extended(url)
    assert token not in out and secret not in out and sig not in out
    # 非敏感参数保留
    assert "limit=20" in out
    assert "name=book" in out


def test_url_api_key_param_redacted() -> None:
    apikey = "ak-1234567890"
    url = f"https://s3.example.com/obj?api_key={apikey}&version=3"
    out = redact_extended(url)
    assert apikey not in out
    assert "version=3" in out


def test_extra_sensitive_pair_values_redacted() -> None:
    cases = [
        ("api_key", "apikey-secret"),
        ("access_token", "access-token-secret"),
        ("refresh_token", "refresh-token-secret"),
        ("client_secret", "client-secret-secret"),
        ("signature", "sig-value"),
        ("app_secret", "app-secret-value"),
    ]
    for key, secret in cases:
        out = redact_extended(f"{key}={secret}")
        assert secret not in out, key


def test_exception_message_does_not_leak_credential() -> None:
    token = "exception-leak-token-xyz"
    message = f"上传失败: 凭据 token={token} 校验未通过"
    out = redact_extended(message)
    assert token not in out


def test_plaintext_secret_in_free_text_redacted_via_d6() -> None:
    # D6 既有能力（password / secret / token 键值）仍被保留复用。
    secret = "legacy-password-987"
    out = redact_extended(f"password={secret}")
    assert secret not in out


# ------------------------------------------------------------ 结构脱敏


def test_structure_dict_recursive_redaction() -> None:
    token, secret = "struct-tok", "struct-secret"
    data = {
        "name": "book",
        "token": token,
        "nested": {"api_key": secret, "limit": 5},
        "items": [{"secret": secret, "title": "t"}],
    }
    out = redact_structure(data)
    assert json.dumps(out, ensure_ascii=False).count(token) == 0
    assert json.dumps(out, ensure_ascii=False).count(secret) == 0
    assert out["name"] == "book"
    assert out["nested"]["limit"] == 5
    assert out["items"][0]["title"] == "t"


def test_structure_json_string_parsed_and_redacted() -> None:
    token = "json-tok-77"
    raw = json.dumps({"file": "a.txt", "token": token}, ensure_ascii=False)
    out = redact_structure(raw)
    assert token not in out
    assert "a.txt" in out


def test_structure_preserves_non_sensitive_scalar_types() -> None:
    out = redact_structure({"count": 3, "enabled": True, "ratio": 0.5})
    assert out["count"] == 3
    assert out["enabled"] is True
    assert out["ratio"] == 0.5


def test_d6_redact_behavior_preserved() -> None:
    # 扩展层复用 D6；D6 既有 redact 对 password 键值脱敏能力不被破坏。
    secret = "d6-legacy-pw"
    assert d6_redact(f"password={secret}")  # 不抛错
    assert secret not in d6_redact(f"password={secret}")
