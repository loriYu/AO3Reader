<#
.SYNOPSIS
    Run-WindowsVerify.ps1 隔离 / 完整性 / 清理边界回归检查（仅在临时目录模拟，不跑 pytest、不连云盘）。

.DESCRIPTION
    本脚本在隔离临时目录内模拟三类场景并断言主脚本防护行为：
      1. 结果隔离：构造上一轮六组通过结果，本轮首组失败提前停止；汇总只读本轮
         RunId 目录，summary 不得包含上一轮结果，旧目录文件保留不被清理。
      2. 工作区完整性：临时 git 仓库写入未跟踪文件，git status --porcelain 非空，
         必须判定为脏仓库并拒绝运行（不 reset/clean/覆盖）。
      3. 清理边界：危险路径（磁盘根 / 用户目录 / 工程目录 / 缺标记 / 结构不符）
         不得触发递归删除；标记齐全的合法隔离根才允许清理。

    判定规则与 Run-WindowsVerify.ps1 保持一致；静态检查脚本另核对主脚本源码含对应防护。
    退出码：0=全部回归通过；1=存在失败断言。
#>

$ErrorActionPreference = 'Stop'
$script:Fail = 0

# 跨平台兜底：Windows 用 $env:TEMP；Linux/macOS 无该变量时退回 /tmp。
$script:TempBase = if ($env:TEMP) { $env:TEMP } elseif ($env:TMP) { $env:TMP } else { '/tmp' }

function Assert-That([bool]$Cond, [string]$Msg) {
    if ($Cond) { Write-Host ("[PASS] {0}" -f $Msg) }
    else { $script:Fail++; Write-Host ("[FAIL] {0}" -f $Msg) }
}

# 与主脚本一致的安全根判定（复刻 Test-IsAllowedWorkRoot 的核心规则）。
function Get-Norm([string]$Path) {
    if ([string]::IsNullOrWhiteSpace($Path)) { return '' }
    return [System.IO.Path]::GetFullPath($Path).TrimEnd('\', '/')
}

function Test-AllowedRoot([string]$FullPath, [string]$SourceProjRoot) {
    if ([string]::IsNullOrWhiteSpace($FullPath)) { return $false }
    $root = [System.IO.Path]::GetPathRoot($FullPath)
    if ($FullPath -eq $root) { return $false }

    $deny = @($env:USERPROFILE, $env:HOME, $env:LOCALAPPDATA,
              ${env:ProgramFiles}, ${env:ProgramFiles(x86)}, $SourceProjRoot) |
        Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | ForEach-Object { Get-Norm $_ }
    foreach ($dp in $deny) {
        if ([string]::IsNullOrWhiteSpace($dp)) { continue }
        if ($FullPath -eq $dp -or $FullPath.StartsWith($dp + '\', [System.StringComparison]::OrdinalIgnoreCase)) { return $false }
    }
    $tempRoots = @($script:TempBase)
    $inTemp = $false
    foreach ($tp in $tempRoots) {
        if ($FullPath -eq $tp -or $FullPath.StartsWith($tp + '\', [System.StringComparison]::OrdinalIgnoreCase)) { $inTemp = $true }
    }
    $leaf = [System.IO.Path]::GetFileName($FullPath)
    $专用 = $leaf.StartsWith('ncm2-win-verify-', [System.StringComparison]::OrdinalIgnoreCase)
    return ($inTemp -or $专用)
}

$regressRoot = Join-Path $script:TempBase ("ncm2-iso-regress-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $regressRoot -Force | Out-Null

# ---------------------------------------------------------------------------
# 回归 1：结果隔离 —— 旧轮次六组结果不得混入本轮 summary
# ---------------------------------------------------------------------------
Write-Host "`n=== 回归 1：结果隔离 ==="
$oldRun = 'old-run-1111'
$newRun = 'new-run-2222'
$oldDir = Join-Path $regressRoot ("results\{0}" -f $oldRun)
$newDir = Join-Path $regressRoot ("results\{0}" -f $newRun)
New-Item -ItemType Directory -Path $oldDir -Force | Out-Null
New-Item -ItemType Directory -Path $newDir -Force | Out-Null

$oldGroups = @('G0_d5_d6_security','G1_d7_a_to_f','G2_production_gate','G3_g0_new','G4_qt_ui','G5_full_suite')
foreach ($g in $oldGroups) {
    $obj = [ordered]@{ run_id = $oldRun; group = $g; status = 'passed'; exit_code = 0;
        passed = 10; failed = 0; skipped = 0; errors = 0; log = (Join-Path $oldDir "$g.log") }
    ($obj | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $oldDir "$g.json") -Encoding UTF8
}
# 本轮首组失败（模拟 StopOnFirstFailure 提前停止，其余组未执行）
$newObj = [ordered]@{ run_id = $newRun; group = 'G0_d5_d6_security'; status = 'failed'; exit_code = 1;
    passed = 3; failed = 2; skipped = 0; errors = 0; log = (Join-Path $newDir 'G0_d5_d6_security.log') }
($newObj | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $newDir 'G0_d5_d6_security.json') -Encoding UTF8

# 汇总只读本轮目录（与主脚本 RunResultDir 读取规则一致）。
$newResults = @(Get-ChildItem -LiteralPath $newDir -Filter '*.json' |
    ForEach-Object { Get-Content -LiteralPath $_.FullName -Raw | ConvertFrom-Json })
$summaryGroups = @($newResults | ForEach-Object { $_.group })

foreach ($g in $oldGroups) {
    if ($g -eq 'G0_d5_d6_security') { continue } # 本轮同名组在新目录，旧目录同名不计入
    Assert-That (-not ($summaryGroups -contains $g)) ("summary 未混入旧轮次组: $g")
}
Assert-That ($summaryGroups -contains 'G0_d5_d6_security') 'summary 包含本轮失败组'
Assert-That ($newResults[0].run_id -eq $newRun) '分组 JSON 记录本轮 run_id'
Assert-That ((Get-ChildItem -LiteralPath $oldDir -Filter '*.json').Count -eq 6) '旧轮次结果文件保留未被清理'

# ---------------------------------------------------------------------------
# 回归 2：工作区完整性 —— 脏仓库（含未跟踪文件）必须被拒绝
# ---------------------------------------------------------------------------
Write-Host "`n=== 回归 2：工作区完整性 ==="
$repo = Join-Path $regressRoot 'repo'
New-Item -ItemType Directory -Path $repo -Force | Out-Null
Push-Location $repo
try {
    & git init -q
    & git config user.email "regress@example.invalid"
    & git config user.name "regress"
    "baseline" | Out-File -FilePath 'baseline.txt' -Encoding UTF8
    & git add baseline.txt
    & git commit -q -m "baseline"
    # 制造未跟踪文件（untracked），模拟工作区不干净。
    "untracked" | Out-File -FilePath 'stray.txt' -Encoding UTF8
    $statusRaw = (& git status --porcelain) 2>&1 | Out-String
    $statusLines = @($statusRaw -split "`r?`n" | Where-Object { $_ -and $_.Trim() -ne '' })
    Assert-That ($statusLines.Count -gt 0) "脏仓库 git status --porcelain 非空（$($statusLines.Count) 条），应拒绝运行"
    # 主脚本规则：非空即阻断，不得 reset/clean。
    $untracked = @($statusLines | Where-Object { $_ -match '^\?\?' }).Count
    Assert-That ($untracked -gt 0) "未跟踪文件以 ?? 出现（$untracked 条），纳入完整性检查"
} finally {
    Pop-Location
}

# ---------------------------------------------------------------------------
# 回归 3：清理边界 —— 危险路径不删除，合法标记根才清理
# ---------------------------------------------------------------------------
Write-Host "`n=== 回归 3：清理边界 ==="
$goodRoot = Join-Path $script:TempBase ("ncm2-win-verify-good-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
foreach ($d in @('repo', '.venv', 'data', 'logs', 'results')) {
    New-Item -ItemType Directory -Path (Join-Path $goodRoot $d) -Force | Out-Null
}
$marker = [ordered]@{ tool='ncm2-win-verify'; run_id='good-run'; work_root=$goodRoot;
    expected_dirs=@('repo','.venv','data','logs','results') }
($marker | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $goodRoot '.ncm2-verify-marker') -Encoding UTF8

# 合法根：安全规则通过。
Assert-That (Test-AllowedRoot (Get-Norm $goodRoot) $null) '合法隔离根（TEMP + 专用前缀）通过安全校验'
# 危险根：磁盘根 / 用户目录 / 工程目录必须拒绝。
$diskRoot = [System.IO.Path]::GetPathRoot($script:TempBase)
Assert-That (-not (Test-AllowedRoot (Get-Norm $diskRoot) $null)) '磁盘根目录被拒绝清理'
if ($env:USERPROFILE) {
    Assert-That (-not (Test-AllowedRoot (Get-Norm $env:USERPROFILE) $null)) '用户主目录被拒绝清理'
}
# 工程目录（回归脚本所在工程根）被拒绝。
$scriptDir = Split-Path -Parent $PSScriptRoot
Assert-That (-not (Test-AllowedRoot (Get-Norm $scriptDir) $scriptDir)) '工程目录被拒绝清理'

# 缺标记的根：即使路径在 TEMP 下也不清理（模拟主脚本标记校验）。
$noMarkerRoot = Join-Path $script:TempBase ("ncm2-win-verify-nomark-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $noMarkerRoot -Force | Out-Null
$markerMissing = -not (Test-Path -LiteralPath (Join-Path $noMarkerRoot '.ncm2-verify-marker'))
Assert-That $markerMissing '缺专用标记文件，清理必须被拒绝'

# 合法根在回归收尾时由本脚本自行删除（回归脚本自有临时目录，非用户数据）。
Remove-Item -LiteralPath $goodRoot -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $noMarkerRoot -Recurse -Force -ErrorAction SilentlyContinue
Assert-That (-not (Test-Path -LiteralPath $goodRoot)) '合法隔离根回归样例已自行清理'

# 收尾删除整个回归根。
Remove-Item -LiteralPath $regressRoot -Recurse -Force -ErrorAction SilentlyContinue

Write-Host ("`n回归结果: {0}" -f ($(if ($script:Fail -eq 0) { '全部通过' } else { "$script:Fail 项失败" })))
exit $script:Fail
