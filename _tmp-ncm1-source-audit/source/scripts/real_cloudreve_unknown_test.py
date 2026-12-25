"""unknown 异常恢复真机核查（独立测试账户 + _ncm_test 隔离目录 + 隔离临时库）。

在隔离临时库构造 4 条 upload_state=unknown 的云端位置，用真实 v4 客户端只读
stat 远端，核对 reconcile 四结论：missing / same_size / size_mismatch /
check_failed；再走 reverify 幂等复核：same_size 必须过 SHA256 才登记 verified，
其余不登记、不冒 verified；不覆盖远端、不删本地唯一副本。

注意：本轮真机验证的是“核查与复核结论口径”。“上传异常时刻写入 unknown”的状态
落库路径未在真实中断时刻捕获（由既有桩测试覆盖）；隔离库中的 unknown 记录为
人工构造，不代表真实中断现场。

凭据走环境变量，不回显、不落盘：
    NCM_V4_URL / NCM_V4_USER / NCM_V4_PW / NCM_V4_ROOT / NCM_E2E_DIR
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
from novelcloud.db.models import FileLocation  # noqa: E402
from novelcloud.modules.cloudreve_api import CloudreveAPI, CloudreveAPIError  # noqa: E402
from novelcloud.modules.identify import Identity  # noqa: E402
from novelcloud.modules.parsers.base import ParseResult  # noqa: E402

WORK = Path(os.environ.get("NCM_E2E_DIR") or r"F:\NCM\dev\v4_e2e")
URL = os.environ["NCM_V4_URL"].strip()
USER = os.environ["NCM_V4_USER"].strip()
PW = os.environ["NCM_V4_PW"]
ROOT_PATH = os.environ.get("NCM_V4_ROOT", "_ncm_test").strip("/")

REMOTE_DIR = "unknown"
SAME_NAME = "same.txt"
SHORT_NAME = "short.txt"
MISS_NAME = "none.txt"
FAIL_DIR = "no_such_dir"


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def make_file(ctx, title: str, body: bytes, local: Path) -> str:
    book_id = ctx.library.create_book(title, "unknown测试", completion="已完结")
    content_id = ctx.library.ensure_content(book_id, "main")
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_bytes(body)
    parse = ParseResult(ok=True, fmt="txt", encoding="utf-8", chars=len(body),
                        chinese_chars=len(body), chapter_count=1,
                        first_chapter="第一章", last_chapter="第一章")
    ident = Identity(title=title, author="unknown测试", kind="main")
    file_id = ctx.library.add_file(content_id, parse, ident, local, local.name, local.name)
    ctx.library.set_file_sha(file_id, sha(body), len(body))
    return file_id


def add_unknown_loc(ctx, file_id: str, account_id: int, path: str, size: int) -> str:
    loc_id = ctx.library.add_location(file_id, "cloud", path, state="pending",
                                      size=size, account_id=account_id)
    with ctx.db.session() as s:
        loc = s.get(FileLocation, loc_id)
        loc.upload_state = "unknown"
    return loc_id


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    # 0) 裸客户端准备远端对象
    raw = CloudreveAPI(URL, email=USER, password=PW, root_path=ROOT_PATH)
    raw.login()
    raw.mkdirs(REMOTE_DIR)

    same_body = ("unknown-ok-body-" * 4000).encode("utf-8")
    short_body = b"short" * 20  # 100B，明显小于 same
    same_local = WORK / "unknown_same.txt"
    short_local = WORK / "unknown_short.txt"
    same_local.write_bytes(same_body)
    short_local.write_bytes(short_body)
    same_size = len(same_body)
    short_size = len(short_body)
    same_sha = sha(same_body)

    print("=" * 60)
    print("unknown 异常恢复真机核查（隔离账户 + 隔离临时库）")
    print("站点:", URL, "| 账号:", USER, "| 隔离根:", ROOT_PATH)
    print("=" * 60)

    # 上传 same（完整同尺寸）与 short（残缺小尺寸）；none 不上传
    raw.upload(same_local, f"{REMOTE_DIR}/{SAME_NAME}", verify="hash")
    print(f"[前置] 远端 {REMOTE_DIR}/{SAME_NAME}  {same_size}B 已就位")
    raw.upload(short_local, f"{REMOTE_DIR}/{SHORT_NAME}", verify="size")
    print(f"[前置] 远端 {REMOTE_DIR}/{SHORT_NAME}  {short_size}B 已就位")

    # 记录复核前远端指纹（防覆盖）
    def fingerprint(name: str):
        it = raw.stat(f"{REMOTE_DIR}/{name}")
        return (it.name, it.size) if it else None

    fp_same_before = fingerprint(SAME_NAME)
    fp_short_before = fingerprint(SHORT_NAME)

    # 1) 装配隔离临时库（不碰正式 library.db）
    config = Config({"data_root": str(WORK / "data_unknown"), "min_free_gb": 0.2},
                     path=WORK / "data_unknown" / "config.json")
    ctx = AppContext(config)
    if not ctx.vault.initialized():
        ctx.vault.initialize("master123")
    else:
        ctx.vault.unlock("master123")

    account_id = ctx.accounts.add("v4-unknown", URL, USER, PW, role="primary",
                                  root_path=ROOT_PATH, kind="cloudreve")
    print(f"[装配] 隔离库账户 id={account_id}")

    # 2) 造 4 条 unknown 位置
    f_same = make_file(ctx, "unknown-same", same_body, WORK / "f_same.txt")
    f_mis = make_file(ctx, "unknown-mis", same_body, WORK / "f_mis.txt")
    f_miss = make_file(ctx, "unknown-miss", same_body, WORK / "f_miss.txt")
    f_fail = make_file(ctx, "unknown-fail", same_body, WORK / "f_fail.txt")

    loc_same = add_unknown_loc(ctx, f_same, account_id, f"{REMOTE_DIR}/{SAME_NAME}", same_size)
    loc_mis = add_unknown_loc(ctx, f_mis, account_id, f"{REMOTE_DIR}/{SHORT_NAME}", same_size)
    loc_miss = add_unknown_loc(ctx, f_miss, account_id, f"{REMOTE_DIR}/{MISS_NAME}", same_size)
    loc_fail = add_unknown_loc(ctx, f_fail, account_id, f"{FAIL_DIR}/x.txt", same_size)
    locs = {"same": loc_same, "mis": loc_mis, "miss": loc_miss, "fail": loc_fail}

    # 3) reconcile 只读核查
    print("\n[3] reconcile_unfinished_uploads 只读核查")
    report = {r["location_id"]: r for r in ctx.upload.reconcile_unfinished_uploads()}
    expected = {
        "same": "same_size", "mis": "size_mismatch",
        "miss": "missing", "fail": "check_failed",
    }
    conclusions = {}
    for key, loc_id in locs.items():
        r = report[loc_id]
        conclusions[key] = r["conclusion"]
        print(f"  {key:5s} {r['path']:32s} -> {r['conclusion']:14s} remote_size={r['remote_size']}")
    recon_ok = all(conclusions[k] == expected[k] for k in expected)
    print("  四结论符合预期:", "通过" if recon_ok else "未通过")

    # 4) 幂等复核 reverify：仅 same_size 过 SHA256 才登记 verified
    print("\n[4] reverify_unfinished 幂等复核")
    reverify = {}
    for key, loc_id in locs.items():
        res = ctx.upload.reverify_unfinished(loc_id)
        reverify[key] = res["conclusion"]
        print(f"  {key:5s} -> {res['conclusion']}")

    def state_of(loc_id: str):
        with ctx.db.session() as s:
            loc = s.get(FileLocation, loc_id)
            return loc.state, loc.upload_state

    states = {k: state_of(v) for k, v in locs.items()}
    for k, (st, up) in states.items():
        print(f"  状态 {k:5s} state={st} upload_state={up}")

    same_verified = states["same"] == ("verified", "verified")
    others_not_verified = all(
        states[k] != ("verified", "verified") for k in ("mis", "miss", "fail"))
    print("  same 过 SHA256 后登记 verified:", "通过" if same_verified else "未通过")
    print("  其余不冒 verified:", "通过" if others_not_verified else "未通过")

    # 5) 不覆盖远端、不删本地唯一副本
    fp_same_after = fingerprint(SAME_NAME)
    fp_short_after = fingerprint(SHORT_NAME)
    remote_untouched = fp_same_before == fp_same_after and fp_short_before == fp_short_after
    local_kept = (WORK / "f_same.txt").exists() and same_local.exists()
    print("\n[5] 副作用校验")
    print("  远端对象未被覆盖:", "通过" if remote_untouched else f"未通过 {fp_same_before}->{fp_same_after}")
    print("  本地唯一副本保留:", "通过" if local_kept else "未通过")

    # 6) 清理本次自建远端对象
    print("\n[6] 清理本次自建远端对象")
    for name in (SAME_NAME, SHORT_NAME):
        try:
            raw.delete(f"{REMOTE_DIR}/{name}")
            print("  已删:", f"{REMOTE_DIR}/{name}")
        except CloudreveAPIError as e:
            print("  删除失败:", e)
    try:
        raw.delete(REMOTE_DIR)
        print("  已删目录:", REMOTE_DIR)
    except CloudreveAPIError as e:
        print("  目录删除失败:", e)

    print("\n[7] 结论")
    overall = recon_ok and same_verified and others_not_verified and remote_untouched and local_kept
    print("  reconcile 四结论:", "通过" if recon_ok else "未通过")
    print("  复核口径(不凭尺寸冒 verified):", "通过" if same_verified and others_not_verified else "未通过")
    print("  未覆盖远端/未删本地:", "通过" if remote_untouched and local_kept else "未通过")
    print("  总体:", "通过" if overall else "未通过")

    raw.logout()
    print("\nUNKNOWN E2E DONE")
    return 0 if overall else 1


if __name__ == "__main__":
    raise SystemExit(main())
