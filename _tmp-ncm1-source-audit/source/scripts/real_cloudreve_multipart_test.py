"""多分片真实上传验证（独立测试账户 + _ncm_test 隔离目录）。

造 >2MB 文件，包装 requests.put 记录每片 Content-Range / 状态 / 字节数，
校验：多本地分片、区间递增无遗漏无重叠、末片对齐总大小、全部分片成功后回调、
远端大小 + 远端 SHA256 一致、同名不覆盖。不触碰正式书库；不写本地台账。

凭据从环境变量读取，不回显、不落盘：
    NCM_V4_URL / NCM_V4_USER / NCM_V4_PW / NCM_V4_ROOT / NCM_E2E_DIR
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from novelcloud.modules.cloudreve_api import (  # noqa: E402
    _LOCAL_PIECE,
    CloudreveAPI,
    CloudreveAPIError,
    CloudreveConflict,
)

WORK = Path(os.environ.get("NCM_E2E_DIR") or r"F:\NCM\dev\v4_e2e")
URL = os.environ.get("NCM_V4_URL", "").strip()
USER = os.environ.get("NCM_V4_USER", "").strip()
PW = os.environ.get("NCM_V4_PW", "")
ROOT_PATH = os.environ.get("NCM_V4_ROOT", "_ncm_test").strip("/")

PROBE_PREFIX = "mp-ncm-e2e-"
PROBE_DIR = "probe"
# >2MB，确定性字节内容（便于复算 SHA256）
TARGET_SIZE = int(2.1 * 1024 * 1024)


def main() -> int:
    if not (URL and USER and PW):
        print("!! 缺少 NCM_V4_URL / NCM_V4_USER / NCM_V4_PW")
        return 2
    WORK.mkdir(parents=True, exist_ok=True)

    print("=" * 60)
    print("多分片真实上传验证（隔离账户）")
    print("站点:", URL, "| 账号:", USER, "| 隔离根:", ROOT_PATH)
    print("密码: 已提供（不回显）")
    print("=" * 60)

    client = CloudreveAPI(URL, email=USER, password=PW, root_path=ROOT_PATH)
    client.login()
    client.mkdir("")

    ts = int(time.time())
    rel_probe = f"{PROBE_DIR}/{PROBE_PREFIX}{ts}.bin"
    local_probe = WORK / f"{PROBE_PREFIX}{ts}.bin"
    pattern = bytes(range(256))
    reps = TARGET_SIZE // 256 + 1
    local_bytes = (pattern * reps)[:TARGET_SIZE]
    local_probe.write_bytes(local_bytes)
    size = len(local_bytes)
    local_sha = hashlib.sha256(local_bytes).hexdigest()
    expect_pieces = math.ceil(size / _LOCAL_PIECE)
    print(f"\n[1] 本地探针: {local_probe.name}  {size}B  片大小={_LOCAL_PIECE}B")
    print(f"    预期分片数: {expect_pieces}  本地 SHA256: {local_sha[:16]}…")

    # 包装 PUT 记录每片区间
    original_put = client.requests.put
    pieces: list[dict] = []

    def wrap_put(url, headers=None, data=None, timeout=None, **kw):
        cr = (headers or {}).get("Content-Range", "")
        resp = original_put(url, headers=headers, data=data, timeout=timeout, **kw)
        pieces.append({
            "content_range": cr,
            "status": resp.status_code,
            "bytes": len(data) if data is not None else 0,
        })
        return resp

    client.requests.put = wrap_put

    print("\n[2] 三段式直传（verify=hash）")
    try:
        result = client.upload(local_probe, rel_probe, verify="hash")
    except CloudreveConflict as exc:
        print("!! 冲突：", exc)
        return 1
    except CloudreveAPIError as exc:
        print("!! 上传失败:", exc, "| detail:", exc.detail)
        return 1

    print("  大小:", result["size"], "B | 用时:", result["elapsed"], "s | 速度:",
          result["speed_kbps"], "KB/s")
    print("  verified:", result["verified"], "| hash_status:", result.get("hash_status"))
    print("  note:", result.get("note"))

    # 解析并校验分片区间
    print("\n[3] 分片区间校验")
    bounds = []
    cr_re = re.compile(r"bytes (\d+)-(\d+)/(\d+)")
    parse_ok = True
    for i, p in enumerate(pieces):
        m = cr_re.match(p["content_range"])
        if not m:
            print(f"  片 {i}: Content-Range 无法解析: {p['content_range']!r}")
            parse_ok = False
            continue
        off, end1, total = (int(x) for x in m.groups())
        bounds.append((off, end1 + 1, total, p["bytes"], p["status"]))
        print(f"  片 {i}: bytes {off}-{end1}/{total}  长度={p['bytes']}B  HTTP {p['status']}")

    checks = {}
    if not parse_ok:
        checks["区间可解析"] = False
    else:
        checks["区间可解析"] = True
        checks["片数=预期"] = len(bounds) == expect_pieces
        checks["首片偏移=0"] = bool(bounds) and bounds[0][0] == 0
        checks["末片对齐总大小"] = bool(bounds) and bounds[-1][1] == size
        checks["总大小一致"] = bool(bounds) and bounds[-1][2] == size
        checks["无遗漏(相邻相接)"] = all(
            bounds[i][0] == bounds[i - 1][1] for i in range(1, len(bounds)))
        checks["无重叠"] = all(
            bounds[i][0] >= bounds[i - 1][1] for i in range(1, len(bounds)))
        checks["片长=区间长度"] = all(
            b[3] == b[1] - b[0] for b in bounds)
        checks["全部片 HTTP 成功"] = all(b[4] in (200, 201, 202, 206) for b in bounds)

    for k, v in checks.items():
        print(f"  {k}: {'通过' if v else '未通过'}")

    # 独立复核：远端 stat + 下载回算
    print("\n[4] 独立复核（远端 stat + 下载回算）")
    item = client.stat(rel_probe)
    print("  远端条目:", None if item is None else f"name={item.name} size={item.size}B")
    remote_sha = client.remote_sha256(rel_probe)
    print("  远端 SHA256:", None if remote_sha is None else f"{remote_sha[:16]}…")
    dl = WORK / f"{PROBE_PREFIX}{ts}.download.bin"
    try:
        client.download(rel_probe, dl)
        dl_sha = hashlib.sha256(dl.read_bytes()).hexdigest()
        print("  下载副本哈希一致:", dl_sha == local_sha)
    except CloudreveAPIError as exc:
        print("  下载复核失败:", exc)
    finally:
        dl.unlink(missing_ok=True)

    # 同名不覆盖
    print("\n[5] 同名重复上传（预期拒绝覆盖）")
    conflict_ok = False
    try:
        client.upload(local_probe, rel_probe, verify="size")
        print("  !! 意外：同名被覆盖")
    except CloudreveConflict as exc:
        print("  正确拒绝覆盖:", exc)
        conflict_ok = True
    except CloudreveAPIError as exc:
        print("  其他异常:", exc)

    # 清理本次自建探针
    print("\n[6] 清理本次自建对象")
    try:
        client.delete(rel_probe)
        print("  已删除探针:", rel_probe)
    except CloudreveAPIError as exc:
        print("  删除失败:", exc)
    local_probe.unlink(missing_ok=True)

    print("\n[7] 结论")
    core_ok = all(checks.values()) and result.get("hash_status") == "matched"
    print("  多分片区间正确:", "通过" if checks.get("无遗漏(相邻相接)") and checks.get("无重叠")
          and checks.get("片数=预期") else "未通过")
    print("  远端大小+SHA256 一致:", "通过" if result.get("hash_status") == "matched" else "未通过")
    print("  同名冲突拦截:", "通过" if conflict_ok else "未通过")
    print("  总体:", "通过" if core_ok and conflict_ok else "未通过")

    client.logout()
    print("\nMULTIPART E2E DONE")
    return 0 if core_ok and conflict_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
