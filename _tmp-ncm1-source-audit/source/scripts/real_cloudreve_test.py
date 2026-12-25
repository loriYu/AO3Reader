"""真实 Cloudreve v4 端到端验证（独立测试账户 + _ncm_test 隔离目录）。

仅在隔离 root_path 下创建/删除 ``ncm-e2e-`` 前缀探针对象；不遍历、不上传、
不删除正式书库；不写本地数据库台账。凭据只从环境变量读取，不回显、不落盘：

    NCM_V4_URL    站点根（不带 /dav），如 https://pan.example.cn
    NCM_V4_USER   v4 登录邮箱
    NCM_V4_PW     v4 登录密码
    NCM_V4_ROOT   云端隔离根目录，默认 _ncm_test
    NCM_E2E_DIR   本地工作目录，默认 F:\\NCM\\dev\\v4_e2e

步骤：登录 → 探针(auth/list) → 建隔离目录 → 三段式真实上传 → 下载回算 SHA256
→ 同名冲突不覆盖 → 清理本次自建对象。
"""
from __future__ import annotations

import hashlib
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from novelcloud.modules.cloudreve_api import (  # noqa: E402
    CloudreveAPI,
    CloudreveAPIError,
    CloudreveConflict,
)

WORK = Path(os.environ.get("NCM_E2E_DIR") or r"F:\NCM\dev\v4_e2e")
URL = os.environ.get("NCM_V4_URL", "").strip()
USER = os.environ.get("NCM_V4_USER", "").strip()
PW = os.environ.get("NCM_V4_PW", "")
ROOT_PATH = os.environ.get("NCM_V4_ROOT", "_ncm_test").strip("/")

PROBE_PREFIX = "ncm-e2e-"
PROBE_DIR = "probe"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def guard_rel(rel: str) -> str:
    """隔离护栏：拒绝绝对路径、目录回退与越界路径。"""
    rel = rel.strip("/")
    if not rel or rel.startswith("..") or ".." in rel.split("/"):
        raise CloudreveAPIError(f"非法云端路径：{rel!r}")
    return rel


def main() -> int:
    if not (URL and USER and PW):
        print("!! 缺少 NCM_V4_URL / NCM_V4_USER / NCM_V4_PW 环境变量")
        return 2

    WORK.mkdir(parents=True, exist_ok=True)
    print("=" * 60)
    print("真实 Cloudreve v4 端到端验证（隔离账户）")
    print("站点:", URL)
    print("账号:", USER)
    print("隔离根:", ROOT_PATH)
    print("密码: 已提供（不回显）")
    print("=" * 60)

    client = CloudreveAPI(URL, email=USER, password=PW, root_path=ROOT_PATH)

    # 1) 登录；先确保隔离根目录存在，再做探针（新账号根下隔离目录可能尚未创建）
    print("\n[1] 登录并确保隔离目录存在")
    client.login()
    try:
        client.mkdir("")
        print("  隔离目录已就绪")
    except CloudreveAPIError as exc:
        print("  建目录返回:", exc)

    probe = client.probe()
    print("  认证:", probe["auth"], "| 列目录:", probe["list"])
    for note in probe["notes"]:
        print("  备注:", note)
    if not probe["auth"]:
        print("!! 认证失败，终止")
        return 1
    if not probe["list"]:
        print("!! 列目录失败，终止")
        return 1

    # 2) 只读列出隔离根条目（只计数，不下载/删除）
    print("\n[2] 隔离根只读列举")
    root_items = client.list_dir("")
    print(f"  隔离根 {len(root_items)} 项（不遍历、不下载）")

    # 3) 生成本地探针小文件（约 300KB，文本）
    ts = int(time.time())
    rel_probe = f"{PROBE_DIR}/{PROBE_PREFIX}{ts}.txt"
    local_probe = WORK / f"{PROBE_PREFIX}{ts}.txt"
    body = ("第一章 v4 直传探针\n" + "用于验证登录、三段式上传与远端哈希回算链路。" * 3800 + "\n第二章 结束\n")
    local_probe.write_text(body, encoding="utf-8")
    local_bytes = local_probe.read_bytes()
    local_sha = sha256_bytes(local_bytes)
    print(f"\n[3] 本地探针: {local_probe.name}  {len(local_bytes)}B  sha256={local_sha[:16]}…")

    # 4) 三段式真实上传（verify=hash：回算远端 SHA256）
    print("\n[4] 三段式直传（远端 SHA256 核验）")
    try:
        result = client.upload(local_probe, rel_probe, verify="hash")
    except CloudreveConflict as exc:
        print("!! 冲突：", exc)
        return 1
    except CloudreveAPIError as exc:
        print("!! 上传失败:", exc)
        print("   detail:", exc.detail)
        return 1
    print("  大小:", result["size"], "B")
    print("  用时:", result["elapsed"], "s  速度:", result["speed_kbps"], "KB/s")
    print("  verified:", result["verified"], "| hash_status:", result.get("hash_status"))
    print("  note:", result.get("note"))

    # 5) 独立复核：不依赖任务自报，直接 stat / 下载回算
    print("\n[5] 独立复核（远端 stat + 下载回算）")
    item = client.stat(guard_rel(rel_probe))
    print("  远端条目:", None if item is None else f"name={item.name} size={item.size}B")
    remote_sha = client.remote_sha256(guard_rel(rel_probe))
    print("  远端回算 SHA256:", None if remote_sha is None else f"{remote_sha[:16]}…")
    dl = WORK / f"{PROBE_PREFIX}{ts}.download.txt"
    try:
        client.download(guard_rel(rel_probe), dl)
        dl_sha = sha256_bytes(dl.read_bytes())
        print("  下载副本哈希一致:", dl_sha == local_sha)
    except CloudreveAPIError as exc:
        print("  下载复核失败:", exc)
    finally:
        dl.unlink(missing_ok=True)

    # 6) 同名冲突：不覆盖，应抛 CloudreveConflict
    print("\n[6] 同名重复上传（预期拒绝覆盖）")
    try:
        client.upload(local_probe, rel_probe, verify="size")
        print("  !! 意外：同名文件被覆盖，需复查冲突逻辑")
        conflict_ok = False
    except CloudreveConflict as exc:
        print("  正确拒绝覆盖:", exc)
        conflict_ok = True
    except CloudreveAPIError as exc:
        print("  其他异常:", exc)
        conflict_ok = False

    # 7) 清理本次自建对象（仅探针文件与探针目录，不碰根目录既有条目）
    print("\n[7] 清理本次自建对象")
    try:
        client.delete(guard_rel(rel_probe))
        print("  已删除探针文件:", rel_probe)
    except CloudreveAPIError as exc:
        print("  删除探针文件失败:", exc)
    try:
        client.delete(PROBE_DIR)
        print("  已删除探针目录:", PROBE_DIR)
    except CloudreveAPIError as exc:
        print("  删除探针目录失败:", exc)

    local_probe.unlink(missing_ok=True)

    # 8) 结论
    print("\n[8] 结论")
    hash_ok = result.get("hash_status") == "matched"
    print("  登录/探针:", "通过" if probe["auth"] and probe["list"] else "失败")
    print("  三段式上传:", "通过" if result["size"] == len(local_bytes) else "失败")
    print("  远端 SHA256 一致:", "通过" if hash_ok else f"未匹配（{result.get('hash_status')}）")
    print("  同名冲突拦截:", "通过" if conflict_ok else "未通过")

    client.logout()
    print("\nE2E DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
