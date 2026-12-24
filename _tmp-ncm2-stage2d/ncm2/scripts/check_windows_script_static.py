#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Run-WindowsVerify.ps1 静态检查 + AST 语法解析 + 隔离/完整性/清理边界回归用例。

检查分层：
  A. 文本/清单级：基线 SHA、分组清单一致性、pytest 调用形式、隔离变量、危险动作扫描。
  B. 防护规则级：结果隔离（RunId 专属目录、只读本轮汇总）、工作区完整性
     （status --porcelain 阻断、不 reset/clean）、清理边界（安全根、标记、链接类型）、
     日志完整性（追加写、起止时间、退出码、堆栈）。
  C. AST 语法解析：环境提供 pwsh 时用 Parser API 解析主脚本与回归脚本，收集 ParseErrors；
     找不到 pwsh 则如实标注“未完成 AST 解析”，不声称语法验证通过。
  D. 行为回归：pwsh 可用时执行 test_windows_verify_isolation.ps1，断言隔离/完整性/边界行为。

本检查不运行 NCM 业务测试，不连接云盘，不接触正式书库；文本/静态结果不冒充 Windows 实测。

退出码：0=未发现阻断项；1=存在阻断项。
"""
import os
import re
import shutil
import subprocess
import sys
import pathlib
import json

ROOT = pathlib.Path(__file__).resolve().parent.parent
PS1 = ROOT / "scripts" / "Run-WindowsVerify.ps1"
REGRESS = ROOT / "scripts" / "test_windows_verify_isolation.ps1"
TESTS = ROOT / "tests"
EXPECTED_BASELINE = "1be266b65994f04c499dcf83f216d40d58144ac5"

DANGER = [
    "lansod", "bifen", "pan.lansod", "onedrive_token",
    "F:\\NCM\\data", "git push", "Set-ExecutionPolicy",
    "Invoke-WebRequest", "curl ",
]
WHITELIST_FILE_NAME_MARKERS = ("upload", "download", "delete", "archive", "vault", "backup")

# 禁止的仓库破坏性操作（主脚本不得静默 reset/clean/强制覆盖）
FORBIDDEN_REPO_OPS = ["git reset", "git clean", "checkout --force", "checkout -f", "git stash"]


def find_pwsh():
    return os.environ.get("PWSH") or shutil.which("pwsh") or shutil.which("powershell")


def ast_parse(pwsh: str, path: pathlib.Path):
    """返回 (ok, errors[list[str]])。无法调用时返回 (None, ['<unavailable>'])。"""
    if not pwsh:
        return None, ["无 PowerShell 解析器，未做 AST 解析"]
    ps = (
        "$e=$null; [System.Management.Automation.Language.Parser]::ParseFile("
        f"'{path}',[ref]$null,[ref]$e) | Out-Null;"
        "if($e){ $e | ForEach-Object { '{0}: {1}' -f $_.Extent.StartLineNumber, $_.Message } }"
    )
    try:
        p = subprocess.run([pwsh, "-NoProfile", "-Command", ps],
                           capture_output=True, text=True, timeout=60)
        errs = [ln for ln in (p.stdout + p.stderr).splitlines() if ln.strip()]
        return (len(errs) == 0), errs
    except Exception as e:  # noqa: BLE001
        return None, [f"AST 调用异常: {e}"]


def run_regress(pwsh: str):
    if not pwsh:
        return None, "无 pwsh，行为回归未执行"
    try:
        p = subprocess.run([pwsh, "-NoProfile", "-File", str(REGRESS)],
                          capture_output=True, text=True, timeout=120)
        out = (p.stdout or "") + (p.stderr or "")
        return (p.returncode == 0), out.strip()
    except Exception as e:  # noqa: BLE001
        return None, f"回归调用异常: {e}"


def main() -> int:
    results = []
    text = PS1.read_text(encoding="utf-8")

    def check(name: str, ok, detail: str):
        results.append((name, ok, detail))

    # A1. 基线 SHA
    m = re.search(r"\$BaselineSha\s*=\s*'([0-9a-f]{40})'", text)
    check("默认基线 SHA 等于任务书固定值",
          bool(m) and m.group(1) == EXPECTED_BASELINE,
          f"期望 {EXPECTED_BASELINE}；实测 {m.group(1) if m else '<未解析>'}")

    # A2. 分组清单一致性
    actual = {p.name for p in TESTS.glob("test_*.py")}
    listed = set(re.findall(r"'(test_[a-z0-9_]+\.py)'", text))
    check("分组清单覆盖全部实际测试文件", not (actual - listed), f"缺失 {sorted(actual - listed)}")
    check("分组清单无多余文件名", not (listed - actual), f"多余 {sorted(listed - actual)}")

    # A3. pytest 调用形式
    check("pytest 以解释器 -m pytest 调用",
          "-m pytest" in text and "Add('-m')" not in text,
          "调用行应为 `& $venvPy -m pytest @pytestArgs`")
    check("不存在旧的裸 `$venvPy @pytestArgs` 调用", "$venvPy @pytestArgs" not in text, "旧调用已移除")

    # A4. 危险动作扫描
    cleanup_marker = ("NCM_CLOUD_TOKEN", "NCM_BARE_TOKEN", "ONEDRIVE_TOKEN",
                      "BIFENGLY_SECRET", "WEBDAV_PASSWORD")
    hits = []
    for line_no, line in enumerate(text.splitlines(), 1):
        low = line.lower()
        is_cleanup = ("foreach ($cred in" in line) or ('Remove-Item "Env:' in line)
        for kw in DANGER:
            if kw.lower() in low:
                stripped = line.strip()
                if stripped.startswith("'test_") and any(t in stripped.lower() for t in WHITELIST_FILE_NAME_MARKERS):
                    continue
                if is_cleanup and any(c.lower() in low for c in cleanup_marker):
                    continue
                hits.append((line_no, kw, stripped))
    check("无云端凭据/正式库路径/推送/外网请求等危险动作", not hits,
          "命中: " + "; ".join(f"L{n} {k}" for n, k, _ in hits) if hits else "无")

    # A5. 隔离变量
    for var, label in [("NCM2_DATA_DIR", "隔离临时数据根"), ("QT_QPA_PLATFORM", "Qt 离屏"),
                       ("PYTHONPATH", "src 路径注入")]:
        check(f"设置 {label} ({var})", f"$env:{var}" in text, f"含 {var}")
    check("显式清除云端凭据环境变量", 'Remove-Item "Env:' in text, "清除残留 token/secret 变量")

    # B1. 结果隔离
    check("生成唯一 RunId", "$RunId" in text and "New-Guid" in text, "时间戳 + GUID 后缀")
    check("日志落在 RunId 专属子目录", "$RunLogDir" in text and "Join-Path" in text, "logs/<RunId>")
    check("结果落在 RunId 专属子目录", "$RunResultDir" in text, "results/<RunId>")
    check("汇总只读本轮结果目录", "Get-ChildItem -LiteralPath $RunResultDir" in text,
          "不读取其他轮次 results 目录")
    check("分组 JSON 记录 run_id/起止时间/退出码/日志路径",
          all(k in text for k in ("run_id", "started_at", "finished_at", "exit_code", "log =")),
          "分组元数据齐全")
    check("未执行分组单列 not-run", "not_run_groups" in text and "stopped_early" in text,
          "中断时未执行组标记 not-run，不继承旧结论")

    # B2. 工作区完整性
    check("checkout 后执行 git status --porcelain", "git status --porcelain" in text, "tracked+untracked 同检")
    check("工作区脏即阻断退出码 5", "exit 5" in text, "完整性阻断")
    # 剥离 PowerShell 行注释（# 之后），避免注释里说明性文字被误判为实际命令。
    code_lines = []
    for line in text.splitlines():
        hash_pos = line.find("#")
        code_lines.append(line if hash_pos < 0 else line[:hash_pos])
    code_text = "\n".join(code_lines)
    forbidden = [op for op in FORBIDDEN_REPO_OPS if op in code_text]
    check("不静默 reset/clean/强制覆盖仓库", not forbidden, f"禁止操作命中 {forbidden}")

    # B3. 清理边界
    check("隔离根经安全校验函数", "Test-IsAllowedWorkRoot" in text, "拒绝根/用户/工程/非专用目录")
    check("写专用身份标记文件", "$MarkerName" in text and "Write-Marker" in text, "标记记录 RunId/路径/结构")
    check("清理前重读标记并比对身份", "Read-Marker" in text and "marker.run_id" in text, "标记/RunId 不一致拒绝清理")
    check("拒绝 Junction/SymbolicLink 绕过", "LinkType" in text and "Junction" in text and "SymbolicLink" in text,
          "链接类型校验")
    check("递归删除仅在安全清理函数内", "Remove-VerifyWorkRootSafe" in text and "Remove-Item -LiteralPath $norm" in text,
          "主流程不直接删 WorkRoot")
    check("清理前复核期望子目录结构", "ExpectedSubDirs" in text, "结构不符拒绝清理")

    # B4. 日志完整性
    check("pytest 输出以追加方式写入日志", "Tee-Object -FilePath $logPath -Append" in text,
          "不覆盖命令/开始时间")
    check("日志记录开始/结束时间与退出码", all(k in text for k in ("开始:", "结束:", "退出码:")),
          "起止时间 + 退出码落盘")

    # A6. 退出码
    for code in ["exit 2", "exit 3", "exit 4", "exit 5", "exit 6"]:
        check(f"存在阻断退出码 {code}", code in text, code)

    # C. AST 解析
    pwsh = find_pwsh()
    ast_main, ast_main_err = ast_parse(pwsh, PS1)
    ast_reg, ast_reg_err = ast_parse(pwsh, REGRESS)
    check("主脚本 AST 解析", ast_main is True,
          "0 parse errors" if ast_main is True else "; ".join(ast_main_err))
    check("回归脚本 AST 解析", ast_reg is True,
          "0 parse errors" if ast_reg is True else "; ".join(ast_reg_err))

    # D. 行为回归
    reg_ok, reg_out = run_regress(pwsh)
    check("隔离/完整性/清理边界行为回归", reg_ok is True,
          "全部通过" if reg_ok is True else reg_out)

    # 输出
    print("=== NCM 2.0 Windows 验证脚本 · 静态检查 + AST + 回归 ===")
    print(f"主脚本: {PS1}")
    print(f"回归脚本: {REGRESS}")
    print(f"基线: {EXPECTED_BASELINE}")
    print(f"pwsh: {pwsh if pwsh else '无（AST 与行为回归标注未完成，不冒充语法/实测通过）'}")
    print()
    failed = False
    for name, ok, detail in results:
        if ok is None:
            tag = "SKIP"
        elif ok:
            tag = "PASS"
        else:
            tag = "FAIL"; failed = True
        print(f"[{tag}] {name} — {detail}")

    if reg_ok is False:
        print("\n--- 回归原始输出 ---")
        print(reg_out)

    print()
    print(f"分组测试文件数: {len(listed)}；实际 tests/test_*.py: {len(actual)}")
    print("结论: " + ("静态检查/AST/回归未发现阻断项（仍需 Windows 本机实跑验证）" if not failed else "存在阻断项，需先修正"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
