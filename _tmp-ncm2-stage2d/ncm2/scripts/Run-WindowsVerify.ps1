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
    固定基线：187313be4e2c7be64955b1cfcf20fa1ad0ad11e9
    请勿在本脚本内添加云端凭据、正式书库路径或生产写路径。
#>

[CmdletBinding()]
param(
    # 必须精确校验的基线提交 SHA；校验不一致即停止，不使用旧副本结果。
    [string]$BaselineSha = '187313be4e2c7be64955b1cfcf20fa1ad0ad11e9',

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

# 公共安全函数模块：主脚本与行为回归共用同一份实现（安全根 / 标记 / 链接扫描 / 安全清理）。
. (Join-Path $PSScriptRoot 'verify_common.ps1')

# 单轮 RunId（每轮独立）；隔离根 RootId（跨轮复用保持不变），下面按根是否存在确定。
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$short = (New-Guid).ToString('N').Substring(0, 8)
$RunId = "{0}-{1}" -f $stamp, $short
$RootId = ''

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
# 0.1 隔离根安全校验（公共模块 Test-AllowedWorkRoot）
# ---------------------------------------------------------------------------
# 解析并校验 WorkRoot；不满足则退出码 6（配置阻断）。
if ([string]::IsNullOrWhiteSpace($WorkRoot)) {
    $WorkRoot = Join-Path $env:TEMP ("ncm2-win-verify-{0}" -f $RunId)
}
$WorkRoot = Get-NormPath $WorkRoot
$rootGuard = Test-AllowedWorkRoot -FullPath $WorkRoot -SourceProjRoot $SourceProjectRoot
if (-not $rootGuard.Ok) {
    Write-Warn2 ("隔离根校验失败: {0}" -f $rootGuard.Reason)
    Write-Warn2 "未创建/删除任何目录；请使用系统 TEMP 下的专用隔离目录后重试。"
    exit 6
}

# 祖先路径链重解析点检查（必须在创建目录/写标记之前）：磁盘根到 WorkRoot 的
# 现存父级链及 TEMP/TMP 本身与父级链，任一级为 Junction/SymbolicLink/其他
# ReparsePoint、或属性不可读/类型未知/身份不可判，一律 fail-closed（退出码 6）。
# 本检查与后续创建之间仍有 TOCTOU 窗口，只能缩小不能消除。
$ancGuard = Test-AncestorPathLinks -WorkRoot $WorkRoot
if (-not $ancGuard.Ok) {
    Write-Warn2 ("祖先路径链校验失败: {0}" -f $ancGuard.Reason)
    Write-Warn2 "未创建/删除任何目录；请检查 TEMP/TMP 及其上级目录是否为链接后重试。"
    exit 6
}

$RepoDir      = Join-Path $WorkRoot 'repo'
$VenvDir      = Join-Path $WorkRoot '.venv'
$DataDir      = Join-Path $WorkRoot 'data'
$RunLogDir    = Join-Path (Join-Path $WorkRoot 'logs') $RunId
$RunResultDir = Join-Path (Join-Path $WorkRoot 'results') $RunId

$script:OverallFailed = $false
$script:EnvironmentOk = $true
$script:ExecutedGroups = [ordered]@{}

# 专用身份标记：RootId（隔离根稳定身份）+ 本轮 RunId（单轮独立）+ 基线 + 结构。
$ExpectedSubDirs = @('repo', '.venv', 'data', 'logs', 'results')

# 复用已有隔离根：核对 RootId / 路径 / 基线 / 结构，不要求标记 run_id 等于本轮 RunId；
# 缺失、旧格式、身份/路径/基线/结构不一致均拒绝复用，不删除、不覆盖既有目录。
if (Test-Path -LiteralPath $WorkRoot) {
    $existingMarker = Read-VerifyMarker -WorkRoot $WorkRoot
    if ($null -eq $existingMarker) {
        Write-Warn2 "隔离根已存在但缺少专用标记文件。拒绝复用，不删除、不覆盖；退出码 6。"
        exit 6
    }
    $RootId = [string]$existingMarker.root_id
    $reuseCheck = Test-RootIdentity -WorkRoot $WorkRoot -RootId $RootId -BaselineSha $BaselineSha -ExpectedDirs $ExpectedSubDirs
    if (-not $reuseCheck.Ok) {
        Write-Warn2 ("隔离根复用被拒绝: {0}" -f $reuseCheck.Reason)
        Write-Warn2 "不删除、不覆盖既有目录；请手动确认后另选隔离根，退出码 6。"
        exit 6
    }
    $null = Update-VerifyMarkerRun -WorkRoot $WorkRoot -RunId $RunId
    Write-Info "复用隔离根（RootId 身份校验通过）: $WorkRoot"
} else {
    $RootId = New-RootId
    Write-VerifyMarker -WorkRoot $WorkRoot -RootId $RootId -RunId $RunId -BaselineSha $BaselineSha -ExpectedDirs $ExpectedSubDirs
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
"时间(本地): $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')" | Out-File -FilePath $envLog -Append -Encoding UTF8
"OS: $osVer" | Out-File -FilePath $envLog -Append -Encoding UTF8
"Platform: $osPlat" | Out-File -FilePath $envLog -Append -Encoding UTF8
"Arch: $arch" | Out-File -FilePath $envLog -Append -Encoding UTF8
"PowerShell: $psVer" | Out-File -FilePath $envLog -Append -Encoding UTF8
"基线 SHA(期望): $BaselineSha" | Out-File -FilePath $envLog -Append -Encoding UTF8
"RootId: $RootId" | Out-File -FilePath $envLog -Append -Encoding UTF8
"RunId: $RunId" | Out-File -FilePath $envLog -Append -Encoding UTF8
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
# 4. 隔离环境变量（临时库 / 试用根 / 签名状态目录 / 离屏 Qt；不注入任何云端凭据）
# ---------------------------------------------------------------------------
# 隔离子目录：生产根 + 试用根 + 签名状态目录 + 用户态状态目录，全部必须严格位于
# WorkRoot 内部、非重解析点、身份可读。试用根与生产根同级平铺、不相交（配置层
# _check_trial_disjoint 拒绝父子嵌套）。
$TrialDir   = Join-Path $WorkRoot 'trial'
$SigningDir = Join-Path $WorkRoot 'signing'
$AppDataDir = Join-Path $WorkRoot 'appdata'

$isolatedDirs = @(
    @{ Label = '生产数据根';     Dir = $DataDir },
    @{ Label = '试用根';         Dir = $TrialDir },
    @{ Label = '签名状态目录';   Dir = $SigningDir },
    @{ Label = '用户态状态目录'; Dir = $AppDataDir }
)

# 创建前校验：空路径 / 规范化失败 / 等于隔离根 / 越出隔离根 / 祖先链重解析点 / 身份
# 不可读一律 fail-closed（退出码 6）。目录尚不存在时仅校验现存祖先链，不提前创建。
foreach ($entry in $isolatedDirs) {
    $pre = Test-IsolatedChildDir -WorkRoot $WorkRoot -Child $entry.Dir
    if (-not $pre.Ok) {
        Write-Warn2 ("隔离目录创建前校验失败: {0} -> {1}" -f $entry.Label, $pre.Reason)
        Write-Warn2 "未继续创建目录；拒绝回退真实用户目录 / 生产根，退出码 6。"
        exit 6
    }
}

foreach ($entry in $isolatedDirs) { Ensure-Dir $entry.Dir }

# 创建后二次校验（缩小 TOCTOU 窗口；复用隔离根时目录已存在，Present 分支抓链接替换 /
# 非目录 / 不可访问 / 身份不确定，不跟随链接目标）。
foreach ($entry in $isolatedDirs) {
    $post = Test-IsolatedChildDir -WorkRoot $WorkRoot -Child $entry.Dir
    if (-not $post.Ok) {
        Write-Warn2 ("隔离目录创建后校验失败: {0} -> {1}" -f $entry.Label, $post.Reason)
        Write-Warn2 "保留现场，退出码 6。"
        exit 6
    }
}

$env:NCM2_DATA_DIR = $DataDir
# 试用根只读 NCM2_TRIAL_DATA_DIR（不读 NCM2_DATA_DIR）；显式指向隔离 trial 目录，
# 避免缺省回落真实用户目录 ~/data_ncm2_trial。
$env:NCM2_TRIAL_DATA_DIR = $TrialDir
# 签名材料状态目录：app.py 装配链经 NCM2_SIGNING_DIR 注入 Windows DPAPI 后端目录；
# 未显式注入目录时后端回落 LOCALAPPDATA/NCM2，故把进程内 LOCALAPPDATA 一并
# 重定向到隔离根内，兜底直连构造 / 未传目录的装配，禁止写入真实用户 AppData。
$env:NCM2_SIGNING_DIR = $SigningDir
$env:LOCALAPPDATA = $AppDataDir
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONPATH = (Join-Path $ProjectRoot 'src')
foreach ($cred in @('NCM_CLOUD_TOKEN','NCM_BARE_TOKEN','ONEDRIVE_TOKEN','BIFENGLY_SECRET','WEBDAV_PASSWORD')) {
    if (Test-Path "Env:$cred") { Remove-Item "Env:$cred" -ErrorAction SilentlyContinue }
}

# 隔离路径解析结果落环境记录（只读留证，不代表业务测试通过）。
"隔离根: $WorkRoot" | Out-File -FilePath $envLog -Append -Encoding UTF8
"生产数据根(NCM2_DATA_DIR): $DataDir" | Out-File -FilePath $envLog -Append -Encoding UTF8
"试用根(NCM2_TRIAL_DATA_DIR): $TrialDir" | Out-File -FilePath $envLog -Append -Encoding UTF8
"签名状态目录(NCM2_SIGNING_DIR): $SigningDir" | Out-File -FilePath $envLog -Append -Encoding UTF8
"用户态状态目录(LOCALAPPDATA): $AppDataDir" | Out-File -FilePath $envLog -Append -Encoding UTF8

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
        'test_zzz_grant_startup_wiring.py',
        # D5 三路径授权写收口（MainWindow offscreen 闭环同时在 G4 覆盖）
        'test_d5_three_paths_chain.py',
        # 隔离边界 / 依赖边界 / 权威上下文 / 锁竞态 / 策略来源 / 跨进程授权与签名分发
        'test_config_trial_isolation.py',
        'test_d_alpha_dependency_boundary.py',
        'test_d_beta_context_events.py',
        'test_d_delta_authoritative_context.py',
        'test_d_delta_r1_batch_lock_race.py',
        'test_source_policy_wide.py',
        'test_uv7a_cross_process.py',
        'test_uv7b_signing.py'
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
        'test_writer_metadata.py',
        # 归档/历史来源探测与遗留来源接入
        'test_a26_r7_archive_source_probe.py',
        'test_a26_r8_legacy_sources.py',
        # 任务动作 / 识别命名 / 简介清洗 / 识别服务
        'test_b2_task_action.py',
        'test_b2b_identify_engine.py',
        'test_b2b_intro_clean.py',
        'test_b2b_recognition_engine.py',
        'test_b2b2_identify_service.py',
        # 广告扫描受控清洗 / 完结扫描
        'test_c2c5_ad_clean_service.py',
        'test_completion_scan_b1.py',
        # 云 E1 只读 / 凭据方案 / 回环主机 / E2 覆盖调度
        'test_d7_e1_r2_http_readonly.py',
        'test_d7_e1_r3_credential_scheme.py',
        'test_d7_e1_r4_loopback_host.py',
        'test_d7_e2_r2_overwrite_scheduler.py',
        # 摄入忽略清单 / 只读阅读器层
        'test_ingest_ignore_j1.py',
        'test_library_reader_d82.py',
        # C1 规则词库持久化与适用范围
        'test_ncm2_c1_rule_store.py',
        'test_ncm2_c1_target_scope.py',
        # 规则目录浏览 / 区间筛选服务规则
        'test_ncm2_d85_r2_rules_catalog.py',
        # P1-B 广告识别诊断纯函数 / 数据 / 服务 / 候选建议
        'test_ncm2_p1b_ad_diagnosis.py',
        'test_ncm2_p1b_engine.py',
        'test_ncm2_p1b_rules_data.py',
        'test_ncm2_p1b_service.py',
        'test_ncm2_p1b_suggestion.py',
        # P2 废行识别 / P3-2 作者兜底与快照一致
        'test_ncm2_p2_r2_junk_line.py',
        'test_ncm2_p3_2_author_body_fallback.py',
        'test_ncm2_p3_2_snapshot_parity.py',
        # P3-3 导入接线 / 单次扫描 / 资源 / 丢弃状态 / TXT 元数据
        'test_ncm2_p3_3_import_wiring.py',
        'test_ncm2_p3_3_r2_single_scan.py',
        'test_ncm2_p3_3_r3_resource.py',
        'test_ncm2_p3_3_r4_discard_state.py',
        'test_ncm2_p3_3_txt_meta.py',
        # 标签平台识别 / 重抽完结 / 接线
        'test_ncm2_p3_b1_tag_platform.py',
        'test_ncm2_p3_b2_reextract_completion.py',
        'test_ncm2_p3_b3_tag_platform_wiring.py',
        # 历史标题标签恢复调研 / 服务 / 受控回填
        'test_ncm2_tag_recovery_investigation.py',
        'test_tag_recovery_service.py',
        'test_tag_recovery_writer.py',
        # 待整理分组 / 待整理服务 / 预览服务 / 原因归类
        'test_pending_completion_grouping_b1.py',
        'test_pending_service.py',
        'test_preview_service.py',
        'test_reasons_b1.py',
        # 元数据编辑服务层闭环
        'test_writer_metadata_edit_loop.py'
    )
    'G2_production_gate' = @(
        'test_d7_batch_d_production_gate.py',
        'test_d5_r3_empty_change_production.py',
        'test_d6_entry_audit_gate.py',
        'test_d7_batch_d_r2_application_boot.py',
        'test_d7_batch_d_r2_trusted_mode.py',
        # 真实应用装配链路集成（create_application 启动装配）
        'test_ncm2_c1_app_integration.py'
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
        'test_d5_three_paths_chain.py',
        # 书架多选 / 详情隐私展示
        'test_b2_library_multiselect.py',
        'test_b2_r1_detail_privacy.py',
        # 识别/简介/完结扫描 UI 闭环
        'test_b2b2_identify_ui.py',
        'test_c2c5_r3_ui_loop.py',
        # 授权交互界面 / 详情预览 UI
        'test_d_gamma_security_status_ui.py',
        'test_detail_preview_ui.py',
        # 规则词库管理页 / 诊断预览 UI
        'test_ncm2_c1_rule_ui.py',
        'test_ncm2_p1b_ui.py',
        # 标签平台建议 UI / 区间筛选控件
        'test_ncm2_p3_b3_tag_platform_ui.py',
        'test_ncm2_d88_range_filter.py',
        # 标签恢复只读预览 UI
        'test_tag_recovery_ui.py',
        # 归档浏览 / 本地导入 / 元数据编辑闭环 / 书架页
        'test_ui_archive_d85.py',
        'test_ui_import_d83.py',
        'test_ui_import_meta_edit_loop.py',
        'test_ui_library_d82.py',
        'test_ui_meta_edit_loop.py',
        # 待整理页闭环 / 扫描建议 / 试用导入闭环
        'test_ui_pending_completion_e2e_b1.py',
        'test_ui_pending_scan_b1.py',
        'test_ui_pending.py',
        'test_ui_trial_import_loop.py'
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

# 未执行分组清单（公共函数推导；不读取旧轮次结果）。
$notRunGroups = @(Get-NotRunGroups -Executed $script:ExecutedGroups -AllNames @($Groups.Keys) -FullSuiteRan $fullSuiteRan)

# ---------------------------------------------------------------------------
# 8. 汇总：公共函数只读本轮 RunResultDir 内的 JSON，不读取其他轮次 results 目录
# ---------------------------------------------------------------------------
$summaryPath = Join-Path $RunResultDir 'summary.json'
$summaryTxt  = Join-Path $RunResultDir 'summary.txt'

$cleanupResult = @{ action = 'pending'; reason = '汇总前未进入清理阶段'; cleaned = $false; retained = $true }

# 公共函数收集本轮结果并做完整性校验（run_id 一致 / 必要字段齐全 / 状态与退出码一致 / 分组一一对应）；
# 目录不存在、不可枚举、损坏、run_id 不符、字段缺失、状态/退出码非法或矛盾、缺结果、重复、未知分组都记入错误并阻断，不静默丢弃。
$executedGroupNames = @($script:ExecutedGroups.Keys)
$readResult = Read-RoundResults -ResultDir $RunResultDir -RunId $RunId -ExpectedGroups $executedGroupNames
$allResults = @($readResult.Results)
$resultReadErrors = @($readResult.Errors)
$resultsIntegrityOk = $readResult.Ok
# 复核有效结果中是否存在 failed/blocked，不只依赖内存中的 OverallFailed。
$hasFailedOrBlocked = [bool]$readResult.HasFailedOrBlocked
if (-not $resultsIntegrityOk -or $hasFailedOrBlocked) {
    $script:OverallFailed = $true
}

$summary = [ordered]@{
    run_id          = $RunId
    root_id         = $RootId
    baseline_sha    = $BaselineSha
    head_sha        = $headSha
    work_root       = $WorkRoot
    finished_at     = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')
    overall_passed  = ((-not $script:OverallFailed) -and $resultsIntegrityOk)
    stopped_early   = $stoppedEarly
    executed_groups = @($allResults)
    not_run_groups  = $notRunGroups
    result_read_errors = $resultReadErrors
    cleanup         = $cleanupResult
}
$summary | ConvertTo-Json -Depth 5 | Out-File -FilePath $summaryPath -Encoding UTF8

"=== NCM 2.0 Windows 隔离验证汇总 ===" | Out-File -FilePath $summaryTxt -Encoding UTF8
"RunId: $RunId" | Out-File -FilePath $summaryTxt -Append -Encoding UTF8
"基线: $BaselineSha" | Out-File -FilePath $summaryTxt -Append -Encoding UTF8
"HEAD: $headSha" | Out-File -FilePath $summaryTxt -Append -Encoding UTF8
"整体通过: $($summary.overall_passed)" | Out-File -FilePath $summaryTxt -Append -Encoding UTF8
foreach ($r in $allResults) {
    $line = ("{0}: status={1} exit={2} passed={3} failed={4} skipped={5} errors={6}" -f $r.group, $r.status, $r.exit_code, $r.passed, $r.failed, $r.skipped, $r.errors)
    $line | Out-File -FilePath $summaryTxt -Append -Encoding UTF8
}
if ($resultReadErrors.Count -gt 0) {
    "结果完整性错误（阻断通过）:" | Out-File -FilePath $summaryTxt -Append -Encoding UTF8
    foreach ($re in $resultReadErrors) {
        "  - $re" | Out-File -FilePath $summaryTxt -Append -Encoding UTF8
    }
}
if ($notRunGroups.Count -gt 0) {
    "未执行分组: " + ($notRunGroups -join ', ') | Out-File -FilePath $summaryTxt -Append -Encoding UTF8
}
Get-Content -LiteralPath $summaryTxt | ForEach-Object { Write-Host $_ }

# ---------------------------------------------------------------------------
# 9. 现场处置：公共模块只做 fail-closed 校验与结构化记录，不执行自动递归删除。
#    无法保证不跟随 ReparsePoint 删除外部目标，故校验通过也保留隔离根与日志，
#    提示用户手动处理；-CleanupOnSuccess 不降低安全要求、不触发删除。
# ---------------------------------------------------------------------------
$cleanupResult = @{ action = 'not-requested'; reason = '未请求处置'; cleaned = $false; retained = $true }

if ($script:OverallFailed) {
    if (-not $KeepOnFailure) {
        Write-Warn2 "存在失败，现场保留在: $WorkRoot（日志: $RunLogDir；结果: $RunResultDir），需手动处理"
    } else {
        Write-Warn2 "存在失败，按 -KeepOnFailure 保留现场: $WorkRoot，需手动处理"
    }
} else {
    if ($CleanupOnSuccess) {
        # 开关仅触发安全校验与结构化记录；不删除任何目录/文件。
        $cleanupResult = Remove-VerifyWorkRootSafe -WorkRoot $WorkRoot -RootId $RootId -BaselineSha $BaselineSha `
            -SourceProjRoot $SourceProjectRoot -ExpectedDirs $ExpectedSubDirs
        if ($cleanupResult.Action -eq 'retained') {
            Write-Info ("校验通过，隔离根与日志保留待手动处理: {0}" -f $cleanupResult.Reason)
        } else {
            Write-Warn2 ("隔离根未通过处置校验（{0}）: {1}" -f $cleanupResult.Action, $cleanupResult.Reason)
        }
    } else {
        Write-Info "成功；隔离根与日志保留在: $WorkRoot，需手动处理（不做自动递归清理）"
    }
}

# 处置状态落盘：rejected/failed/retained/absent 原因与保留标记单独记录，不静默吞掉。
$cleanupResult | ConvertTo-Json -Depth 4 | Out-File -FilePath (Join-Path $RunResultDir 'cleanup.json') -Encoding UTF8
"处置状态: {0} ({1}) cleaned={2} retained={3}" -f $cleanupResult.Action, $cleanupResult.Reason, $cleanupResult.Cleaned, $cleanupResult.Retained |
    Out-File -FilePath $summaryTxt -Append -Encoding UTF8
$summary.cleanup = $cleanupResult
$summary | ConvertTo-Json -Depth 5 | Out-File -FilePath $summaryPath -Encoding UTF8

if ($script:OverallFailed) { exit 1 } else { exit 0 }
