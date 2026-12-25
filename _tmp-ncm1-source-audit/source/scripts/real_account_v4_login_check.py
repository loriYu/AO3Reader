"""正式账号 v4 登录隔离试登（纯客户端，不写任何数据库、不创建/上传/删除远端对象）。

凭据经环境变量注入，不落盘、不打印：
    NCM_V4_URL / NCM_V4_USER / NCM_V4_PW

仅做：账密登录取 Token → GET /user/me 校验 → 列根目录（只读）。
不装配 AppContext、不打开 library.db、不写 accounts 表；不 mkdir / 不上传 / 不删除。
只输出登录结论与非敏感证据（auth/list 布尔、根目录项数、错误类型）。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from novelcloud.modules.cloudreve_api import CloudreveAPI, CloudreveAPIError  # noqa: E402

URL = os.environ["NCM_V4_URL"].strip()
EMAIL = os.environ["NCM_V4_USER"].strip()
PW = os.environ["NCM_V4_PW"]  # 不回显


def mask_email(e: str) -> str:
    if len(e) <= 4:
        return "***"
    return e[:2] + "***" + e[-2:]


def main() -> int:
    client = CloudreveAPI(URL, email=EMAIL, password=PW)
    print("=" * 60)
    print("正式账号 v4 登录隔离试登（只读，不写库/不写远端）")
    print(f"站点: {URL}  账号: {mask_email(EMAIL)}")
    print("=" * 60)

    # 1) 账密登录
    try:
        client.login()
        print("[1] 账密登录：成功（已取到会话令牌，令牌不展示）")
    except CloudreveAPIError as exc:
        print(f"[1] 账密登录：失败 — {type(exc).__name__} status={exc.status} detail={exc.detail}")
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"[1] 账密登录：异常 — {type(exc).__name__}: {exc}")
        return 1

    # 2) 探针：auth 校验 + 只读列根目录（不上传/不建目录/不删除）
    try:
        report = client.probe()
        print(f"[2] 探针：auth={report['auth']} list={report['list']}")
        for note in report["notes"]:
            print(f"    · {note}")
        if not report["auth"]:
            return 2
    except CloudreveAPIError as exc:
        print(f"[2] 探针：失败 — {type(exc).__name__} status={exc.status} detail={exc.detail}")
        return 2

    print("=" * 60)
    print("结论：v4 账密登录与只读列目录可用。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
