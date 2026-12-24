<#
.SYNOPSIS
    NCM 2.0 G0 Windows 隔离验证启动脚本（只读隔离 pytest，不触碰生产/云端/正式书库）。

.DESCRIPTION
    在独立临时目录中克隆/获取仓库、固定到指定基线 SHA、创建独立 venv、按既有
    requirements.txt 安装依赖，随后按分组执行隔离 pytest，最后跑全量。
    本脚本只运行本地隔离测试夹具与临时数据库；不连接任何云盘、不使用云端凭据、
    不接触 NCM 1.0 正式书库、不执行真实上传/下载/删除/覆盖/迁移、不解除生产 fail-closed。

    结果隔离：每轮生成唯一 RunId，日志/结果落在本轮专属子目录，汇总只读本轮结果；
    未执行的分组标记为 not-run，不继承其他轮次结论。
    工作区完整性：checkout 后用 git status --porcelain 检查 tracked/untracked，
    存在任何改动或未跟踪文件即阻断，不静默 reset/clean/覆盖。
    清理边界：默认隔离根位于系统 TEMP；自定义根经严格校验并写专用身份标记；
    清理前重新校验规范化路径、标记、目录结构与链接类型，不满足则拒绝删除。

    适用环境：Windows 10 / 11（Windows NT 10.0+），PowerShell 5.1 或 7.x。
    本脚本不需要管理员权限；所有产物落在用户 TEMP 下的独立临时目录。

.NOTES
    固定基线：1be266b65994f04c499dcf83f216d40d58144ac5
    请勿在本脚本内添加云端凭据、正式书库路径或生产写路径。
#>

[CmdletBinding()]
param(
    # 必须精确校验的基线提交 SHA；校验不一致即停止，不使用旧副本结果。
    [string]$BaselineSha = '1be266b65994f04c499dcf83f216d40d58144ac5',

    # 仓库地址（只读克隆，不向其推送）。
    [string]$RepoUrl = 'https://github.com/loriYu/AO3Reader.git',

    # 隔离临时根目录；留空则在 $env:TEMP 下按唯一 RunId 新建。
    # 自定义路径必须通过安全校验，否则拒绝运行。
    [string]$WorkRoot = '',

    # 复用上一隔离根内的 repo（仍会 fetch 并强制 checkout 基线 + 完整性校验）。
    [switch]$ReuseRepo,

    # 失败时保留现场（默认保留）。
    [switch]$KeepOnFailure,

    # 任一实验组失败即停止后续组（默认继续跑完剩余组，便于一次性收集全部失败）。
    [switch]$StopOnFirstFailure,

    # 成功后也清理隔离根（默认成功保留，便于复核；失败始终保留现场）。
    [switch]$CleanupOnSuccess,

    # pytest 测试运行器版本留空表示不锁版本（业务依赖仍严格取自 requirements.txt）。
    [string]$PytestVersion = ''
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

# ---------------------------------------------------------------------------
# 0. 唯一 RunId 与隔离根身份常量
# ---------------------------------------------------------------------------
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$short = (New-Guid).ToString('N').Substring(0, 8)
$RunId = "{0}-{1}" -f $stamp, $short
$MarkerName = '.ncm2-verify-marker'

# 来源工程目录（脚本自身所在仓库的 ncm2 工程根），作为禁止复用/清理的工程目录边界。
$SourceProjectRoot = Split-Path -Parent $PSScriptRoot

function Write-Step([string]$Message) { Write-Host ("[STEP] {0}" -f $Message) }
function Write-Info([string]$Message) { Write-Host ("[INFO] {0}" -f $Message) }
function Write-Warn2([string]$Message) { Write-Host ("[WARN] {0}" -f $Message) -ForegroundColor Yellow }

function Ensure-Dir([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) {
        New-Item -ItemType Directory -Path $Path -Force | Out-Null
    }
}

# ---------------------------------------------------------------------------
# 0.1 隔离根安全校验：拒绝磁盘根 / 用户目录 / 工程目录 / 非专用隔离目录 / 链接绕过
# ---------------------------------------------------------------------------
function Get-NormalizedFull([string]$Path) {
    if ([string]::IsNullOrWhiteSpace($Path)) { return '' }
    return [System.IO.Path]::GetFullPath($Path).TrimEnd('\', '/')
}

function Test-IsAllowedWorkRoot([string]$FullPath) {
    # 返回 @{ Ok=[bool]; Reason=[string] }
    if ([string]::IsNullOrWhiteSpace($FullPath)) { return @{ Ok = $false; Reason = '路径为空' } }

    $root = [System.IO.Path]::GetPathRoot($FullPath)
    if ($FullPath -eq $root) { return @{ Ok = $false; Reason = "拒绝磁盘根目录: $FullPath" } }

    $denyPrefixes = @($env:USERPROFILE, $env:HOME, $env:LOCALAPPDATA,
                      ${env:ProgramFiles}, ${env:ProgramFiles(x86)}, $SourceProjectRoot) |
        Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
        ForEach-Object { Get-NormalizedFull $_ }

    foreach ($dp in $denyPrefixes) {
        if ([string]::IsNullOrWhiteSpace($dp)) { continue }
        if ($FullPath -eq $dp -or $FullPath.StartsWith($dp + '\', [System.StringComparison]::OrdinalIgnoreCase)) {
            return @{ Ok = $false; Reason = "拒绝位于受保护目录: $FullPath（前缀 $dp）" }
        }
    }

    # 允许：位于系统 TEMP 子树；或目录名使用专用隔离根前缀 ncm2-win-verify-
    $tempRoots = @($env:TEMP, $env:TMP) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
        ForEach-Object { Get-NormalizedFull $_ } | Select-Object -Unique
    $inTemp = $false
    foreach ($tp in $tempRoots) {
        if ($FullPath -eq $tp -or $FullPath.StartsWith($tp + '\', [System.StringComparison]::OrdinalIgnoreCase)) { $inTemp = $true }
    }
    $nameLeaf = [System.IO.Path]::GetFileName($FullPath)
    $专用前缀 = $nameLeaf.StartsWith('ncm2-win-verify-', [System.StringComparison]::OrdinalIgnoreCase)
    if (-not ($inTemp -or $专用前缀)) {
        return @{ Ok = $false; Reason = "拒绝非专用隔离目录: $FullPath（须在 TEMP 下或使用 ncm2-win-verify- 前缀）" }
    }

    # 链接绕过：已存在的根不得是 Junction / SymbolicLink。
    if (Test-Path -LiteralPath $FullPath) {
        $item = Get-Item -LiteralPath $FullPath -Force
        if ($item.LinkType -in @('Junction', 'SymbolicLink')) {
            return @{ Ok = $false; Reason = "拒绝符号链接/Junction 隔离根: $FullPath（LinkType=$($item.LinkType)）" }
        }
    }
    return @{ Ok = $true; Reason = '允许' }
}

# 解析并校验 WorkRoot；不满足则退出码 6（配置阻断）。
if ([string]::IsNullOrWhiteSpace($WorkRoot)) {
    $WorkRoot = Join-Path $env:TEMP ("ncm2-win-verify-{0}" -f $RunId)
}
$WorkRoot = Get-NormalizedFull $WorkRoot
$rootGuard = Test-IsAllowedWorkRoot $WorkRoot
if (-not $rootGuard.Ok) {
    Write-Warn2 ("隔离根校验失败: {0}" -f $rootGuard.Reason)
    Write-Warn2 "未创建/删除任何目录；请使用系统 TEMP 下的专用隔离目录后重试。"
    exit 6
}

$RepoDir      = Join-Path $WorkRoot 'repo'
$VenvDir      = Join-Path $WorkRoot '.venv'
$DataDir      = Join-Path $WorkRoot 'data'
$RunLogDir    = Join-Path (Join-Path $WorkRoot 'logs') $RunId
$RunResultDir = Join-Path (Join-Path $WorkRoot 'results') $RunId
$MarkerPath    = Join-Path $WorkRoot $MarkerName

$script:OverallFailed = $false
$script:EnvironmentOk = $true
$script:ExecutedGroups = [ordered]@{}

# 专用身份标记：记录隔离根身份、RunId、基线、期望子目录结构。
$ExpectedSubDirs = @('repo', '.venv', 'data', 'logs', 'results')

function Write-Marker {
    Ensure-Dir $WorkRoot
    $marker = [ordered]@{
        tool          = 'ncm2-win-verify'
        run_id        = $RunId
        work_root     = $WorkRoot
        baseline_sha  = $BaselineSha
        created_at    = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')
        expected_dirs = $ExpectedSubDirs
    }
    $marker | ConvertTo-Json -Depth 4 | Out-File -FilePath $MarkerPath -Encoding UTF8
}

function Read-Marker {
    if (-not (Test-Path -LiteralPath $MarkerPath)) { return $null }
    try { return (Get-Content -LiteralPath $MarkerPath -Raw | ConvertFrom-Json) } catch { return $null }
}

# 复用已有隔离根时：校验身份标记一致，缺失/不一致则拒绝复用（不删除、不覆盖）。
if (Test-Path -LiteralPath $WorkRoot) {
    $existingMarker = Read-Marker
    if ($null -eq $existingMarker) {
        Write-Warn2 "隔离根已存在但缺少专用标记文件: $MarkerPath"
        Write-Warn2 "拒绝复用，避免误并入其他轮次；请手动确认后另选隔离根，退出码 6。"
        exit 6
    }
    $existingRoot = Get-NormalizedFull $existingMarker.work_root
    if ($existingRoot -ne $WorkRoot) {
        Write-Warn2 "隔离根标记身份不一致: 标记=$existingRoot，当前=$WorkRoot"
        exit 6
    }
    Write-Info "复用隔离根（身份标记校验通过）: $WorkRoot"
} else {
    Write-Marker
}

# ---------------------------------------------------------------------------
# 1. 环境信息采集（写入日志；不代表测试通过）
# ---------------------------------------------------------------------------
Ensure-Dir $RunLogDir
$envLog = Join-Path $RunLogDir 'environment.txt'

$osVer  = [Environment]::OSVersion.VersionString
$osPlat = [Environment]::OSVersion.Platform.ToString()
$arch   = $env:PROCESSOR_ARCHITECTURE
$psVer  = $PSVersionTable.PSVersion.ToString()

"=== NCM 2.0 Windows 隔离验证环境信息 ===" | Out-File -FilePath $envLog -Encoding UTF8
"RunId: $RunId" | Out-File -FilePath $envLog -Append -Encoding UTF8
"时间(本地): $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')" | Out-File -FilePath $envLog -Append -Encoding UTF8
"OS: $osVer" | Out-File -FilePath $envLog -Append -Encoding UTF8
"Platform: $osPlat" | Out-File -FilePath $envLog -Append -Encoding UTF8
"Arch: $arch" | Out-File -FilePath $envLog -Append -Encoding UTF8
"PowerShell: $psVer" | Out-File -FilePath $envLog -Append -Encoding UTF8
"基线 SHA(期望): $BaselineSha" | Out-File -FilePath $envLog -Append -Encoding UTF8
"WorkRoot: $WorkRoot" | Out-File -FilePath $envLog -Append -Encoding UTF8

function Get-ExternalVersion([string]$Command, [string]$VersionArg) {
    try {
        $out = & $Command $VersionArg 2>&1 | Out-String
        return ($out.Trim())
    } catch {
        return ("<未找到/不可用: {0}>" -f $Command)
    }
}

$gitVer = Get-ExternalVersion 'git' '--version'
$pyVer  = Get-ExternalVersion 'python' '--version'
"git: $gitVer" | Out-File -FilePath $envLog -Append -Encoding UTF8
"python: $pyVer" | Out-File -FilePath $envLog -Append -Encoding UTF8
Get-Content $envLog | ForEach-Object { Write-Host $_ }

function Assert-External([string]$Name, [string]$Command) {
    $null = Get-Command $Command -ErrorAction SilentlyContinue
    if (-not $?) {
        Write-Warn2 ("缺少必需外部工具: {0} ({1})" -f $Name, $Command)
        $script:EnvironmentOk = $false
    }
}
Assert-External 'Git' 'git'
Assert-External 'Python' 'python'

if (-not $script:EnvironmentOk) {
    Write-Warn2 '环境阻断：缺少 Git 或 Python，未执行任何 pytest。请先安装后重试。'
    exit 2
}

# ---------------------------------------------------------------------------
# 2. 获取代码并固定基线 SHA（不使用旧 ncm2-win-check 副本）
# ---------------------------------------------------------------------------
Write-Step '获取仓库并校验基线 SHA'

if (-not (Test-Path -LiteralPath $RepoDir)) {
    Ensure-Dir $WorkRoot
    Write-Info "克隆仓库 -> $RepoDir"
    & git clone --quiet $RepoUrl $RepoDir
    if ($LASTEXITCODE -ne 0) {
        Write-Warn2 'git clone 失败（网络/凭据问题）。未执行测试。'
        exit 3
    }
} elseif ($ReuseRepo) {
    Write-Info "复用既有仓库目录: $RepoDir"
    Push-Location $RepoDir
    & git fetch --quiet origin
    if ($LASTEXITCODE -ne 0) { Write-Warn2 'git fetch 失败。'; exit 3 }
    Pop-Location
} else {
    Write-Warn2 "检测到 $RepoDir 已存在；按规则不复用旧副本。请另选隔离根，或加 -ReuseRepo 显式复用。"
    exit 3
}

Push-Location $RepoDir
try {
    & git checkout --quiet $BaselineSha
    if ($LASTEXITCODE -ne 0) {
        Write-Warn2 ("无法 checkout 基线 {0}。" -f $BaselineSha)
        exit 3
    }
    $headSha = (& git rev-parse HEAD).Trim()
    "检出 HEAD: $headSha" | Out-File -FilePath $envLog -Append -Encoding UTF8
    if ($headSha -ne $BaselineSha) {
        Write-Warn2 ("基线校验失败: 期望 {0}，实际 {1}。停止，不使用该副本结果。" -f $BaselineSha, $headSha)
        exit 3
    }
    Write-Info "基线校验通过: $headSha"

    # 工作区完整性：--porcelain 同时覆盖 tracked 改动与 untracked 文件（含 ??）。
    # 存在任何条目即阻断；不静默 reset/clean/checkout --force/覆盖用户已有文件。
    $statusRaw = (& git status --porcelain) 2>&1 | Out-String
    "`n=== git status --porcelain（工作区完整性）===" | Out-File -FilePath $envLog -Append -Encoding UTF8
    $statusRaw | Out-File -FilePath $envLog -Append -Encoding UTF8
    $statusLines = @($statusRaw -split "`r?`n" | Where-Object { $_ -and $_.Trim() -ne '' })
    if ($statusLines.Count -gt 0) {
        Write-Warn2 ("工作区完整性阻断：存在 {0} 条 tracked/untracked 改动（见 environment.txt）。" -f $statusLines.Count)
        Write-Warn2 "不执行 pytest；不 reset/clean/覆盖。请在隔离根内排查后重试。"
        exit 5
    }
    Write-Info '工作区完整性通过：tracked/untracked 均干净。'
} finally {
    Pop-Location
}

# 工程根以仓库内固定子目录为准。
$ProjectRoot = Join-Path $RepoDir '_tmp-ncm2-stage2d\ncm2'
if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot 'tests'))) {
    Write-Warn2 "基线检出后未找到工程 tests 目录: $ProjectRoot"
    exit 3
}
$TestsDir = Join-Path $ProjectRoot 'tests'
$ReqFile  = Join-Path $ProjectRoot 'requirements.txt'

# ---------------------------------------------------------------------------
# 3. 独立 venv（不污染用户现有 Python 环境）
# ---------------------------------------------------------------------------
Write-Step '创建独立虚拟环境并安装依赖'
Ensure-Dir $VenvDir

$venvPy = Join-Path $VenvDir 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPy)) {
    & python -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) {
        Write-Warn2 'venv 创建失败。未执行测试。'
        exit 4
    }
}

if (Test-Path -LiteralPath $ReqFile) {
    Write-Info "安装业务依赖: $ReqFile"
    & $venvPy -m pip install --quiet -r $ReqFile
    if ($LASTEXITCODE -ne 0) {
        Write-Warn2 '业务依赖安装失败。停止，不跳过依赖继续假报通过。'
        exit 4
    }
} else {
    Write-Warn2 "未找到 requirements.txt: $ReqFile"
    exit 4
}

if ([string]::IsNullOrWhiteSpace($PytestVersion)) {
    & $venvPy -m pip install --quiet pytest
} else {
    & $venvPy -m pip install --quiet ("pytest=={0}" -f $PytestVersion)
}
if ($LASTEXITCODE -ne 0) {
    Write-Warn2 'pytest 安装失败。停止，不跳过依赖继续假报通过。'
    exit 4
}

& $venvPy -m pip list --format=freeze | Out-File -FilePath (Join-Path $RunLogDir 'venv-packages.txt') -Encoding UTF8

# ---------------------------------------------------------------------------
# 4. 隔离环境变量（临时库/离屏 Qt；不注入任何云端凭据）
# ---------------------------------------------------------------------------
Ensure-Dir $DataDir
$env:NCM2_DATA_DIR = $DataDir
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONPATH = (Join-Path $ProjectRoot 'src')
foreach ($cred in @('NCM_CLOUD_TOKEN','NCM_BARE_TOKEN','ONEDRIVE_TOKEN','BIFENGLY_SECRET','WEBDAV_PASSWORD')) {
    if (Test-Path "Env:$cred") { Remove-Item "Env:$cred" -ErrorAction SilentlyContinue }
}

# 本轮专属日志/结果目录：清空本轮自己的子目录，不触碰其他轮次的 logs/results。
Ensure-Dir $RunLogDir
Ensure-Dir $RunResultDir

# ---------------------------------------------------------------------------
# 5. 测试分组（相对工程根的 tests/ 文件名；分组间允许重叠，全量最后单独执行）
# ---------------------------------------------------------------------------
$Groups = [ordered]@{
    'G0_d5_d6_security' = @(
        'test_d4_grant_entry.py',
        'test_d5_grant_task_chain.py',
        'test_d5_r2_batch_grant.py',
        'test_d5_r2_empty_change.py',
        'test_d5_task_chain_concurrency.py',
        'test_d6_audit_chain.py',
        'test_d6_audit_service.py',
        'test_d6_c_confirm.py',
        'test_d6_c_workflow_version.py',
        'test_d6_entry_audit_gate.py',
        'test_d6_mode_switch.py',
        'test_d6_mode_version.py',
        'test_d6_permission_denied_audit.py',
        'test_grant_service.py',
        'test_entry_point.py',
        'test_entry_contract.py',
        'test_permit.py',
        'test_policy_gate.py',
        'test_path_guard.py',
        'test_hash_service.py',
        'test_context.py',
        'test_grant_startup_resilience.py',
        'test_zzz_grant_startup_wiring.py'
    )
    'G1_d7_a_to_f' = @(
        'test_archive.py',
        'test_archive_service.py',
        'test_archive_task.py',
        'test_archive_probe_c2r1.py',
        'test_ingest_archive.py',
        'test_ingest_innext_a.py',
        'test_ingest_pipeline.py',
        'test_d7_e1_cloud_reconcile.py',
        'test_d7_e1_r1_cloud_read_assembly.py',
        'test_d7_e2_upload_service.py',
        'test_d7_e3_delete_service.py',
        'test_d7_e4_clean_service.py',
        'test_d7_e4_crypto_vault.py',
        'test_d7_e4_identity.py',
        'test_d7_e4r1_1_review_persist_redact.py',
        'test_d7_e4r1_2_remote_link_reverify.py',
        'test_d7_e4r1_3_remote_version_authority.py',
        'test_d7_e4r1_clean_identity.py',
        'test_d7_e4r1_redact_wiring.py',
        'test_d7_e4r1_review_gate.py',
        'test_d7_e4r1_vault_unlock.py',
        'test_d7_e4_redact_ext.py',
        'test_d7_e4_review_service.py',
        'test_d7_e4_vault_migration.py',
        'test_d7_f1_local_ingest_chain.py',
        'test_d7_f2_permission_task_chain.py',
        'test_d7_f3_cloud_isolation_chain.py',
        'test_d7_f4_concurrency_idempotency.py',
        'test_d7_f5_backup_restore_rollback.py',
        'test_d7_f_batch_integration.py',
        'test_database.py',
        'test_schema_migration.py',
        'test_recovery.py',
        'test_scheduler.py',
        'test_task_recovery_runtime.py',
        'test_progress.py',
        'test_tasks.py',
        'test_library_reader.py',
        'test_tags_group_preservation.py',
        'test_gateway.py',
        'test_history_reader_c2.py',
        'test_task_entry_integration.py',
        'test_versions_c1.py',
        'test_writer_batch_scope.py',
        'test_writer_batch_task.py',
        'test_writer_metadata.py'
    )
    'G2_production_gate' = @(
        'test_d7_batch_d_production_gate.py',
        'test_d5_r3_empty_change_production.py',
        'test_d6_entry_audit_gate.py',
        'test_d7_batch_d_r2_application_boot.py',
        'test_d7_batch_d_r2_trusted_mode.py'
    )
    'G3_g0_new' = @(
        'test_g0_d5_6_delete_identity_recheck.py',
        'test_g0_d5_9_empty_change_audit_events.py',
        'test_g0_d5_9_grant_only_deny_audit.py',
        'test_g0_d5_10_write_bypass_four_check.py'
    )
    'G4_qt_ui' = @(
        'test_ui_app.py',
        'test_ui_b5.py',
        'test_ui_c2_history.py',
        'test_ui_c2_r2_privacy.py',
        'test_ui_preview_consistency.py',
        'test_writer_preview_consistency.py',
        'test_d6_d_ui_presentation.py',
        'test_d6_d_privacy_leak_closure.py',
        'test_d6_d_privacy_platform_search.py',
        'test_d5_three_paths_chain.py'
    )
}

# ---------------------------------------------------------------------------
# 6. 分组执行函数（日志/结果全部落在本轮 RunId 专属目录）
# ---------------------------------------------------------------------------
function Invoke-PytestGroup {
    param(
        [string]$GroupName,
        [string[]]$FileNames,
        [switch]$FullSuite
    )

    Ensure-Dir $RunResultDir
    $logPath = Join-Path $RunLogDir ("{0}.log" -f $GroupName)
    $jsonPath = Join-Path $RunResultDir ("{0}.json" -f $GroupName)

    $pytestArgs = New-Object System.Collections.Generic.List[string]
    $pytestArgs.Add('-q'); $pytestArgs.Add('--tb=long'); $pytestArgs.Add('-rs')

    $fileLabel = ''
    if ($FullSuite) {
        $pytestArgs.Add($TestsDir)
        $fileLabel = 'tests/ (全量)'
    } else {
        $existing = @(); $missing = @()
        foreach ($fn in $FileNames) {
            $full = Join-Path $TestsDir $fn
            if (Test-Path -LiteralPath $full) { $existing += $full }
            else { $missing += $fn }
        }
        if ($missing.Count -gt 0) {
            Write-Warn2 ("[{0}] 缺失文件: {1}" -f $GroupName, ($missing -join ', '))
        }
        if ($existing.Count -eq 0) {
            $startedAt = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
            $result = [ordered]@{
                run_id = $RunId; group = $GroupName; status = 'blocked'
                command = '(无可用文件)'; exit_code = -1
                passed = 0; failed = 0; skipped = 0; errors = 0
                started_at = $startedAt; finished_at = $startedAt
                log = $logPath; missing = $missing
                note = '分组无可用测试文件，记阻断，不计通过'
            }
            $result | ConvertTo-Json -Depth 4 | Out-File -FilePath $jsonPath -Encoding UTF8
            $script:OverallFailed = $true
            $script:ExecutedGroups[$GroupName] = $result
            return $false
        }
        foreach ($f in $existing) { $pytestArgs.Add($f) }
        $fileLabel = ($existing.Count.ToString() + ' 个定向文件')
    }

    $startedAt = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    $cmdLine = ('"{0}" -m pytest {1}' -f $venvPy, ($pytestArgs -join ' '))

    # 日志先落命令与开始时间，pytest 输出以追加方式写入，结束后再写结束时间与退出码。
    ("命令: " + $cmdLine) | Out-File -FilePath $logPath -Encoding UTF8
    ("开始: " + $startedAt) | Out-File -FilePath $logPath -Append -Encoding UTF8
    Write-Step ("[{0}] 执行 {1}" -f $GroupName, $fileLabel)

    & $venvPy -m pytest @pytestArgs *>&1 | Tee-Object -FilePath $logPath -Append
    $code = $LASTEXITCODE
    $finishedAt = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'

    ("`n结束: " + $finishedAt) | Out-File -FilePath $logPath -Append -Encoding UTF8
    ("退出码: " + $code) | Out-File -FilePath $logPath -Append -Encoding UTF8

    $tail = Get-Content -LiteralPath $logPath -Tail 12 -ErrorAction SilentlyContinue
    $passed = 0; $failed = 0; $skipped = 0; $errors = 0
    foreach ($line in $tail) {
        if ($line -match '(\d+)\s+passed') { $passed = [int]$Matches[1] }
        if ($line -match '(\d+)\s+failed') { $failed = [int]$Matches[1] }
        if ($line -match '(\d+)\s+skipped') { $skipped = [int]$Matches[1] }
        if ($line -match '(\d+)\s+error')   { $errors  = [int]$Matches[1] }
    }

    $ok = ($code -eq 0 -and $failed -eq 0 -and $errors -eq 0)
    if (-not $ok) { $script:OverallFailed = $true }

    $result = [ordered]@{
        run_id = $RunId; group = $GroupName; status = $(if ($ok) { 'passed' } else { 'failed' })
        command = $cmdLine; exit_code = $code
        passed = $passed; failed = $failed; skipped = $skipped; errors = $errors
        started_at = $startedAt; finished_at = $finishedAt
        log = $logPath; missing = @()
    }
    $result | ConvertTo-Json -Depth 4 | Out-File -FilePath $jsonPath -Encoding UTF8
    $script:ExecutedGroups[$GroupName] = $result
    Write-Info ("[{0}] exit={1} passed={2} failed={3} skipped={4} errors={5}" -f $GroupName, $code, $passed, $failed, $skipped, $errors)
    return $ok
}

# ---------------------------------------------------------------------------
# 7. 按分组执行，最后全量；中断时未执行组标记 not-run，不继承旧轮次结论
# ---------------------------------------------------------------------------
$stoppedEarly = $false
foreach ($name in $Groups.Keys) {
    $ok = Invoke-PytestGroup -GroupName $name -FileNames $Groups[$name]
    if (-not $ok -and $StopOnFirstFailure) {
        Write-Warn2 "已按 -StopOnFirstFailure 在首个失败组后停止。"
        $stoppedEarly = $true
        break
    }
}

$fullSuiteRan = $false
if (-not ($stoppedEarly)) {
    Invoke-PytestGroup -GroupName 'G5_full_suite' -FullSuite
    $fullSuiteRan = $true
}

# 未执行分组清单（StopOnFirstFailure 中断时存在），写入 summary 但不计通过、不读旧结果。
$notRunGroups = @()
foreach ($name in $Groups.Keys) {
    if (-not $script:ExecutedGroups.Contains($name)) { $notRunGroups += $name }
}
if (-not $fullSuiteRan) { $notRunGroups += 'G5_full_suite' }

# ---------------------------------------------------------------------------
# 8. 汇总：只读本轮 RunResultDir 内的 JSON，不读取其他轮次 results 目录
# ---------------------------------------------------------------------------
$summaryPath = Join-Path $RunResultDir 'summary.json'
$summaryTxt  = Join-Path $RunResultDir 'summary.txt'

$allResults = @()
Get-ChildItem -LiteralPath $RunResultDir -Filter '*.json' |
    Where-Object { $_.Name -ne 'summary.json' } |
    ForEach-Object { $allResults += (Get-Content -LiteralPath $_.FullName -Raw | ConvertFrom-Json) }

$summary = [ordered]@{
    run_id          = $RunId
    baseline_sha    = $BaselineSha
    head_sha        = $headSha
    work_root       = $WorkRoot
    finished_at     = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')
    overall_passed  = (-not $script:OverallFailed)
    stopped_early   = $stoppedEarly
    executed_groups = @($allResults)
    not_run_groups  = $notRunGroups
}
$summary | ConvertTo-Json -Depth 5 | Out-File -FilePath $summaryPath -Encoding UTF8

"=== NCM 2.0 Windows 隔离验证汇总 ===" | Out-File -FilePath $summaryTxt -Encoding UTF8
"RunId: $RunId" | Out-File -FilePath $summaryTxt -Append -Encoding UTF8
"基线: $BaselineSha" | Out-File -FilePath $summaryTxt -Append -Encoding UTF8
"HEAD: $headSha" | Out-File -FilePath $summaryTxt -Append -Encoding UTF8
"整体通过: $(-not $script:OverallFailed)" | Out-File -FilePath $summaryTxt -Append -Encoding UTF8
foreach ($r in $allResults) {
    $line = ("{0}: status={1} exit={2} passed={3} failed={4} skipped={5} errors={6}" -f $r.group, $r.status, $r.exit_code, $r.passed, $r.failed, $r.skipped, $r.errors)
    $line | Out-File -FilePath $summaryTxt -Append -Encoding UTF8
}
if ($notRunGroups.Count -gt 0) {
    "未执行分组: " + ($notRunGroups -join ', ') | Out-File -FilePath $summaryTxt -Append -Encoding UTF8
}
Get-Content -LiteralPath $summaryTxt | ForEach-Object { Write-Host $_ }

# ---------------------------------------------------------------------------
# 9. 清理 / 现场保留：清理前重新校验隔离根身份、标记、结构与链接类型
# ---------------------------------------------------------------------------
function Remove-VerifyWorkRootSafe {
    param([string]$Root)

    # 1. 规范化且存在
    $norm = Get-NormalizedFull $Root
    if (-not (Test-Path -LiteralPath $norm)) { Write-Warn2 "隔离根不存在，无需清理: $norm"; return }

    # 2. 链接类型拒绝（防 Junction / SymbolicLink 绕过）
    $item = Get-Item -LiteralPath $norm -Force
    if ($item.LinkType -in @('Junction', 'SymbolicLink')) {
        Write-Warn2 "拒绝清理：隔离根为 $($item.LinkType)，可能指向外部目录: $norm"
        return
    }

    # 3. 再次通过安全根校验
    $guard = Test-IsAllowedWorkRoot $norm
    if (-not $guard.Ok) { Write-Warn2 ("拒绝清理：{0}" -f $guard.Reason); return }

    # 4. 专用标记存在且身份一致
    $marker = Read-Marker
    if ($null -eq $marker) { Write-Warn2 "拒绝清理：缺少专用标记文件: $MarkerPath"; return }
    $markerRoot = Get-NormalizedFull $marker.work_root
    if ($markerRoot -ne $norm) { Write-Warn2 "拒绝清理：标记身份不一致（标记=$markerRoot，当前=$norm）"; return }
    if ($marker.run_id -ne $RunId) { Write-Warn2 "拒绝清理：标记 RunId 不一致（标记=$($marker.run_id)，当前=$RunId）"; return }

    # 5. 期望子目录结构存在
    foreach ($d in $ExpectedSubDirs) {
        if (-not (Test-Path -LiteralPath (Join-Path $norm $d))) {
            Write-Warn2 "拒绝清理：缺少期望子目录 $d，结构不符: $norm"
            return
        }
    }

    Write-Info "校验通过，清理隔离根: $norm"
    Remove-Item -LiteralPath $norm -Recurse -Force -ErrorAction SilentlyContinue
}

if ($script:OverallFailed) {
    if (-not $KeepOnFailure) {
        Write-Warn2 "存在失败，现场保留在: $WorkRoot（日志: $RunLogDir；结果: $RunResultDir）"
    } else {
        Write-Warn2 "存在失败，按 -KeepOnFailure 保留现场: $WorkRoot"
    }
} elseif ($CleanupOnSuccess) {
    Remove-VerifyWorkRootSafe -Root $WorkRoot
} else {
    Write-Info "成功；隔离根保留在: $WorkRoot（加 -CleanupOnSuccess 可自动清理）"
}

if ($script:OverallFailed) { exit 1 } else { exit 0 }
