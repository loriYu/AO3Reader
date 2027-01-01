"""D-WIN 1C-R1 最后两项定向补证临时脚本副本（不构成产品代码；入库仅作取证追溯）。

段一 DPAPI 默认路径选择分支：
  - 进程内把 LOCALAPPDATA 重定向到专用隔离目录；
  - 不传 fallback_dir 直接实例化 WindowsCredentialStoreAdapter()；
  - 证明 _state_dir() 指向隔离目录\\NCM2，而非真实生产目录；
  - 在隔离路径完成真实 DPAPI 往返 + 篡改 fail-closed；
  - 核查无替代密钥、无文件兜底退化、未触碰生产 signing.bin；
  - finally 恢复环境变量并清理隔离目录。

段二 ACL 非允许主体访问位分支：
  - 仅 Everyone 只读、BUILTIN Users 只写两个反例；
  - 记录 SID、ACE 类型、原始 AccessMask、复刻判定命中的源码拒绝分支；
  - 必须命中“非允许主体访问位”检查（win_acl.py 554-556），而非高危位检查（549-552）；
  - 若命中高危位分支，立即标记停止，不修改源码、不扩大测试。

隔离红线：不触碰生产 signing.bin；不连 DB/云端；不改源码/测试/配置；
不做第二账户、跨机器、多人或企业级测试。
"""
from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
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
    _current_process_sid,
    _well_known_admins_sid,
    _sid_equal,
    _get_security_descriptor,
    _iter_allowed_aces,
    _kernel32,
    _FORBIDDEN_MASK,
    _ACCESS_MASK,
    ACCESS_ALLOWED_ACE_TYPE,
)

TEMP = Path(os.environ["TEMP"])
DESKTOP = Path(os.environ["DWIN1C2_DESKTOP"])

# 具体访问位（非 generic 高位），避免 generic 映射干扰分支归属判定。
FILE_READ_DATA = 0x0001
FILE_WRITE_DATA = 0x0002


def line(tag: str, msg: str) -> None:
    print(f"[{tag}] {msg}", flush=True)


def sid_to_string(sid) -> str:
    adv = ctypes.WinDLL("advapi32")
    adv.ConvertSidToStringSidW.restype = wintypes.BOOL
    adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    out = ctypes.c_wchar_p()
    ok = adv.ConvertSidToStringSidW(sid, ctypes.byref(out))
    if not ok:
        return "<SID-转换失败>"
    return out.value


# --------------------------------------------------------------------------- #
# 段一：DPAPI 默认路径选择分支（重定向 LOCALAPPDATA，不传 fallback_dir）
# --------------------------------------------------------------------------- #
dpapi_ok = False
iso_root: Path | None = None
orig_appdata = os.environ.get("LOCALAPPDATA", "").strip()
prod_ncm2 = Path(orig_appdata) / "NCM2"
prod_sealed = prod_ncm2 / "ncm2_signing.bin"
prod_before = (prod_sealed.exists(), prod_sealed.stat().st_size if prod_sealed.exists() else None,
               prod_sealed.stat().st_mtime_ns if prod_sealed.exists() else None)

print("\n===== 段一 DPAPI 默认路径分支 =====", flush=True)
try:
    iso_root = TEMP / ("dwin1c2-appdata-" + secrets.token_hex(4))
    iso_root.mkdir(parents=True, exist_ok=False)

    # 进程内重定向 LOCALAPPDATA；适配器不传 fallback_dir，走默认环境变量分支。
    os.environ["LOCALAPPDATA"] = str(iso_root)

    # 模拟生产条件：%LOCALAPPDATA%/NCM2 目录在真实环境已存在；取证隔离目录需先建 NCM2 子目录。
    (iso_root / "NCM2").mkdir(parents=True, exist_ok=False)

    a1 = WindowsCredentialStoreAdapter()  # fallback_dir / fallback_enabled 均取默认
    state_dir = a1._state_dir()
    expect_dir = iso_root / "NCM2"
    line("DPAPI", f"重定向后 LOCALAPPDATA={iso_root}")
    line("DPAPI", f"_state_dir() = {state_dir}")
    line("DPAPI", f"期望(隔离目录/NCM2) = {expect_dir}")
    line("DPAPI", f"真实生产 NCM2 目录(不得写入) = {prod_ncm2}")
    assert state_dir == expect_dir, "_state_dir() 未指向隔离目录下的 NCM2"
    assert state_dir != prod_ncm2, "_state_dir() 误指向真实生产目录"
    line("DPAPI", "路径分支断言 PASS：默认路径落在隔离目录/NCM2，非生产目录")

    m1 = a1.load()
    line("DPAPI", f"首次生成+DPAPI 密封: issuer={m1.issuer_ref[:8]} "
                  f"key={m1.key_id[:8]} secret12={m1.secret.hex()[:12]}")

    a2 = WindowsCredentialStoreAdapter()
    m2 = a2.load()
    same = (m2.secret, m2.issuer_ref, m2.key_id, m2.format_version) == (
        m1.secret, m1.issuer_ref, m1.key_id, m1.format_version)
    line("DPAPI", f"新实例重读解封一致(真实往返): {same}")
    assert same, "重读材料与首次生成不一致"

    sealed_path = expect_dir / "ncm2_signing.bin"
    assert sealed_path.exists(), "密封块未落在隔离目录/NCM2"
    bak_path = expect_dir / "ncm2_signing.bin.bak"
    raw = sealed_path.read_bytes()
    bak_path.write_bytes(raw)
    rec = json.loads(raw.decode("utf-8"))
    sealed = base64.b64decode(rec["sealed_b64"])
    tampered = bytes([sealed[0] ^ 0xFF]) + sealed[1:]
    rec["sealed_b64"] = base64.b64encode(tampered).decode("ascii")
    sealed_path.write_text(json.dumps(rec), encoding="utf-8")
    line("DPAPI", f"已对隔离路径密封块首字节 XOR 篡改: {sealed_path}")

    a3 = WindowsCredentialStoreAdapter()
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

    files = sorted(p.name for p in expect_dir.iterdir())
    has_fallback = (expect_dir / "signing_material.json").exists()
    effective_is_self = a3._effective_store is a3
    line("DPAPI", f"隔离目录文件清单: {files}")
    line("DPAPI", f"未生成兜底材料 signing_material.json: {not has_fallback}")
    line("DPAPI", f"生效后端未退化(_effective_store is self): {effective_is_self}")
    assert not has_fallback, "失败后出现文件兜底材料"
    assert effective_is_self, "失败后生效后端退化为其他后端"

    sealed_path.write_bytes(bak_path.read_bytes())
    a4 = WindowsCredentialStoreAdapter()
    m4 = a4.load()
    restored = (m4.secret, m4.issuer_ref, m4.key_id) == (m1.secret, m1.issuer_ref, m1.key_id)
    line("DPAPI", f"恢复备份后材料可读回一致: {restored}")
    assert restored, "恢复备份后材料不一致"

    # 生产密封块前后一致性核查
    prod_after = (prod_sealed.exists(),
                  prod_sealed.stat().st_size if prod_sealed.exists() else None,
                  prod_sealed.stat().st_mtime_ns if prod_sealed.exists() else None)
    line("DPAPI", f"生产密封块 前后(存在,字节,时间戳): before={prod_before} after={prod_after}")
    assert prod_before == prod_after, "生产 signing.bin 在段一被改动"
    dpapi_ok = True
    line("DPAPI", "段一结论: PASS")
except Exception:
    line("DPAPI", "段一结论: FAIL")
    traceback.print_exc()
finally:
    os.environ["LOCALAPPDATA"] = orig_appdata
    line("DPAPI", f"已恢复 LOCALAPPDATA 环境变量: {os.environ.get('LOCALAPPDATA')}")
    if iso_root is not None and iso_root.exists():
        shutil.rmtree(iso_root, ignore_errors=False)
        line("DPAPI", f"隔离 appdata 目录已清理: {not iso_root.exists()}")


# --------------------------------------------------------------------------- #
# 段二：ACL 非允许主体访问位分支（Everyone 只读 / Users 只写）
# --------------------------------------------------------------------------- #
dacl_ok = False
desk_dir: Path | None = None
branch_stop = False

FORBIDDEN_HINT = "删除 / 改权限 / 改所有权"
ACCESS_HINT = "非允许主体持有访问权限"


def classify_ace(mask, sid, current, admins):
    """复刻 _assert_exclusive_on_handle 547-556 判定，返回 (归属, 命中分支)。"""
    if _sid_equal(sid, current) or _sid_equal(sid, admins):
        if mask & _FORBIDDEN_MASK:
            return "owner/admins", "BRANCH-1 高危位(DELETE/WRITE_DAC/WRITE_OWNER)"
        return "owner/admins", "allowed-owner(未命中高危位)"
    if mask & _ACCESS_MASK:
        return "non-allowed", "BRANCH-2 非允许主体访问位"
    return "non-allowed", "non-allowed(未命中访问位)"


print("\n===== 段二 ACL 非允许主体访问位分支 =====", flush=True)
try:
    desk_dir = DESKTOP / ("dwin1c2-acl-" + secrets.token_hex(4))
    desk_dir.mkdir(parents=True, exist_ok=False)
    line("DACL", f"桌面专用随机目录: {desk_dir}")

    current = _current_process_sid()
    admins = _well_known_admins_sid()
    line("DACL", f"当前用户 SID: {sid_to_string(current)}")
    line("DACL", f"Administrators SID: {sid_to_string(admins)}")

    # 基线：受控文件创建时 DACL 复查通过
    happy = desk_dir / "happy.bin"
    h = open_exclusive_secret_file(str(happy))
    try:
        write_secret_file(h, b"dwin1c2-happy-payload-0123456789")
        verify_or_restrict_exclusive_acl_handle(h)
    finally:
        close_secret_file(h)
    assert_windows_owner_exclusive_acl(str(happy))
    line("DACL", f"基线受控文件复查通过: {happy}")

    cases = [
        ("Everyone 只读", WinWorldSid, FILE_READ_DATA, "0x0001 FILE_READ_DATA"),
        ("BUILTIN Users 只写", WinBuiltinUsersSid, FILE_WRITE_DATA, "0x0002 FILE_WRITE_DATA"),
    ]

    for label, kind, mask, mask_desc in cases:
        f = desk_dir / ("case_" + label.split()[0].lower() + ".bin")
        h = open_exclusive_secret_file(str(f))
        try:
            write_secret_file(h, b"x")
            # 与基线 happy.bin 一致：句柄存活期内复核，未落地则收紧兜底并二次复核。
            verify_or_restrict_exclusive_acl_handle(h)
        finally:
            close_secret_file(h)
        assert_windows_owner_exclusive_acl(str(f))
        add_well_known_allowed_ace(str(f), kind, mask)

        owner, dacl, sd, handle = _get_security_descriptor(str(f))
        print(f"\n--- 反例: {label} | 反例 mask={mask_desc} ---", flush=True)
        branch_hits = []
        try:
            for ace_mask, ace_sid in _iter_allowed_aces(dacl):
                who, branch = classify_ace(ace_mask, ace_sid, current, admins)
                print(f"  ACE: type=ACCESS_ALLOWED(0x00) sid={sid_to_string(ace_sid)} "
                      f"mask=0x{ace_mask:08X} 归属={who} 判定={branch}", flush=True)
                branch_hits.append(branch)
        finally:
            _kernel32().CloseHandle(handle)
            _kernel32().LocalFree(sd)

        err = None
        try:
            assert_windows_owner_exclusive_acl(str(f))
        except WindowsAclError as exc:
            err = f"{type(exc).__name__}: {exc}"
        line("DACL", f"{label} 断言异常: {err or '未拒绝(FAIL)'}")
        assert err, f"{label} ACE 未被拒绝"

        if FORBIDDEN_HINT in err:
            branch_stop = True
            line("DACL", f"!! {label} 命中高危位分支(BRANCH-1)，按指令停止：{err}")
            break
        if ACCESS_HINT in err and any("BRANCH-2" in b for b in branch_hits):
            line("DACL", f"{label} 命中 BRANCH-2 非允许主体访问位分支，PASS")
        else:
            branch_stop = True
            line("DACL", f"!! {label} 分支归属无法确认为 BRANCH-2，按指令停止：{err}")
            break

    if not branch_stop:
        dacl_ok = True
        line("DACL", "段二结论: PASS")
except Exception:
    line("DACL", "段二结论: FAIL")
    traceback.print_exc()
finally:
    if desk_dir is not None and desk_dir.exists():
        try:
            shutil.rmtree(desk_dir, ignore_errors=False)
        except PermissionError:
            # 受控 ACE 不含 DELETE 位；按属主授权后删除（仅本轮自建临时文件）。
            import subprocess
            who = subprocess.run(["whoami"], capture_output=True, text=True).stdout.strip()
            subprocess.run(["icacls", str(desk_dir), "/grant", f"{who}:F"],
                           capture_output=True, text=True)
            shutil.rmtree(desk_dir, ignore_errors=True)
        line("DACL", f"桌面专用目录已清理: {not desk_dir.exists()}")

print("\n===== 汇总 =====", flush=True)
print(f"DPAPI_OK={dpapi_ok}", flush=True)
print(f"DACL_OK={dacl_ok}", flush=True)
print(f"BRANCH_STOP={branch_stop}", flush=True)
sys.exit(0 if (dpapi_ok and dacl_ok and not branch_stop) else 1)
