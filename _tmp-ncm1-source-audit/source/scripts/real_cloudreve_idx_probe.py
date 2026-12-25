"""新建目录索引时序探查：连续上传到全新子目录，观察是否复现 40016 Path not exist。

只在 _ncm_test 隔离目录下操作；不写台账；凭据走环境变量。
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from novelcloud.modules.cloudreve_api import (  # noqa: E402
    CloudreveAPI,
    CloudreveAPIError,
)

WORK = Path(os.environ.get("NCM_E2E_DIR") or r"F:\NCM\dev\v4_e2e")
URL = os.environ["NCM_V4_URL"]
USER = os.environ["NCM_V4_USER"]
PW = os.environ["NCM_V4_PW"]
ROOT_PATH = os.environ.get("NCM_V4_ROOT", "_ncm_test").strip("/")
TRIES = 5


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    client = CloudreveAPI(URL, email=USER, password=PW, root_path=ROOT_PATH)
    client.login()
    client.mkdir("")
    print(f"全新子目录上传时序探查，次数={TRIES}")

    local = WORK / "idx-probe.txt"
    local.write_text("索引时序探针正文。\n" * 200, encoding="utf-8")

    hit_40016 = []
    for i in range(TRIES):
        sub = f"idx-{int(time.time())}-{i}"
        rel = f"{sub}/probe.txt"
        t0 = time.time()
        try:
            res = client.upload(local, rel, verify="size")
            print(f"  [{i}] {rel} OK size={res['size']} {time.time()-t0:.2f}s")
            # 清理
            try:
                client.delete(rel)
                client.delete(sub)
            except CloudreveAPIError as e:
                print(f"      清理失败: {e}")
        except CloudreveAPIError as exc:
            mark = "40016/Path not exist" if "Path not exist" in str(exc) else "其他错误"
            print(f"  [{i}] {rel} FAIL [{mark}] status={exc.status} msg={exc} detail={exc.detail}")
            hit_40016.append((sub, str(exc)))
        time.sleep(1)

    local.unlink(missing_ok=True)
    print("\n结论:")
    print("  复现 Path not exist:", "是" if hit_40016 else "否")
    for sub, msg in hit_40016:
        print("   ", sub, msg)
    client.logout()
    print("IDX PROBE DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
