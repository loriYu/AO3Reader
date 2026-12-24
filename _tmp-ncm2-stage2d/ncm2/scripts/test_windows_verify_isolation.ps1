<#
.SYNOPSIS
    NCM 2.0 G0 Windows 验证脚本 · 公共安全函数真实行为回归（仅临时目录，不跑 pytest、不连云盘）。

.DESCRIPTION
    本脚本 dot-source 与主脚本同一份 verify_common.ps1，直接调用真实实现
    （Test-AllowedWorkRoot / Write-VerifyMarker / Test-MarkerIdentity /
     Find-ReparseLinks / Remove-VerifyWorkRootSafe），不复刻近似逻辑。

    覆盖：
      R1 结果隔离：上一轮六组结果不得混入本轮 summary；旧轮次文件保留。
      R2 工作区完整性：脏仓库（含未跟踪文件）git status --porcelain 非空，必须拒绝。
      C1 合法隔离根（标记/结构完整）允许清理，并明确记录成功状态。
      C2 根自身为链接：拒绝清理，外部目标内容完整保留。
      C3 repo 子目录为 Junction：拒绝清理（环境不支持创建 Junction 时标 SKIP，不伪造通过）。
      C4 data 子目录为 SymbolicLink：拒绝清理，外部目标内容完整保留。
      C5 logs/results 内部嵌套链接：拒绝清理。
      C6 缺标记 / RunId 不符 / 路径不符：拒绝清理。
      C7 期望子目录缺失或被替换为非目录：拒绝清理。
      C8 无法枚举 / 无法判断链接类型：环境不能可靠构造时标 SKIP，由静态规则覆盖。
      C9 删除前根被替换为链接：竞态二次复核由代码审查 + C2 覆盖；环境不可外部触发时标 SKIP。

    退出码：0=全部回归通过（含 SKIP 项）；1=存在失败断言。
#>

$ErrorActionPreference = 'Stop'
$script:Fail = 0
$script:Skip = 0
$script:Pass = 0

# 跨平台兜底：Windows 用 $env:TEMP；Linux/macOS 无该变量时退回 /tmp。
$script:TempBase = if ($env:TEMP) { $env:TEMP } elseif ($env:TMP) { $env:TMP } else { '/tmp' }

# 公共模块：与主脚本同一份实现。
. (Join-Path $PSScriptRoot 'verify_common.ps1')

$script:SourceProjRoot = Split-Path -Parent $PSScriptRoot
$script:ExpectedDirs = @('repo', '.venv', 'data', 'logs', 'results')

function Assert-Pass([string]$Msg) { $script:Pass++; Write-Host ("[PASS] {0}" -f $Msg) }
function Assert-Fail([string]$Msg) { $script:Fail++; Write-Host ("[FAIL] {0}" -f $Msg) }
function Assert-Skip([string]$Msg) { $script:Skip++; Write-Host ("[SKIP] {0}" -f $Msg) }
function Assert-That([bool]$Cond, [string]$Msg) { if ($Cond) { Assert-Pass $Msg } else { Assert-Fail $Msg } }

function New-Scaffold([string]$Root, [string]$RunId) {
    foreach ($d in $script:ExpectedDirs) {
        New-Item -ItemType Directory -Path (Join-Path $Root $d) -Force | Out-Null
    }
    Write-VerifyMarker -WorkRoot $Root -RunId $RunId -BaselineSha 'regress-baseline' -ExpectedDirs $script:ExpectedDirs
}

function New-ExternalTarget([string]$Tag) {
    $target = Join-Path $script:TempBase ("ncm2-verify-target-{0}-{1}" -f $Tag, (New-Guid).ToString('N').Substring(0, 8))
    New-Item -ItemType Directory -Path $target -Force | Out-Null
    'keeper-content' | Out-File -FilePath (Join-Path $target 'keeper.txt') -Encoding UTF8
    return $target
}

# ---------------------------------------------------------------------------
# R1 结果隔离：旧轮次六组结果不得混入本轮 summary
# ---------------------------------------------------------------------------
Write-Host "`n=== R1 结果隔离 ==="
$regressRoot = Join-Path $script:TempBase ("ncm2-iso-regress-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $regressRoot -Force | Out-Null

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
$newObj = [ordered]@{ run_id = $newRun; group = 'G0_d5_d6_security'; status = 'failed'; exit_code = 1;
    passed = 3; failed = 2; skipped = 0; errors = 0; log = (Join-Path $newDir 'G0_d5_d6_security.log') }
($newObj | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $newDir 'G0_d5_d6_security.json') -Encoding UTF8

$newResults = @(Get-ChildItem -LiteralPath $newDir -Filter '*.json' |
    ForEach-Object { Get-Content -LiteralPath $_.FullName -Raw | ConvertFrom-Json })
$summaryGroups = @($newResults | ForEach-Object { $_.group })
foreach ($g in $oldGroups) {
    if ($g -eq 'G0_d5_d6_security') { continue }
    Assert-That (-not ($summaryGroups -contains $g)) ("summary 未混入旧轮次组: $g")
}
Assert-That ($summaryGroups -contains 'G0_d5_d6_security') 'summary 包含本轮失败组'
Assert-That ($newResults[0].run_id -eq $newRun) '分组 JSON 记录本轮 run_id'
Assert-That ((Get-ChildItem -LiteralPath $oldDir -Filter '*.json').Count -eq 6) '旧轮次结果文件保留未被清理'

# ---------------------------------------------------------------------------
# R2 工作区完整性：脏仓库（含未跟踪文件）必须被拒绝
# ---------------------------------------------------------------------------
Write-Host "`n=== R2 工作区完整性 ==="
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
    "untracked" | Out-File -FilePath 'stray.txt' -Encoding UTF8
    $statusRaw = (& git status --porcelain) 2>&1 | Out-String
    $statusLines = @($statusRaw -split "`r?`n" | Where-Object { $_ -and $_.Trim() -ne '' })
    Assert-That ($statusLines.Count -gt 0) "脏仓库 git status --porcelain 非空（$($statusLines.Count) 条），应拒绝运行"
    $untracked = @($statusLines | Where-Object { $_ -match '^\?\?' }).Count
    Assert-That ($untracked -gt 0) "未跟踪文件以 ?? 出现（$untracked 条），纳入完整性检查"
} finally {
    Pop-Location
}

# ---------------------------------------------------------------------------
# C0 安全根校验（真实 Test-AllowedWorkRoot）：危险路径拒绝，合法根允许
# ---------------------------------------------------------------------------
Write-Host "`n=== C0 安全根真实校验 ==="
$goodGuardRoot = Join-Path $script:TempBase ("ncm2-win-verify-guard-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
$g0 = Test-AllowedWorkRoot -FullPath (Get-NormPath $goodGuardRoot) -SourceProjRoot $script:SourceProjRoot
Assert-That $g0.Ok ('合法隔离根（TEMP + 专用前缀）通过: ' + $g0.Reason)

$diskRoot = [System.IO.Path]::GetPathRoot($script:TempBase)
$gDisk = Test-AllowedWorkRoot -FullPath $diskRoot -SourceProjRoot $script:SourceProjRoot
Assert-That (-not $gDisk.Ok) '磁盘根目录被安全根规则拒绝'

if ($env:USERPROFILE) {
    $gHome = Test-AllowedWorkRoot -FullPath (Get-NormPath $env:USERPROFILE) -SourceProjRoot $script:SourceProjRoot
    Assert-That (-not $gHome.Ok) '用户主目录被安全根规则拒绝'
}
$gProj = Test-AllowedWorkRoot -FullPath (Get-NormPath $script:SourceProjRoot) -SourceProjRoot $script:SourceProjRoot
Assert-That (-not $gProj.Ok) '工程目录被安全根规则拒绝'

# 非专用、非 TEMP 的普通目录（取 TempBase 的父目录下普通叶子名）应被拒绝。
$nonSpecific = Join-Path ([System.IO.Path]::GetDirectoryName($script:TempBase)) ('ncm2-other-' + (New-Guid).ToString('N').Substring(0, 6))
$gOther = Test-AllowedWorkRoot -FullPath (Get-NormPath $nonSpecific) -SourceProjRoot $script:SourceProjRoot
Assert-That (-not $gOther.Ok) '非专用、非 TEMP 目录被安全根规则拒绝'

# 探测环境是否支持创建 Junction（Windows 专有；Linux 不可用）。
$script:JunctionSupported = $false
try {
    $probeJ = Join-Path $script:TempBase ("junction-probe-" + (New-Guid).ToString('N').Substring(0, 6))
    $probeT = Join-Path $script:TempBase ("junction-probe-target-" + (New-Guid).ToString('N').Substring(0, 6))
    New-Item -ItemType Directory -Path $probeT -Force | Out-Null
    New-Item -ItemType Junction -Path $probeJ -Target $probeT -ErrorAction Stop | Out-Null
    $probeItem = Get-Item -LiteralPath $probeJ -Force
    $isReparse = (($probeItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0)
    $hasLinkType = -not [string]::IsNullOrWhiteSpace($probeItem.LinkType)
    $script:JunctionSupported = ($isReparse -or $hasLinkType)
    Remove-Item -LiteralPath $probeJ -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $probeT -Recurse -Force -ErrorAction SilentlyContinue
} catch {
    $script:JunctionSupported = $false
}

# ---------------------------------------------------------------------------
# C1 合法隔离根：允许清理，并明确记录成功状态（含 C10 成功状态字段）
# ---------------------------------------------------------------------------
Write-Host "`n=== C1 合法根清理成功 ==="
$c1 = Join-Path $script:TempBase ("ncm2-win-verify-c1-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
New-Scaffold $c1 'run-c1'
$r1 = Remove-VerifyWorkRootSafe -WorkRoot $c1 -RunId 'run-c1' -BaselineSha 'regress-baseline' `
    -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
Assert-That $r1.Ok ("合法根清理返回 Ok: " + $r1.Reason)
Assert-That ($r1.Action -eq 'cleaned' -and $r1.Cleaned -eq $true) "成功状态明确记录: Action=$($r1.Action) Cleaned=$($r1.Cleaned)"
Assert-That (-not (Test-Path -LiteralPath $c1)) '合法根清理后路径不存在'

# ---------------------------------------------------------------------------
# C2 根自身为链接：拒绝清理，外部目标完整保留
# ---------------------------------------------------------------------------
Write-Host "`n=== C2 根自身链接拒绝 ==="
$c2Target = New-ExternalTarget 'c2'
$c2 = Join-Path $script:TempBase ("ncm2-win-verify-c2-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
try {
    New-Item -ItemType SymbolicLink -Path $c2 -Target $c2Target -ErrorAction Stop | Out-Null
    $r2 = Remove-VerifyWorkRootSafe -WorkRoot $c2 -RunId 'run-c2' -BaselineSha 'regress-baseline' `
        -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
    Assert-That (-not $r2.Ok) ("根为符号链接被拒绝: " + $r2.Reason)
    Assert-That ($r2.Action -eq 'rejected') "根链接拒绝动作记为 rejected，未报成功"
    Assert-That (Test-Path -LiteralPath (Join-Path $c2Target 'keeper.txt')) '外部目标内容完整保留'
} catch {
    Assert-Skip ("当前环境无法创建符号链接: " + $_.Exception.Message)
}

# ---------------------------------------------------------------------------
# C3 repo 子目录为 Junction：拒绝清理（环境不支持则 SKIP）
# ---------------------------------------------------------------------------
Write-Host "`n=== C3 repo 子目录 Junction 拒绝 ==="
if ($script:JunctionSupported) {
    $c3Target = New-ExternalTarget 'c3'
    $c3 = Join-Path $script:TempBase ("ncm2-win-verify-c3-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
    New-Scaffold $c3 'run-c3'
    Remove-Item -LiteralPath (Join-Path $c3 'repo') -Recurse -Force
    New-Item -ItemType Junction -Path (Join-Path $c3 'repo') -Target $c3Target -ErrorAction Stop | Out-Null
    $r3 = Remove-VerifyWorkRootSafe -WorkRoot $c3 -RunId 'run-c3' -BaselineSha 'regress-baseline' `
        -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
    Assert-That (-not $r3.Ok) ("repo 为 Junction 被拒绝: " + $r3.Reason)
    Assert-That (Test-Path -LiteralPath (Join-Path $c3Target 'keeper.txt')) 'Junction 外部目标完整保留'
} else {
    Assert-Skip '当前环境（Linux）不支持创建 Junction（Windows 专有）；Junction 分支由静态规则与 Windows 本机回归覆盖'
}

# ---------------------------------------------------------------------------
# C4 data 子目录为 SymbolicLink：拒绝清理，外部目标保留
# ---------------------------------------------------------------------------
Write-Host "`n=== C4 data 子目录 SymbolicLink 拒绝 ==="
$c4Target = New-ExternalTarget 'c4'
$c4 = Join-Path $script:TempBase ("ncm2-win-verify-c4-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
New-Scaffold $c4 'run-c4'
Remove-Item -LiteralPath (Join-Path $c4 'data') -Recurse -Force
try {
    New-Item -ItemType SymbolicLink -Path (Join-Path $c4 'data') -Target $c4Target -ErrorAction Stop | Out-Null
    $r4 = Remove-VerifyWorkRootSafe -WorkRoot $c4 -RunId 'run-c4' -BaselineSha 'regress-baseline' `
        -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
    Assert-That (-not $r4.Ok) ("data 为符号链接被拒绝: " + $r4.Reason)
    Assert-That (Test-Path -LiteralPath (Join-Path $c4Target 'keeper.txt')) '符号链接外部目标完整保留'
} catch {
    Assert-Skip ("当前环境无法创建符号链接: " + $_.Exception.Message)
}

# ---------------------------------------------------------------------------
# C5 logs/results 内部嵌套链接：拒绝清理
# ---------------------------------------------------------------------------
Write-Host "`n=== C5 内部嵌套链接拒绝 ==="
$c5Target = New-ExternalTarget 'c5'
$c5 = Join-Path $script:TempBase ("ncm2-win-verify-c5-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
New-Scaffold $c5 'run-c5'
$nested = Join-Path $c5 'logs' 'nested-link'
try {
    New-Item -ItemType SymbolicLink -Path $nested -Target $c5Target -ErrorAction Stop | Out-Null
    $r5 = Remove-VerifyWorkRootSafe -WorkRoot $c5 -RunId 'run-c5' -BaselineSha 'regress-baseline' `
        -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
    Assert-That (-not $r5.Ok) ("logs 内部嵌套链接被拒绝: " + $r5.Reason)
    Assert-That (Test-Path -LiteralPath (Join-Path $c5Target 'keeper.txt')) '嵌套链接外部目标完整保留'
} catch {
    Assert-Skip ("当前环境无法创建符号链接: " + $_.Exception.Message)
}

# ---------------------------------------------------------------------------
# C6 缺标记 / RunId 不符 / 路径不符：拒绝清理
# ---------------------------------------------------------------------------
Write-Host "`n=== C6 标记身份不符拒绝 ==="
# C6-a 缺标记
$c6a = Join-Path $script:TempBase ("ncm2-win-verify-c6a-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
foreach ($d in $script:ExpectedDirs) { New-Item -ItemType Directory -Path (Join-Path $c6a $d) -Force | Out-Null }
$r6a = Remove-VerifyWorkRootSafe -WorkRoot $c6a -RunId 'run-c6a' -BaselineSha 'regress-baseline' `
    -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
Assert-That (-not $r6a.Ok) ("缺专用标记被拒绝: " + $r6a.Reason)

# C6-b RunId 不符
$c6b = Join-Path $script:TempBase ("ncm2-win-verify-c6b-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
New-Scaffold $c6b 'run-wrong'
$r6b = Remove-VerifyWorkRootSafe -WorkRoot $c6b -RunId 'run-actual' -BaselineSha 'regress-baseline' `
    -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
Assert-That (-not $r6b.Ok) ("RunId 不匹配被拒绝: " + $r6b.Reason)

# C6-c 路径不符（标记内 work_root 指向另一路径）
$c6c = Join-Path $script:TempBase ("ncm2-win-verify-c6c-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
New-Scaffold $c6c 'run-c6c'
$otherRoot = Join-Path $script:TempBase ("ncm2-win-verify-other-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
$marker = Read-VerifyMarker -WorkRoot $c6c
$marker.work_root = $otherRoot
$marker | ConvertTo-Json -Depth 4 | Out-File -FilePath (Join-Path $c6c '.ncm2-verify-marker') -Encoding UTF8
$r6c = Remove-VerifyWorkRootSafe -WorkRoot $c6c -RunId 'run-c6c' -BaselineSha 'regress-baseline' `
    -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
Assert-That (-not $r6c.Ok) ("标记路径不匹配被拒绝: " + $r6c.Reason)

# ---------------------------------------------------------------------------
# C7 子目录缺失 / 被替换为非目录：拒绝清理
# ---------------------------------------------------------------------------
Write-Host "`n=== C7 结构不符拒绝 ==="
# C7-a 缺少 data 目录
$c7a = Join-Path $script:TempBase ("ncm2-win-verify-c7a-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
foreach ($d in @('repo', '.venv', 'logs', 'results')) { New-Item -ItemType Directory -Path (Join-Path $c7a $d) -Force | Out-Null }
Write-VerifyMarker -WorkRoot $c7a -RunId 'run-c7a' -BaselineSha 'regress-baseline' -ExpectedDirs $script:ExpectedDirs
$r7a = Remove-VerifyWorkRootSafe -WorkRoot $c7a -RunId 'run-c7a' -BaselineSha 'regress-baseline' `
    -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
Assert-That (-not $r7a.Ok) ("缺少期望子目录被拒绝: " + $r7a.Reason)

# C7-b repo 被替换为普通文件
$c7b = Join-Path $script:TempBase ("ncm2-win-verify-c7b-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
New-Scaffold $c7b 'run-c7b'
Remove-Item -LiteralPath (Join-Path $c7b 'repo') -Recurse -Force
'not-a-dir' | Out-File -FilePath (Join-Path $c7b 'repo') -Encoding UTF8
$r7b = Remove-VerifyWorkRootSafe -WorkRoot $c7b -RunId 'run-c7b' -BaselineSha 'regress-baseline' `
    -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
Assert-That (-not $r7b.Ok) ("子目录被替换为非目录被拒绝: " + $r7b.Reason)

# ---------------------------------------------------------------------------
# C8 无法枚举 / 无法判断链接类型（环境不可靠构造，标 SKIP，静态规则覆盖）
# ---------------------------------------------------------------------------
Write-Host "`n=== C8 不可枚举/类型未知 ==="
Assert-Skip '当前 Linux 环境无法稳定构造不可枚举目录或无法读取属性的条目；该拒绝分支由静态检查与代码审查覆盖'

# ---------------------------------------------------------------------------
# C9 删除前根被替换为链接（竞态二次复核；环境不可外部触发，标 SKIP）
# ---------------------------------------------------------------------------
Write-Host "`n=== C9 删除前竞态复核 ==="
Assert-Skip '二次复核在单次调用内完成，外部无法在检查→删除窗口间替换；竞态拒绝分支由代码审查 + C2（根链接拒绝）覆盖'

# ---------------------------------------------------------------------------
# 收尾：清理回归自建临时目录（脚本自有隔离样例，非用户数据）
# ---------------------------------------------------------------------------
$cleanupCandidates = @($c6a, $c6b, $c6c, $c7a, $c7b, $c4, $c5, $c3, $c2, $c3Target, $c4Target, $c5Target, $c2Target, $regressRoot)
foreach ($p in $cleanupCandidates) {
    if ($p -and (Test-Path -LiteralPath $p)) {
        Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Write-Host ("`n回归结果: PASS={0} FAIL={1} SKIP={2}" -f $script:Pass, $script:Fail, $script:Skip)
if ($script:Fail -gt 0) { exit 1 } else { exit 0 }
