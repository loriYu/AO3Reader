"""D-WIN 1C 补充取证临时脚本副本（不构成产品代码；入库仅作取证追溯）。

段一 DPAPI：独立 TEMP 目录内真实 CryptProtectData/CryptUnprotectData 往返；
            篡改临时密封块复制品后真实解封 fail-closed；核查无替代密钥/无兜底退化/未覆盖原始材料。
段二 DACL ：桌面专用随机目录内创建时受控 DACL 生效复查通过；Everyone/Users 反例拒绝。

隔离红线：不触碰生产 %LOCALAPPDATA%/NCM2/ncm2_signing.bin；不连 DB/云端；不改源码/测试/配置。
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import shutil
import sys
import traceback
from pathlib import Path

assert sys.platform == "win32", "本取证脚本仅在 Windows 实机运行"

from ncm2.security.signing import (  # noqa: E402
    WindowsCredentialStoreAdapter,
    SigningStoreUnavailableError,
)
from ncm2.security.win_acl import (  # noqa: E402
    WindowsAclError,
    open_exclusive_secret_file,
    write_secret_file,
    close_secret_file,
    verify_or_restrict_exclusive_acl_handle,
    assert_windows_owner_exclusive_acl,
    add_well_known_allowed_ace,
    WinWorldSid,
    WinBuiltinUsersSid,
)

TEMP = Path(os.environ["TEMP"])
DESKTOP = Path(os.environ["DWIN1C_DESKTOP"])
FILE_GENERIC_READ = 0x120089
FILE_GENERIC_WRITE = 0x120116


def line(tag: str, msg: str) -> None:
    print(f"[{tag}] {msg}", flush=True)


dpapi_dir: Path | None = None
desk_dir: Path | None = None
dpapi_ok = False
dacl_ok = False

# --------------------------------------------------------------------------- #
# 段一：DPAPI 真实持久化路径补充取证（TEMP 独立临时目录）
# --------------------------------------------------------------------------- #
print("\n===== 段一 DPAPI =====", flush=True)
try:
    dpapi_dir = TEMP / ("dwin1c-dpapi-" + secrets.token_hex(4))
    dpapi_dir.mkdir(parents=True, exist_ok=False)
    prod_dir = Path(os.environ.get("LOCALAPPDATA", "").strip()) / "NCM2"
    line("DPAPI", f"独立临时密封块目录: {dpapi_dir}")
    line("DPAPI", f"应用默认生产存储路径(本轮不得写入): {prod_dir}")
    line("DPAPI", f"临时目录与生产路径不同: {dpapi_dir != prod_dir}")
    assert dpapi_dir != prod_dir, "临时目录不得等于生产路径"

    a1 = WindowsCredentialStoreAdapter(fallback_dir=dpapi_dir)
    m1 = a1.load()
    line("DPAPI", f"首次生成+DPAPI 密封: issuer={m1.issuer_ref[:8]} "
                  f"key={m1.key_id[:8]} secret12={m1.secret.hex()[:12]}")

    a2 = WindowsCredentialStoreAdapter(fallback_dir=dpapi_dir)
    m2 = a2.load()
    same_roundtrip = (
        (m2.secret, m2.issuer_ref, m2.key_id, m2.format_version)
        == (m1.secret, m1.issuer_ref, m1.key_id, m1.format_version)
    )
    line("DPAPI", f"新实例重读解封一致(真实往返): {same_roundtrip}")
    assert same_roundtrip, "重读材料与首次生成不一致"

    sealed_path = dpapi_dir / "ncm2_signing.bin"
    bak_path = dpapi_dir / "ncm2_signing.bin.bak"
    raw = sealed_path.read_bytes()
    bak_path.write_bytes(raw)
    rec = json.loads(raw.decode("utf-8"))
    sealed = base64.b64decode(rec["sealed_b64"])
    tampered = bytes([sealed[0] ^ 0xFF]) + sealed[1:]
    rec["sealed_b64"] = base64.b64encode(tampered).decode("ascii")
    sealed_path.write_text(json.dumps(rec), encoding="utf-8")
    line("DPAPI", f"已对临时密封块复制品首字节 XOR 篡改: {sealed_path}")

    a3 = WindowsCredentialStoreAdapter(fallback_dir=dpapi_dir)
    probe_err = None
    try:
        a3.read_existing()
    except SigningStoreUnavailableError as exc:
        probe_err = f"{type(exc).__name__}: {exc}"
    line("DPAPI", f"篡改后 read_existing fail-closed: {'PASS' if probe_err else 'FAIL'} "
                  f"{probe_err or '未拒绝'}")
    assert probe_err, "篡改密封块未被 read_existing 拒绝"

    load_err = None
    try:
        a3.load()
    except SigningStoreUnavailableError as exc:
        load_err = f"{type(exc).__name__}: {exc}"
    line("DPAPI", f"篡改后 load fail-closed: {'PASS' if load_err else 'FAIL'} "
                  f"{load_err or '未拒绝'}")
    assert load_err, "篡改密封块未被 load 拒绝"

    files = sorted(p.name for p in dpapi_dir.iterdir())
    has_fallback = (dpapi_dir / "signing_material.json").exists()
    effective_is_self = a3._effective_store is a3
    line("DPAPI", f"目录内文件清单: {files}")
    line("DPAPI", f"未生成兜底材料 signing_material.json: {not has_fallback}")
    line("DPAPI", f"生效后端未退化(_effective_store is self): {effective_is_self}")
    assert not has_fallback, "失败后出现了文件兜底材料"
    assert effective_is_self, "失败后生效后端退化为其他后端"

    sealed_path.write_bytes(bak_path.read_bytes())
    a4 = WindowsCredentialStoreAdapter(fallback_dir=dpapi_dir)
    m4 = a4.load()
    restored = (m4.secret, m4.issuer_ref, m4.key_id) == (m1.secret, m1.issuer_ref, m1.key_id)
    line("DPAPI", f"恢复原始备份后材料可读回一致: {restored}")
    assert restored, "恢复备份后材料不一致"
    dpapi_ok = True
    line("DPAPI", "段一结论: PASS")
except Exception:
    line("DPAPI", "段一结论: FAIL")
    traceback.print_exc()

# --------------------------------------------------------------------------- #
# 段二：DACL 桌面专用随机目录补充取证
# --------------------------------------------------------------------------- #
print("\n===== 段二 DACL =====", flush=True)
try:
    desk_dir = DESKTOP / ("dwin1c-acl-" + secrets.token_hex(4))
    desk_dir.mkdir(parents=True, exist_ok=False)
    line("DACL", f"桌面专用随机目录: {desk_dir}")

    happy = desk_dir / "secret.bin"
    h = open_exclusive_secret_file(str(happy))
    try:
        write_secret_file(h, b"dwin1c-probe-payload-0123456789")
        verify_or_restrict_exclusive_acl_handle(h)
    finally:
        close_secret_file(h)
    assert_windows_owner_exclusive_acl(str(happy))
    line("DACL", f"创建时受控 DACL 生效并复查通过: {happy}")

    b1 = desk_dir / "bad_everyone_read.bin"
    h = open_exclusive_secret_file(str(b1))
    try:
        write_secret_file(h, b"x")
    finally:
        close_secret_file(h)
    add_well_known_allowed_ace(str(b1), WinWorldSid, FILE_GENERIC_READ)
    err1 = None
    try:
        assert_windows_owner_exclusive_acl(str(b1))
    except WindowsAclError as exc:
        err1 = f"{type(exc).__name__}: {exc}"
    line("DACL", f"反例 Everyone 允许读被拒绝: {'PASS' if err1 else 'FAIL'} {err1 or ''}")
    assert err1, "Everyone 读 ACE 未被拒绝"

    b2 = desk_dir / "bad_users_write.bin"
    h = open_exclusive_secret_file(str(b2))
    try:
        write_secret_file(h, b"y")
    finally:
        close_secret_file(h)
    add_well_known_allowed_ace(str(b2), WinBuiltinUsersSid, FILE_GENERIC_WRITE)
    err2 = None
    try:
        assert_windows_owner_exclusive_acl(str(b2))
    except WindowsAclError as exc:
        err2 = f"{type(exc).__name__}: {exc}"
    line("DACL", f"反例 Users 允许写被拒绝: {'PASS' if err2 else 'FAIL'} {err2 or ''}")
    assert err2, "Users 写 ACE 未被拒绝"

    dacl_ok = True
    line("DACL", "段二结论: PASS")
except Exception:
    line("DACL", "段二结论: FAIL")
    traceback.print_exc()
finally:
    # 桌面专用目录必须本轮清理；DPAPI 临时目录留待 PowerShell 复核后清理。
    if desk_dir is not None and desk_dir.exists():
        shutil.rmtree(desk_dir, ignore_errors=False)
        line("DACL", f"桌面专用目录已清理: {not desk_dir.exists()}")

print("\n===== 汇总 =====", flush=True)
print(f"DPAPI_OK={dpapi_ok}", flush=True)
print(f"DACL_OK={dacl_ok}", flush=True)
print(f"DPAPI_DIR={dpapi_dir}", flush=True)
sys.exit(0 if (dpapi_ok and dacl_ok) else 1)
