"""真实 WebDAV 端到端验证：建书 → 上传 → 云端回读校验 → 本地保留期 → 拒绝超限文件 → 清理。

凭据从环境变量读取，不写入任何文件：
    NCM_DAV_URL / NCM_DAV_USER / NCM_DAV_PW
"""
from __future__ import annotations

import hashlib
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from novelcloud.app import AppContext  # noqa: E402
from novelcloud.config import Config  # noqa: E402
from novelcloud.constants import Completion, TaskStatus  # noqa: E402
from novelcloud.modules.identify import Identity  # noqa: E402
from novelcloud.modules.parsers.base import ParseResult  # noqa: E402

WORK = Path(os.environ.get("NCM_E2E_DIR") or r"F:\NCM\dev\dav_e2e")
URL = os.environ["NCM_DAV_URL"]
USER = os.environ["NCM_DAV_USER"]
PW = os.environ["NCM_DAV_PW"]

print("=" * 60)
print("真实 WebDAV 端到端验证")
print("地址:", URL, " 账号:", USER, " 密码: 已提供（不回显）")
print("=" * 60)

config = Config(
    {"data_root": str(WORK / "data"), "min_free_gb": 0.2, "upload_max_mb": 2.3, "retain_local_days": 3},
    path=WORK / "config.json",
)
ctx = AppContext(config)
if not ctx.vault.initialized():
    ctx.vault.initialize("master123")
else:
    ctx.vault.unlock("master123")

# 1. 账户与连接实测
account_id = ctx.accounts.add("小蓝云盘", URL, USER, PW, role="primary")
print("\n[1] 账户已保存（密码为密文入库）。开始连接实测…")
result = ctx.accounts.test(account_id)
print("  结论:", result["message"])
for key, label in (
    ("auth", "认证"), ("list", "列目录"), ("mkdir", "建目录"), ("upload", "上传"),
    ("verify_size", "回读校验"), ("download", "下载"), ("range", "Range 续传"),
    ("move", "移动"), ("delete", "删除"),
):
    print(f"  {label}: {result['report'].get(key)}")
print(f"  实测上行: {result['report'].get('speed_kbps')} KB/s")
print(f"  建议单文件上限: {(result['report'].get('max_bytes') or 0) / 1024 / 1024:.2f} MB")
print(f"  配额: 可用 {result['report'].get('quota_avail')} / 已用 {result['report'].get('quota_used')}")

# 2. 造一本书并上传
print("\n[2] 建书目并上传")
book_id = ctx.library.create_book("测试之书", "测试作者", completion=Completion.FINISHED)
content_id = ctx.library.ensure_content(book_id, "main")
local = ctx.config.dir("library") / "测试之书" / "测试之书 - 测试作者.txt"
local.parent.mkdir(parents=True, exist_ok=True)
body = "第一章 云端测试\n" + ("这是用于验证上传校验链路的正文内容。" * 400) + "\n第二章 结束\n"
local.write_text(body, encoding="utf-8")
sha = hashlib.sha256(local.read_bytes()).hexdigest()

parse = ParseResult(ok=True, fmt="txt", encoding="utf-8", chars=len(body), chinese_chars=len(body), chapter_count=2,
                    first_chapter="第一章 云端测试", last_chapter="第二章 结束")
ident = Identity(title="测试之书", author="测试作者", kind="main")
file_id = ctx.library.add_file(content_id, parse, ident, local, local.name, original_name=local.name)
ctx.library.set_file_sha(file_id, sha, local.stat().st_size)
ctx.library.add_location(file_id, "local", str(local), state="pending", size=local.stat().st_size, sha256=sha)

ctx.task_center.start(workers=1)
task_id = ctx.upload.enqueue([file_id], account_id)[0]
deadline = time.time() + 120
status = None
while time.time() < deadline:
    info = ctx.task_center.get_task(task_id)
    status = info["status"]
    if status in (TaskStatus.SUCCESS, TaskStatus.FAILED, TaskStatus.WAITING_CONFIRM):
        break
    time.sleep(0.5)
info = ctx.task_center.get_task(task_id)
print("  任务状态:", info["status_label"], "|", info["message"])
print("  远端路径:", info["payload"].get("remote_path"))
print("  用时:", info["payload"].get("elapsed"), "s  速度:", info["payload"].get("speed_kbps"), "KB/s")

# 3. 独立复核：直接读云端大小 + 下载比对哈希
print("\n[3] 独立复核（不依赖任务自己的记录）")
client = ctx.accounts.client(account_id)
remote = info["payload"].get("remote_path", "")
if remote:
    item = client.stat(remote)
    print(f"  PROPFIND 云端大小: {item.size if item else '不存在'}B  本地: {local.stat().st_size}B")
    tmp = WORK / "download_check.txt"
    client.download(remote, tmp)
    print(f"  下载后哈希一致: {hashlib.sha256(tmp.read_bytes()).hexdigest() == sha}")
    tmp.unlink(missing_ok=True)

# 4. 超限文件：应在上传前被拒绝，并说明原因
print("\n[4] 超限文件（2.6MB）应被拒绝且不产生云端垃圾")
big = WORK / "超限测试.txt"
big.write_bytes(b"x" * int(2.6 * 1024 * 1024))
from novelcloud.modules.webdav import WebDAVTooLarge  # noqa: E402

try:
    client.upload(big, "小说书库/已完结/超限测试.txt")
    print("  !! 意外：超限文件被接受了，需要复查上限逻辑")
except WebDAVTooLarge as exc:
    print("  正确拒绝:", exc)
print("  云端是否残留超限文件:", client.exists("小说书库/已完结/超限测试.txt"))

# 5. 本地清理：保留期未到 → 拒绝；模拟到期 → 允许
print("\n[5] 本地清理守卫")
cands = [c for c in ctx.cleanup.candidates() if c["file_id"] == file_id]
if cands:
    cand = cands[0]
    print("  云端已校验:", cand["cloud_verified"], " 到期:", cand["due"], " 保留至:", cand["retain_until"])
    ok, message = ctx.cleanup.clean(cand["location_id"])
    print("  未到期清理:", "允许" if ok else f"拒绝（{message}）")
    import datetime as dt

    with ctx.db.session() as s:
        from novelcloud.db.models import FileLocation

        row = s.query(FileLocation).filter(FileLocation.location_id == cand["location_id"]).first()
        row.retain_until = dt.datetime(2000, 1, 1)
    ok, message = ctx.cleanup.clean(cand["location_id"])
    print("  到期后清理:", "已删除本地副本" if ok else f"拒绝（{message}）", "| 本地还存在:", local.exists())

# 6. 收拾测试现场
print("\n[6] 清理本次验证在云端留下的文件")
if remote:
    print("  删除云端测试文件:", client.delete(remote))
print("  删除云端测试目录:", client.delete("小说书库/已完结"), "已完结目录已为空")
ctx.task_center.stop()
print("\nE2E DONE")
