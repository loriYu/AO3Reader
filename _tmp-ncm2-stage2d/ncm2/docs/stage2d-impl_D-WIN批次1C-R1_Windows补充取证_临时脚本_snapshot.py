"""D-WIN 1C 补充取证临时脚本副本（桌面受控文件 ACL 文本快照；入库仅作取证追溯）。"""
from __future__ import annotations

import os
import secrets
import subprocess
import sys
from pathlib import Path

from ncm2.security.win_acl import (
    open_exclusive_secret_file,
    write_secret_file,
    close_secret_file,
    verify_or_restrict_exclusive_acl_handle,
    assert_windows_owner_exclusive_acl,
)

DESKTOP = Path(os.environ["DWIN1C_DESKTOP"])
desk_dir = DESKTOP / ("dwin1c-acl-snap-" + secrets.token_hex(4))
f = desk_dir / "secret.bin"


def icacls(target: str) -> str:
    r = subprocess.run(["icacls", target], capture_output=True, text=True)
    return r.stdout.strip() + ("\n" + r.stderr.strip() if r.stderr.strip() else "")


try:
    desk_dir.mkdir(parents=True, exist_ok=False)
    h = open_exclusive_secret_file(str(f))
    try:
        write_secret_file(h, b"snap-payload-0123456789")
        verify_or_restrict_exclusive_acl_handle(h)
    finally:
        close_secret_file(h)
    assert_windows_owner_exclusive_acl(str(f))
    print(f"[SNAP] 桌面受控文件: {f}")
    print("[SNAP] icacls 文件 ACL:")
    print(icacls(str(f)))
    print("[SNAP] icacls 桌面父目录(取证后, 应仍全为继承 I):")
    print(icacls(str(DESKTOP)))
    print("SNAP_OK=True")
except Exception:
    import traceback
    traceback.print_exc()
    print("SNAP_OK=False")
    sys.exit(1)
finally:
    if f.exists():
        who = subprocess.run(["whoami"], capture_output=True, text=True).stdout.strip()
        subprocess.run(["icacls", str(f), "/grant", f"{who}:F"],
                       capture_output=True, text=True)
        os.remove(str(f))
    if desk_dir.exists():
        import shutil
        shutil.rmtree(desk_dir, ignore_errors=False)
    print(f"[SNAP] 专用目录已清理: {not desk_dir.exists()}")
