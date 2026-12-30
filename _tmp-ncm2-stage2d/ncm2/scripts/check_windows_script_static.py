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
COMMON = ROOT / "scripts" / "verify_common.ps1"
REGRESS = ROOT / "scripts" / "test_windows_verify_isolation.ps1"
TESTS = ROOT / "tests"
EXPECTED_BASELINE = "187313be4e2c7be64955b1cfcf20fa1ad0ad11e9"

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
        return None, "无 pwsh，行为回归未执行", None
    try:
        p = subprocess.run([pwsh, "-NoProfile", "-File", str(REGRESS)],
                          capture_output=True, text=True, timeout=120)
        out = (p.stdout or "") + (p.stderr or "")
        return (p.returncode == 0), out.strip(), p.returncode
    except Exception as e:  # noqa: BLE001
        return None, f"回归调用异常: {e}", None


def main() -> int:
    results = []
    text = PS1.read_text(encoding="utf-8")
    common_text = COMMON.read_text(encoding="utf-8")
    reg_text = REGRESS.read_text(encoding="utf-8")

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
                       ("PYTHONPATH", "src 路径注入"),
                       ("NCM2_TRIAL_DATA_DIR", "隔离试用根"),
                       ("NCM2_SIGNING_DIR", "签名状态目录")]:
        check(f"设置 {label} ({var})", f"$env:{var}" in text, f"含 {var}")
    check("进程内 LOCALAPPDATA 重定向到隔离根内（兜底 DPAPI 密封块回落）",
          "$env:LOCALAPPDATA" in text and "$AppDataDir" in text,
          "未显式注入目录的后端不得回落真实用户 AppData")
    check("试用根 / 签名目录 / AppData 目录均为隔离根子目录",
          all(k in text for k in ("$TrialDir", "$SigningDir", "$AppDataDir")),
          "隔离状态目录随 WorkRoot 建立")
    check("隔离子目录路径身份 + 重解析点 fail-closed 校验（公共函数）",
          "Test-IsolatedChildDir" in text and "exit 6" in text,
          "空路径/相等根/越界/链接/身份不可读即阻断")
    check("旧弱前缀校验函数已移除",
          "Assert-PathUnderWorkRoot" not in text,
          "不再用字符串前缀代替路径身份/链接检查")
    check("创建前后两次隔离目录校验（缩小 TOCTOU 窗口）",
          text.count("Test-IsolatedChildDir") >= 2,
          "创建前校验祖先链，创建后复核条目身份/链接，复用根时同样拦截")
    check("显式清除云端凭据环境变量", 'Remove-Item "Env:' in text, "清除残留 token/secret 变量")

    # B1. 结果隔离 / 身份分离
    check("生成唯一本轮 RunId", "$RunId" in text and "New-Guid" in text, "时间戳 + GUID 后缀")
    check("隔离根使用稳定 RootId（与 RunId 分离）",
          all(k in text for k in ("$RootId", "New-RootId", "root_id")),
          "RootId 跨轮复用稳定，RunId 每轮独立")
    check("日志落在 RunId 专属子目录", "$RunLogDir" in text and "Join-Path" in text, "logs/<RunId>")
    check("结果落在 RunId 专属子目录", "$RunResultDir" in text, "results/<RunId>")
    check("汇总收集调用公共 Read-RoundResults", "Read-RoundResults" in text,
          "主脚本不自行复刻 JSON 筛选，只读本轮结果目录")
    check("未执行组调用公共 Get-NotRunGroups", "Get-NotRunGroups" in text,
          "未执行组由公共函数按已执行集合推导，不读旧轮次")
    check("分组 JSON 记录 run_id/起止时间/退出码/日志路径",
          all(k in text for k in ("run_id", "started_at", "finished_at", "exit_code", "log =")),
          "分组元数据齐全")
    check("未执行分组单列 not-run", "not_run_groups" in text and "stopped_early" in text,
          "中断时未执行组标记 not-run，不继承旧结论")
    check("复用核对 RootId/路径/基线/结构而非 run_id",
          all(k in text for k in ("Test-RootIdentity", "Update-VerifyMarkerRun")),
          "复用时不要求标记 run_id 等于本轮 RunId")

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

    # B3. 清理边界（公共模块同一份实现）
    check("主脚本 dot-source 公共安全模块",
          ". (Join-Path $PSScriptRoot 'verify_common.ps1')" in text,
          "主脚本调用公共模块，不本地复刻")
    check("回归脚本 dot-source 同一公共模块",
          ". (Join-Path $PSScriptRoot 'verify_common.ps1')" in reg_text,
          "行为回归与主脚本共用同一份实现")
    check("回归脚本不复刻安全根判定",
          "function Test-AllowedRoot" not in reg_text and "function Test-AllowedWorkRoot" not in reg_text,
          "回归直接调用 Test-AllowedWorkRoot")
    check("回归脚本不复刻结果筛选/汇总",
          "function Read-RoundResults" not in reg_text and "function Get-NotRunGroups" not in reg_text,
          "回归直接调用公共汇总函数，不另写近似筛选")
    check("回归调用真实汇总函数",
          all(k in reg_text for k in ("Read-RoundResults", "Get-NotRunGroups")),
          "旧轮次不混入/未执行组推导均走公共实现")
    check("回归覆盖连续两轮复用",
          all(k in reg_text for k in ("run-A", "run-B", "root_id", "run_id")),
          "两轮 RootId 不变、RunId 不同、结果互不混入")
    check("公共模块含安全根校验", "function Test-AllowedWorkRoot" in common_text, "拒绝根/用户/工程/非专用目录")
    check("公共模块含隔离子目录身份校验函数",
          all(k in common_text for k in ("function Test-IsolatedChildDir", "Test-AncestorPathLinks",
                                         "Test-AncestorPathPresence", "Test-ReparseEntry")),
          "复用既有四态/重解析判定，不另造弱化版")
    check("隔离子目录空路径/相等根/越界 fail-closed",
          all(k in common_text for k in ("WorkRoot 路径为空", "子目录等于隔离根本身", "子目录越出隔离根")),
          "空路径/规范化失败/等于 WorkRoot/越界一律拒绝，不放行")
    check("公共模块含标记读写与根身份核验",
          all(k in common_text for k in ("function Write-VerifyMarker", "function Read-VerifyMarker",
                                         "function Test-RootIdentity", "function New-RootId",
                                         "function Update-VerifyMarkerRun")),
          "RootId 稳定身份 + 单轮 RunId，核验 root_id/路径/基线/结构")
    check("公共模块递归扫描后代重解析点",
          all(k in common_text for k in ("function Find-ReparseLinks", "ReparsePoint", "LinkType", "Stack")),
          "遍历全部后代，查 ReparsePoint 属性与 LinkType")
    check("后代链接不跟随进入目标",
          "continue" in common_text and "$entry.PSIsContainer" in common_text,
          "命中链接/重解析点不入栈，不跟随")
    check("公共模块安全处置编排（只校验与记录，不自动递归删除）",
          "function Remove-VerifyWorkRootSafe" in common_text,
          "规范化→安全根→根身份→后代扫描→处置前复核→保留现场")
    check("处置状态结构化记录（rejected/failed/retained/absent + 原因/保留标记）",
          all(k in text for k in ("cleanup.json", "$cleanupResult", "Action", "Reason", "Cleaned", "Retained")),
          "拒绝/失败/保留不静默吞掉，不报告清理成功")
    check("处置前复核重扫全部后代链接",
          all(k in common_text for k in ("处置前复核", "Read-VerifyMarker", "Find-ReparseLinks", "reScan")),
          "复核重读身份并对全部后代第二次完整链接扫描，不只查根+标记")
    check("竞态口径为缩小窗口而非承诺消除",
          "彻底消除" not in common_text and "TOCTOU" in common_text and "缩小" in common_text,
          "不得声称彻底消除竞态；无法保证安全即保留现场人工处理")
    check("公共模块不执行任何自动递归删除",
          "Remove-Item" not in common_text and "Remove-Item -Recurse" not in common_text,
          "无法保证不跟随 ReparsePoint，故取消自动递归清理，只保留现场")
    check("主脚本不对隔离根执行递归删除",
          "Remove-Item -Recurse" not in text and "Remove-Item -LiteralPath $norm" not in text,
          "主流程不直接删 WorkRoot；-CleanupOnSuccess 不触发删除")
    check("模块处置结果为 retained（cleaned 恒 false，Retained=true）",
          all(k in common_text for k in ("Action", "'retained'", "Cleaned = $false", "Retained = $true")),
          "校验通过也保留现场，不产出 cleaned 动作")
    check("清理前复核期望子目录为容器",
          "PathType Container" in common_text, "缺目录/被替换为文件均拒绝")

    # B3b. 结果读取完整性（公共模块 + 主脚本阻断 + 回归覆盖）
    check("模块 Read-RoundResults 接收本轮 RunId 并核对",
          all(k in common_text for k in ("function Read-RoundResults", "[string]$RunId", "run_id 不匹配", "缺少 run_id")),
          "逐文件核对 run_id 与本轮一致，不匹配记入错误")
    check("模块结果必要字段齐全校验",
          "缺少必要字段" in common_text and "'log'" in common_text,
          "run_id/group/status/exit_code/log 缺一即记错误")
    check("模块解析失败/缺字段不静默丢弃",
          all(k in common_text for k in ("JSON 解析失败", "Errors", "continue")),
          "损坏/异常文件记入 Errors 并阻断汇总通过")
    check("主脚本按 RunId 调用真实读取并接入完整性阻断",
          all(k in text for k in ("Read-RoundResults -ResultDir $RunResultDir -RunId $RunId",
                                   "$readResult.Ok", "$readResult.Errors", "$resultsIntegrityOk")),
          "完整性不通过置 OverallFailed，不生成 overall_passed=true")
    check("summary 落盘结果读取错误清单",
          "result_read_errors" in text and "$resultReadErrors" in text,
          "完整性错误随 summary 结构化记录，不静默吞掉")
    check("回归覆盖五类结果完整性异常",
          all(k in reg_text for k in ("stale.json", "norun.json", "mismatch.json", "broken.json", "nofield.json")),
          "旧轮次/缺 run_id/不匹配/损坏/缺字段均有对应用例")
    check("回归断言异常 Ok=false 且合法本轮结果保留",
          all(k in reg_text for k in ("-not $badRead.Ok", "合法本轮结果仍被收集", "异常结果文件保留在磁盘")),
          "完整性异常阻断通过，磁盘异常文件不删")

    # B3c. 结果目录枚举与分组完整性（第六轮加固）
    check("模块目录不存在返回 Ok=false 并记录错误",
          "结果目录不存在" in common_text and "New-Result $false" in common_text,
          "目录不存在不再默认 Ok=true")
    check("模块枚举目录失败记入错误并阻断（不静默吞异常）",
          "结果目录无法枚举" in common_text,
          "Get-ChildItem 异常记入 Errors，不返回 Ok=true")
    enum_lines = [ln for ln in common_text.splitlines()
                  if "$ResultDir" in ln and "Get-ChildItem" in ln]
    check("枚举本轮结果目录不使用 SilentlyContinue",
          bool(enum_lines) and any("-ErrorAction Stop" in ln for ln in enum_lines)
          and not any("SilentlyContinue" in ln for ln in enum_lines),
          "枚举失败必须显式抛错并阻断，而非静默忽略")
    check("模块空目录（有已执行分组但无有效结果）阻断",
          "结果目录为空" in common_text, "空目录不再默认 Ok=true")
    check("模块按已执行分组清单做一一对应核对",
          all(k in common_text for k in ("ExpectedGroups", "MissingGroups", "DuplicateGroups",
                                          "UnknownGroups", "缺少已执行分组结果", "分组结果重复",
                                          "未知分组结果")),
          "缺失/重复/未知分组均阻断；未执行组不要求结果文件")
    check("主脚本把本轮已执行分组清单传给读取函数",
          all(k in text for k in ("$executedGroupNames = @($script:ExecutedGroups.Keys)",
                                   "Read-RoundResults -ResultDir $RunResultDir -RunId $RunId -ExpectedGroups")),
          "分组完整性核对基于本轮实际已执行集合，不读旧轮次")
    check("回归覆盖空目录/目录不存在/缺结果/重复/未知/未执行不误判",
          all(k in reg_text for k in ("R1c", "空结果目录", "结果目录不存在", "缺失分组记入 MissingGroups",
                                      "DuplicateGroups", "UnknownGroups", "未执行组不进入 MissingGroups")),
          "八类目录与分组完整性用例走真实 Read-RoundResults")
    check("回归对不可枚举目录环境不可靠时标 SKIP，不伪造通过",
          "无法枚举目录" in reg_text and "Assert-Skip" in reg_text,
          "Linux 不可可靠模拟时保留 Windows 专用验证项")

    # B3d. 结果状态与退出码语义一致性（第七轮加固）
    check("模块状态枚举仅允许 passed/failed/blocked",
          all(k in common_text for k in ("$validStatus", "'passed'", "'failed'", "'blocked'", "未知 status")),
          "未知 status 记入错误并阻断")
    check("模块 exit_code 必须为整数类型，拒绝字符串/其他类型",
          all(k in common_text for k in ("类型非法", "[int]", "[long]", "GetType().Name")),
          "字符串/浮点/空值等非整数退出码记入错误")
    check("模块校验状态与退出码严格规则（passed=0/failed 正整数>0/blocked=-1）",
          all(k in common_text for k in ("status=passed 但退出码非零", "status=failed 退出码必须为正整数(>0)",
                                         "status=blocked 退出码必须为 -1")),
          "状态与退出码不重叠，矛盾/非法记入错误并阻断")
    check("模块退出码先判安全整数范围再收窄，越界明确报错不抛转换异常",
          all(k in common_text for k in ("超出安全整数范围", "[int]::MinValue", "[int]::MaxValue")),
          "越界 long/int 不触发 OverflowException 中断汇总")
    check("模块返回有效结果中的 failed/blocked 标记",
          "HasFailedOrBlocked" in common_text and "validStatus" in common_text,
          "合法 failed/blocked 保留在 Results，同时供汇总复核阻断")
    check("主脚本复核有效结果 failed/blocked，不只依赖内存 OverallFailed",
          all(k in text for k in ("$hasFailedOrBlocked", "$readResult.HasFailedOrBlocked",
                                  "hasFailedOrBlocked")),
          "结果文件中的 failed/blocked 纳入汇总阻断判定")
    check("回归覆盖 R1d/R1e 状态与退出码用例（含不重叠与越界阻断）",
          all(k in reg_text for k in ("R1d", "R1e", "passed' -ExitCode 0", "failed' -ExitCode 1",
                                      "blocked' -ExitCode -1", "passed' -ExitCode 5",
                                      "failed' -ExitCode 0", "failed' -ExitCode 2",
                                      "failed' -ExitCode -1", "blocked' -ExitCode 1",
                                      "未知 status", "exit_code = '2'", "缺少 exit_code",
                                      "9999999999", "超出安全整数范围", "HasFailedOrBlocked")),
          "合法/矛盾/未知/类型非法/缺失/不重叠/越界/保留结果集用例走真实 Read-RoundResults")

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
    ast_common, ast_common_err = ast_parse(pwsh, COMMON)
    ast_reg, ast_reg_err = ast_parse(pwsh, REGRESS)
    check("主脚本 AST 解析", ast_main is True,
          "0 parse errors" if ast_main is True else "; ".join(ast_main_err))
    check("公共模块 AST 解析", ast_common is True,
          "0 parse errors" if ast_common is True else "; ".join(ast_common_err))
    check("回归脚本 AST 解析", ast_reg is True,
          "0 parse errors" if ast_reg is True else "; ".join(ast_reg_err))

    # D. 行为回归
    reg_ok, reg_out, reg_rc = run_regress(pwsh)
    check("隔离/完整性/清理边界行为回归", reg_ok is True,
          "全部通过" if reg_ok is True else reg_out)

    # 输出
    print("=== NCM 2.0 Windows 验证脚本 · 静态检查 + AST + 回归 ===")
    print(f"主脚本: {PS1}")
    print(f"公共模块: {COMMON}")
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

    print("\n--- 行为回归原始输出 ---")
    print(reg_out if reg_out else "(无输出)")
    if reg_rc is not None:
        print(f"回归退出码: {reg_rc}")

    print()
    print(f"分组测试文件数: {len(listed)}；实际 tests/test_*.py: {len(actual)}")
    print("结论: " + ("静态检查/AST/回归未发现阻断项（仍需 Windows 本机实跑验证）" if not failed else "存在阻断项，需先修正"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
