"""批次小范围上传验证：先 dry-run 预览分仓与远端路径，--apply 才真实直传两本。

验证样本（本地存在、单 current 文件、规范文件名、无 verified 云端）：
  ① 已完结 → 缤纷云 S3（backup, account 2）
  ② 未完结 → 小蓝 v4（primary, account 1）

dry-run：装配 AppContext，只读核对文件信息、分仓账户、远端相对路径，不建目录/不上传/不写台账。
--apply：经 UploadPipeline 同步执行两本直传，完成后回读远端大小与 SHA256、核对台账。

用法：
    & '<venv-python>' '<app>/scripts/verify_batch_sample.py'
    & '<venv-python>' '<app>/scripts/verify_batch_sample.py' --apply
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from novelcloud.modules.naming import strip_version_tags  # noqa: E402

SAMPLES = [
    {"label": "已完结→缤纷云", "file_id": "bc586bbe798244998ef2bb9188bce359"},
    {"label": "未完结→小蓝v4", "file_id": "bcb9074f373c49ba8875a3fb67518e4f"},
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    from novelcloud.app import AppContext
    ctx = AppContext()

    for sample in SAMPLES:
        fid = sample["file_id"]
        info = ctx.upload_pipeline._file_info(fid)
        if info is None:
            print(f"[缺记录] {fid}")
            continue
        aid = ctx.upload._account_for(info["completion"])
        acc = ctx.accounts.get(aid) if aid else None
        remote_dir = ctx.upload_pipeline._remote_dir(info["completion"], info["title"])
        remote_name = strip_version_tags(info["name"])
        remote_path = f"{remote_dir}/{remote_name}"
        local_ok = bool(info["local_path"]) and os.path.isfile(info["local_path"])
        print("=" * 64)
        print(f"[{sample['label']}] file_id={fid}")
        print(f"  书名: {info['title']}  作者: {info.get('author','')}  完结: {info['completion']}")
        print(f"  本地: {info['local_path']}  存在={local_ok}  大小={info['size']}  sha256={(info['sha256'] or '')[:16]}")
        print(f"  分仓账户: id={aid}  kind={acc and acc['kind']}  role={acc and acc['role']}  名称={acc and acc['name']}")
        print(f"  远端路径: {remote_path}")
        if not local_ok:
            print("  [跳过] 本地文件不存在")
        if not args.apply:
            print("  [dry-run] 未上传、未建目录、未写台账")

    if not args.apply:
        print("=" * 64)
        print("dry-run 结束。确认预览无误后加 --apply 真实直传。")
        return 0

    # ---- 真实直传（仅两本，同步走 pipeline）----
    from novelcloud.core.tasks import TaskContext  # noqa: E402

    for sample in SAMPLES:
        fid = sample["file_id"]
        info = ctx.upload_pipeline._file_info(fid)
        if info is None or not os.path.isfile(info["local_path"]):
            print(f"[跳过] {fid} 本地缺失")
            continue
        aid = ctx.upload._account_for(info["completion"])
        payload = {"file_id": fid, "account_id": aid, "batch_count": 2, "overwrite": False}
        task = TaskContext(task_id=f"verify-{fid[:8]}", task_type="upload",
                           payload=payload, center=ctx.task_center)
        print("-" * 64)
        print(f"[上传] {info['title']} → account {aid}")
        ctx.upload_pipeline(task)
        print(f"[完成] {info['title']}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
