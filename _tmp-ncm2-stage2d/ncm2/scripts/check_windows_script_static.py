#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Linux 隔离环境下对 Run-WindowsVerify.ps1 的静态结构/清单/路径/危险操作检查。

限制（如实标注）：本环境未安装 PowerShell 解析器，不做 AST/语法解析；
本脚本只做文本级与文件清单级核对，不能证明脚本在 Windows 上可正确运行，
不得把本检查冒充 Windows 实测。

退出码：0=静态检查未发现阻断项；1=发现阻断项。
"""
import json
import re
import shutil
import sys
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
PS1 = ROOT / "scripts" / "Run-WindowsVerify.ps1"
TESTS = ROOT / "tests"
EXPECTED_BASELINE = "1be266b65994f04c499dcf83f216d40d58144ac5"

# 危险关键词：命中即视为需人工复核（测试文件名等白名单除外）
DANGER = [
    "lansod", "bifen", "pan.lansod", "onedrive_token",
    "F:\\NCM\\data", "git push", "git push origin",
    "Set-ExecutionPolicy", "Invoke-WebRequest", "curl ",
]

# 测试文件名中允许出现的业务词（upload/download/delete 等是测试名，不是脚本动作）
WHITELIST_FILE_NAME_MARKERS = ("upload", "download", "delete", "archive", "vault", "backup")


def main() -> int:
    results = []
    text = PS1.read_text(encoding="utf-8")

    def check(name: str, ok: bool, detail: str):
        results.append((name, ok, detail))

    # 1. 基线 SHA
    m = re.search(r"\$BaselineSha\s*=\s*'([0-9a-f]{40})'", text)
    check("默认基线 SHA 等于任务书固定值",
          bool(m) and m.group(1) == EXPECTED_BASELINE,
          f"期望 {EXPECTED_BASELINE}；实测 {m.group(1) if m else '<未解析>'}")

    # 2. 分组清单与 tests 实际文件一致性
    actual = {p.name for p in TESTS.glob("test_*.py")}
    listed = set(re.findall(r"'(test_[a-z0-9_]+\.py)'", text))
    missing = sorted(actual - listed)
    extra = sorted(listed - actual)
    check("分组清单覆盖全部实际测试文件", not missing, f"缺失 {missing}")
    check("分组清单无多余文件名", not extra, f"多余 {extra}")

    # 3. pytest 调用形式：必须 `python -m pytest`，不得把 -m pytest 放进 pytestArgs
    check("pytest 以解释器 -m pytest 调用",
          "-m pytest" in text and "Add('-m')" not in text and "Add('pytest')" not in text,
          "调用行应为 `& $venvPy -m pytest @pytestArgs`")
    check("不存在旧的裸 `$venvPy @pytestArgs` 调用",
          "$venvPy @pytestArgs" not in text, "旧调用已移除")

    # 4. 危险操作扫描
    # 凭据清除段：foreach 待清除变量名数组 + Remove-Item "Env:$cred" 行，属主动删除残留凭据，不算使用凭据。
    cleanup_marker = ("NCM_CLOUD_TOKEN", "NCM_BARE_TOKEN", "ONEDRIVE_TOKEN",
                      "BIFENGLY_SECRET", "WEBDAV_PASSWORD")
    hits = []
    for line_no, line in enumerate(text.splitlines(), 1):
        low = line.lower()
        is_cleanup_line = ("foreach ($cred in" in line) or ('Remove-Item "Env:' in line)
        for kw in DANGER:
            if kw.lower() in low:
                # 白名单：纯测试文件名行
                stripped = line.strip()
                if stripped.startswith("'test_") and any(t in stripped.lower() for t in WHITELIST_FILE_NAME_MARKERS):
                    continue
                # 白名单：凭据主动清除段（变量名出现在清除数组或移除行）
                if is_cleanup_line and any(c.lower() in low for c in cleanup_marker):
                    continue
                hits.append((line_no, kw, stripped))
    check("无云端凭据/正式库路径/推送/外网请求等危险动作", not hits,
          "命中: " + "; ".join(f"L{n} {k}" for n, k, _ in hits) if hits else "无")

    # 5. 隔离变量：临时库 / offscreen / 清凭据
    for var, label in [("NCM2_DATA_DIR", "隔离临时数据根"),
                       ("QT_QPA_PLATFORM", "Qt 离屏"),
                       ("PYTHONPATH", "src 路径注入")]:
        check(f"设置 {label} ({var})", f"$env:{var}" in text, f"含 {var}")
    check("显式清除云端凭据环境变量", "Remove-Item \"Env:" in text, "清除残留 token/secret 变量")

    # 6. 路径均经 Join-Path，不拼接硬编码绝对临时路径
    check("临时目录使用 Join-Path 拼接", "Join-Path $env:TEMP" in text, "WorkRoot 落在用户 TEMP")

    # 7. 退出码定义齐全
    for code in ["exit 2", "exit 3", "exit 4"]:
        check(f"存在阻断退出码 {code}", code in text, code)

    # 8. 本环境 PowerShell 可用性（限制标注）
    pwsh = shutil.which("pwsh") or shutil.which("powershell")
    check("环境内是否有 PowerShell 解析器（仅记录限制）", True,
          f"{'有: ' + pwsh if pwsh else '无 pwsh/powershell，未做 AST 语法解析'}")

    # 输出
    print("=== NCM 2.0 Windows 验证脚本 · Linux 静态检查 ===")
    print(f"脚本: {PS1}")
    print(f"基线: {EXPECTED_BASELINE}")
    print(f"PowerShell 解析器: {'有' if pwsh else '无（未做语法/AST 解析，不冒充 Windows 实测）'}")
    print()
    failed = False
    for name, ok, detail in results:
        tag = "PASS" if ok else "FAIL"
        if not ok:
            failed = True
        print(f"[{tag}] {name} — {detail}")

    print()
    print(f"分组测试文件数: {len(listed)}；实际 tests/test_*.py: {len(actual)}")
    print("结论: " + ("静态检查未发现阻断项（仍需 Windows 本机实跑验证）" if not failed else "存在阻断项，需先修正"))

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
