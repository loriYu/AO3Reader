<#
.SYNOPSIS
    NCM 2.0 G0 Windows 验证脚本 · 公共安全函数真实行为回归（仅临时目录，不跑 pytest、不连云盘）。

.DESCRIPTION
    本脚本 dot-source 与主脚本同一份 verify_common.ps1，直接调用真实实现
    （Test-AllowedWorkRoot / New-RootId / Write-VerifyMarker / Test-RootIdentity /
     Read-RoundResults / Get-NotRunGroups / Find-ReparseLinks / Remove-VerifyWorkRootSafe），
    不复刻近似逻辑。

    覆盖：
      R1 结果隔离：旧轮次六组结果不得混入本轮 summary（真实 Read-RoundResults）；旧文件保留。
      R1b 结果完整性：旧 run_id 入目录 / 缺 run_id / run_id 不符 / JSON 损坏 / 字段缺失
         记入错误并阻断，合法本轮结果保留，磁盘异常文件不删。
      R1c 目录与分组完整性：目录不存在 / 不可枚举 / 空目录 / 缺结果 / 重复 group /
         未知 group / 未执行组不误判；真实 Read-RoundResults + ExpectedGroups 分组一一对应。
      R1d 状态/退出码语义：status 仅 passed/failed/blocked；exit_code 必须为整数；
         passed=0、failed=正整数(>0)、blocked=-1；矛盾/未知/类型非法阻断；合法 failed/blocked 保留结果集。
      R1e 退出码不重叠：failed 不得为 -1/0；blocked 不得为非 -1；越出 int 安全范围明确阻断，
         函数正常返回不因转换异常中断汇总。
      R2 工作区完整性：脏仓库（含未跟踪文件）git status --porcelain 非空，必须拒绝。
      R3 连续两轮复用：同一 RootId 两轮不同 RunId，结果互不混入；RootId 不变、RunId 不同；
         未执行组由真实 Get-NotRunGroups 推导。
      C0 安全根校验：危险路径拒绝，合法根允许。
      C1 合法隔离根：校验通过但保留现场（retained），不做自动递归删除。
      C2 根自身为链接：拒绝处置，外部目标内容完整保留。
      C3 repo 子目录为 Junction：拒绝处置（环境不支持创建 Junction 时标 SKIP，不伪造通过）。
      C4 data 子目录为 SymbolicLink：拒绝处置，外部目标内容完整保留。
      C5 logs/results 内部嵌套链接：拒绝处置。
      C6 缺标记 / RootId 不符 / 路径不符：拒绝处置。
      C7 期望子目录缺失或被替换为非目录：拒绝处置。
      C8 无法枚举 / 无法判断链接类型：环境不能可靠构造时标 SKIP，由静态规则覆盖。
      C9 处置前窗口替换：复核重扫全后代；环境不可在检查→处置窗口间外部触发时标 SKIP。
      C10 祖先路径链链接与身份四态：存在可读祖先允许；确认不存在仅允许出现在待创建叶子段；
         访问被拒绝、属性不可读、身份/类型不可确认一律拒绝。四态分类用真实 Presence 函数 +
         可控替身覆盖 ItemNotFound/UnauthorizedAccess/IOException/DirectoryNotFound/未返回对象；
         端到端 Links 替身验证拒绝、原因、未建根、未写标记、外部不变；真实 ACL 拒绝按平台可构造性
         判定，Linux 无法可靠模拟时如实 SKIP 并记原因，不计 PASS。
      C11 隔离子目录身份校验：空路径/等于隔离根/越界/链接替换/身份不可读拒绝，普通目录与待创建
         叶子段放行；trial/signing/appdata 被 Junction/符号链接替换的反例按环境可构造性区分真实
         测试 / 权限阻断 SKIP / 未覆盖，不把 SKIP 计作 PASS。

    退出码：0=全部回归通过（含 SKIP 项）；1=存在失败断言。
#>

$ErrorActionPreference = 'Stop'
$script:Fail = 0
$script:Skip = 0
$script:Pass = 0

# 跨平台兜底：Windows 用 $env:TEMP；Linux/macOS 无该变量时退回 /tmp。
$script:TempBase = if ($env:TEMP) { $env:TEMP } elseif ($env:TMP) { $env:TMP } else { '/tmp' }
# 宿主未提供 TEMP/TMP 时，以 TempBase 作为公共模块识别的临时根（Linux 回归环境适配；
# Windows 本机 TEMP/TMP 由系统提供，此兜底不改变 Windows 上的判定口径）。
if (-not $env:TEMP) { $env:TEMP = $script:TempBase }
if (-not $env:TMP) { $env:TMP = $script:TempBase }

# 公共模块：与主脚本同一份实现。
. (Join-Path $PSScriptRoot 'verify_common.ps1')

$script:SourceProjRoot = Split-Path -Parent $PSScriptRoot
$script:ExpectedDirs = @('repo', '.venv', 'data', 'logs', 'results')

function Assert-Pass([string]$Msg) { $script:Pass++; Write-Host ("[PASS] {0}" -f $Msg) }
function Assert-Fail([string]$Msg) { $script:Fail++; Write-Host ("[FAIL] {0}" -f $Msg) }
function Assert-Skip([string]$Msg) { $script:Skip++; Write-Host ("[SKIP] {0}" -f $Msg) }
function Assert-That([bool]$Cond, [string]$Msg) { if ($Cond) { Assert-Pass $Msg } else { Assert-Fail $Msg } }

function New-Scaffold {
    # 建隔离根目录结构并写根身份标记；返回 Root 路径与 RootId。
    param([string]$Root, [string]$RunId)
    $rootId = New-RootId
    foreach ($d in $script:ExpectedDirs) {
        New-Item -ItemType Directory -Path (Join-Path $Root $d) -Force | Out-Null
    }
    Write-VerifyMarker -WorkRoot $Root -RootId $rootId -RunId $RunId `
        -BaselineSha 'regress-baseline' -ExpectedDirs $script:ExpectedDirs
    return @{ Root = $Root; RootId = $rootId }
}

function New-ExternalTarget([string]$Tag) {
    $target = Join-Path $script:TempBase ("ncm2-verify-target-{0}-{1}" -f $Tag, (New-Guid).ToString('N').Substring(0, 8))
    New-Item -ItemType Directory -Path $target -Force | Out-Null
    'keeper-content' | Out-File -FilePath (Join-Path $target 'keeper.txt') -Encoding UTF8
    return $target
}

# 兼容 Windows PowerShell 5.1 与 PowerShell 7.x 的操作系统判断（纯函数，便于回归）。
# PS 5.1 无 $IsWindows 自动变量；$env:OS 在 Windows 上恒为 Windows_NT，Linux 上未设置。
# 仅当 PS 7.x 且无 OS 环境变量线索时，才回退读取 $IsWindows；5.1 不读取未定义变量。
function Test-IsWindowsPlatform {
    param([string]$OsEnv, [int]$PsMajor, [bool]$IsWinVar = $false)
    if ($OsEnv -eq 'Windows_NT') { return $true }
    if ($PsMajor -ge 6) { return [bool]$IsWinVar }
    return $false
}

# 运行期取 $IsWindows 回退值：仅 PS 7.x 读取该自动变量；PS 5.1 分支不触碰未定义变量。
function Get-RuntimeIsWinVar {
    if ($PSVersionTable.PSVersion.Major -ge 6) { return [bool]$IsWindows }
    return $false
}

# 读取 keeper 文件 SHA-256（十六进制小写）；不存在或读取失败返回 $null。
function Get-KeeperHash([string]$Dir) {
    $p = Join-Path $Dir 'keeper.txt'
    if (-not (Test-Path -LiteralPath $p)) { return $null }
    try {
        $bytes = [System.IO.File]::ReadAllBytes($p)
        $sha = [System.Security.Cryptography.SHA256]::Create()
        try { $hash = $sha.ComputeHash($bytes) } finally { $sha.Dispose() }
        return ([BitConverter]::ToString($hash) -replace '-', '').ToLower()
    } catch { return $null }
}

# 外部目标完整性断言：文件存在、可读、测试前后 SHA-256 完全一致；任一不满足记 FAIL。
function Assert-KeeperUnchanged {
    param([string]$Dir, [string]$BeforeHash, [string]$Label)
    $afterHash = Get-KeeperHash $Dir
    Assert-That ($null -ne $afterHash) ("$Label 外部目标 keeper 仍可读: " + $Dir)
    if ($null -ne $afterHash) {
        Assert-That ($afterHash -eq $BeforeHash) ("$Label 外部目标 keeper 内容/SHA-256 未变")
    }
}

# 完整比对两份 ACL 的 Access 规则集合（身份/权限/类型/继承/传播标志/是否继承而来），不只看 Deny 数量。
function Compare-AclRules {
    param($A, $B)
    $pick = { param($Acl) @($Acl.Access | ForEach-Object {
        "$($_.IdentityReference)|$($_.FileSystemRights)|$($_.AccessControlType)|$($_.InheritanceFlags)|$($_.PropagationFlags)|$($_.IsInherited)"
    } | Sort-Object) }
    $a = & $pick $A
    $b = & $pick $B
    return (($a -join '||') -eq ($b -join '||'))
}

# W1 目录访问探测：真正执行目录枚举（Get-ChildItem），而非只读目录元数据（Get-Item）。
# 只读元数据在 Read Deny 下仍能成功，无法证明内容访问被拒绝；枚举目录内容才需要 ListDirectory/Read 权限。
# 四态严格分类（不得把 Present / 普通 IO 错误 / 未知异常伪装成 Inaccessible）：
#   Present       —— 枚举成功（含空目录）；
#   Missing       —— ItemNotFoundException / DirectoryNotFoundException，确认路径不存在；
#   Inaccessible  —— 仅 UnauthorizedAccessException（访问拒绝）；
#   Indeterminate —— 其他 IO / 未知异常，身份不可确认，fail-closed 但不计为访问拒绝。
# Enumerator 为可注入委托（签名: param([string]$Path)）；生产路径不传，默认真实 Get-ChildItem 枚举。
function Test-W1DirectoryAccess {
    param(
        [string]$Path,
        [scriptblock]$Enumerator = { param($P) Get-ChildItem -LiteralPath $P -Force -ErrorAction Stop }
    )
    try {
        $null = & $Enumerator $Path
        return @{ State = 'Present'; Item = $null; Reason = '目录枚举成功' }
    } catch {
        $ex = $_.Exception
        if ($null -ne $ex) {
            $exType = $ex.GetType().FullName
            $exMsg  = $ex.Message
            if ($ex -is [System.Management.Automation.ItemNotFoundException] -or $ex -is [System.IO.DirectoryNotFoundException]) {
                return @{ State = 'Missing'; Item = $null; Reason = '确认不存在: ' + $exType + ' :: ' + $exMsg }
            }
            if ($ex -is [System.UnauthorizedAccessException]) {
                return @{ State = 'Inaccessible'; Item = $null; Reason = '访问被拒绝: UnauthorizedAccessException :: ' + $exMsg }
            }
        } else {
            $exType = '<unknown>'; $exMsg = '<unknown>'
        }
        return @{ State = 'Indeterminate'; Item = $null; Reason = '非访问拒绝异常，不可判为 Inaccessible: ' + $exType + ' :: ' + $exMsg }
    }
}

# 内存替身 ACL（仅故障回归用）：模拟 FileSecurity 的 Access 规则集合与 AddAccessRule 方法，
# 使编排/分类/恢复触发逻辑在无 Windows ACL 平台也能被真实调用；不参与祖先链判定。
function New-AclSham {
    $rules = New-Object System.Collections.ArrayList
    $o = [pscustomobject]@{ Access = $rules }
    $o | Add-Member -MemberType ScriptMethod -Name AddAccessRule -Value {
        param($rule) $this.Access.Add($rule) | Out-Null
    }
    return $o
}

# W1 临时目录处置决策：清理口径与 W1 验证/恢复状态分别记录，避免同一问题重复计数。
# 输入编排结果，返回 CanClean（是否可安全删除）、Retain（是否保留现场）、Note（口径说明）。
#   - RestoreOk=true：原始 ACL 已完整恢复并核验成功，可清理；
#   - 合法 Skip 且 Attempted=false（明确从未尝试修改）：未发生修改，无需恢复，可清理；
#   - 其余未恢复成功 / 状态不可信：保留现场。恢复失败已由三态分流记 Fail，此处不再重复记第二次恢复 FAIL。
# 注意：“从未触碰”只以 Attempted=false 为准；OriginalSaved 仅作观测字段，不得用 OR 放宽——
# OriginalSaved=false 但 Attempted=true 属矛盾/状态不可信，必须 fail-closed 保留现场，不得清理。
function Get-W1CleanupDecision {
    param($Result)
    $neverTouched = (-not $Result.Attempted)
    if ($Result.RestoreOk) {
        return [pscustomobject]@{ CanClean = $true; Retain = $false; Note = '原始 ACL 已完整恢复并核验成功' }
    }
    if ($Result.Classified -eq 'Skip' -and $neverTouched) {
        return [pscustomobject]@{ CanClean = $true; Retain = $false; Note = '合法 Skip：从未尝试修改（Attempted=false），未发生 ACL 修改，无需恢复' }
    }
    return [pscustomobject]@{ CanClean = $false; Retain = $true; Note = '未恢复成功或状态不可信，保留现场（恢复失败不重复计数）' }
}

# W1 临时目录清理动作（Remover 可注入，便于回归构造删除失败）。返回 Removed/Error；
# 清理失败属于清理问题，不归类为 ACL 恢复失败。只删除本轮创建的 Target。
function Invoke-W1TargetCleanup {
    param([string]$Target, [scriptblock]$Remover = { param($Path) Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction Stop })
    if (-not (Test-Path -LiteralPath $Target)) {
        return [pscustomobject]@{ Removed = $true; Error = '' }
    }
    try {
        & $Remover $Target
        if (Test-Path -LiteralPath $Target) {
            return [pscustomobject]@{ Removed = $false; Error = '删除后复查目录仍存在' }
        }
        return [pscustomobject]@{ Removed = $true; Error = '' }
    } catch {
        return [pscustomobject]@{ Removed = $false; Error = $_.Exception.Message }
    }
}

# W1 生产分流编排：三态分流 + 清理决策 + 清理动作，抽成可注入函数，使回归真实执行生产分支，
# 不另复制一套近似逻辑。Remover 可注入以构造清理成功/失败；返回分类、清理结果与失败归类。
# 失败归类互斥：RestoreFailure=三态 Fail（验证/恢复问题）；CleanupFailure=清理问题（非恢复失败）。
function Invoke-W1ProductionFlow {
    param(
        [object]$Result,
        [string]$Target,
        [scriptblock]$Remover = { param($Path) Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction Stop }
    )
    switch ($Result.Classified) {
        'Pass'  { $status = 'Pass' }
        'Skip'  { $status = 'Skip' }
        default { $status = 'Fail' }
    }
    $dec = Get-W1CleanupDecision -Result $Result
    $cleaned = $false; $cleanupError = ''
    if ($dec.CanClean) {
        $clean = Invoke-W1TargetCleanup -Target $Target -Remover $Remover
        $cleaned = $clean.Removed
        $cleanupError = $clean.Error
    }
    $restoreFailure = ($status -eq 'Fail')
    $cleanupFailure = ($dec.CanClean -and (-not $cleaned))
    # Retain 反映最终实际状态，而非清理前决策：仅现场确实清理成功才不保留；
    # 清理未执行、恢复失败、清理失败、删除后复查仍存在时一律保留现场。
    $retain = -not ($dec.CanClean -and $cleaned)
    return [pscustomobject]@{
        Status = $status; CanClean = $dec.CanClean; Retain = $retain; Note = $dec.Note
        Cleaned = $cleaned; CleanupError = $cleanupError
        RestoreFailure = $restoreFailure; CleanupFailure = $cleanupFailure
    }
}

# 生产三态分流 + 清理结果记账（生产 Windows 块与回归共用同一套归类逻辑，不另写近似复刻）。
# 按 Flow.Status 定三态票；清理失败单独记一条清理问题 FAIL；不可清理仅记 INFO 不计票。
# 清理成功确认只写日志、不累加三态计数，避免把“已清理”误计为 PASS。
# RecordGlobal 开关：默认开启（生产记账），生产块显式传入即写全局 $script:Pass/Skip/Fail；
# 回归注入场景必须显式传 -RecordGlobal:$false，只算增量归类、不把故意注入的失败票计入全局汇总。
# 返回 dPass/dSkip/dFail 仅为归类增量，生产不再把返回增量手动叠加到全局（避免重复记账）。
function Invoke-W1ProductionTally {
    param($Flow, $Reason, [string]$Target, [switch]$RecordGlobal = $true)
    $pass = 0; $skip = 0; $fail = 0
    switch ($Flow.Status) {
        'Pass' { $pass = 1; if ($RecordGlobal) { Assert-Pass ("W1 Windows ACL 拒绝读取被真实函数判定为不可访问，原始 ACL 已完整恢复: " + $Reason) } }
        'Skip' { $skip = 1; if ($RecordGlobal) { Assert-Skip ("W1 Windows 受控 ACL 构造失败（环境不可构造，尚未改动 ACL）: " + $Reason) } }
        'Fail' { $fail = 1; if ($RecordGlobal) { Assert-Fail ("W1 Windows 夹具/验证/恢复未通过: " + $Reason) } }
    }
    if ($Flow.CanClean) {
        if (-not $Flow.Cleaned) {
            $fail = 1
            if ($RecordGlobal) { Assert-Fail ("W1 测试目录删除失败（现场保留，清理失败非恢复失败）: " + $Target + " : " + $Flow.CleanupError) }
        } elseif ($RecordGlobal) {
            Write-Host "[PASS] W1 测试目录及测试文件已清理"
        }
    } elseif ($RecordGlobal) {
        Write-Host ("[INFO] W1 保留现场: " + $Target + " :: " + $Flow.Note)
    }
    return [pscustomobject]@{ dPass = $pass; dSkip = $skip; dFail = $fail }
}

# 仅抵消本轮人为注入的生产记账票（按 Tally 返回的 dPass/dSkip/dFail）。
# 口径：只减注入增量，绝不触碰断言产生的 PASS/FAIL。顺序必须是：
#   基线 → 注入 → 读取实际增量 → 抵消注入票 → 再执行 Assert-That；
# 断言在抵消之后产生，其 PASS/FAIL 才会保留进最终汇总，不会被整体回滚清掉。
function Undo-W1InjectedTally {
    param($Tally)
    $script:Pass -= [int]$Tally.dPass
    $script:Skip -= [int]$Tally.dSkip
    $script:Fail -= [int]$Tally.dFail
}

# 反向自检：证明“断言失败票不会被回滚、注入生产票不污染最终汇总”。
# 流程：基线 → 注入生产票 → 故意制造一个可控错误断言（产生断言 FAIL）→ 核对断言 FAIL 已产生
#       → 只抵消注入票 → 核对注入票清零、断言 FAIL 仍保留在汇总。
# 仅在 $env:W1_TALLY_FAULT_SELFTEST -eq '1' 时由脚本末尾触发，正常回归不运行。
function Invoke-W1TallyFaultSelfTest {
    param(
        [string]$Tag,
        [object]$Result,
        [scriptblock]$Remover = { param($Path) Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction Stop },
        [int]$ExpPass,
        [int]$ExpSkip,
        [int]$ExpFail
    )
    $target = New-ExternalTarget $Tag
    $flow = Invoke-W1ProductionFlow -Result $Result -Target $target -Remover $Remover
    $p0=$script:Pass; $s0=$script:Skip; $f0=$script:Fail
    $t = Invoke-W1ProductionTally -Flow $flow -Reason '反向自检' -Target $target
    # 抵消前快照注入增量（局部变量，不在此阶段产生断言票）。
    $dp=$script:Pass-$p0; $ds=$script:Skip-$s0; $df=$script:Fail-$f0
    # 只抵消本轮注入的生产记账票，不动后续断言票。
    Undo-W1InjectedTally -Tally $t
    # 抵消后立刻核对注入票已清零（此时尚未产生新的断言票）。
    Assert-That ($script:Pass - $p0 -eq 0) ("反向自检 $Tag：注入 PASS 票已抵消，不污染最终汇总")
    Assert-That ($script:Skip - $s0 -eq 0) ("反向自检 $Tag：注入 SKIP 票已抵消，不污染最终汇总")
    Assert-That ($script:Fail - $f0 -eq 0) ("反向自检 $Tag：注入 FAIL 票已抵消，不污染最终汇总")
    # 注入增量与预期一致（本断言成功产生的 PASS 属断言票，保留进汇总）。
    Assert-That ($dp -eq $ExpPass -and $ds -eq $ExpSkip -and $df -eq $ExpFail) ("反向自检 $Tag：返回增量与预期一致")
    # 故意制造一个可控错误预期：该断言必须记一条断言 FAIL，且不能被后续抵消清掉。
    Assert-That $false ("反向自检 $Tag：可控错误预期必须产生一条断言 FAIL")
    Assert-That ($script:Fail - $f0 -eq 1) ("反向自检 $Tag：断言 FAIL 抵消注入后仍保留在汇总")
    Invoke-W1TargetCleanup -Target $target | Out-Null
}

# W1 受控 ACL 夹具构造 → 真实拒绝验证 → 原始 ACL 恢复 的可注入编排。
# Reader/Writer/Presence 为可注入委托；生产路径用真实 Get-Acl/Set-Acl/Test-W1DirectoryAccess（目录枚举探测），
# 故障回归注入替身，覆盖“Set-Acl 成功后读取失败”“Set-Acl 调用异常、修改状态无法确认”两类。
# 状态分四步记录：原始已保存、首次 Set-Acl 已尝试、首次 Set-Acl 已成功、夹具读取完成。
# 返回结构化结果：OriginalSaved/Attempted/Applied/FixtureRead/VerifyOk/RestoreAttempted/RestoreOk/Classified/Reason。
function Invoke-W1AclFixture {
    param(
        [string]$Target,
        [string]$Me,
        [scriptblock]$Reader = { param($Path) Get-Acl -LiteralPath $Path },
        [scriptblock]$Writer = { param($Path, $Acl) Set-Acl -LiteralPath $Path -AclObject $Acl },
        [scriptblock]$Presence = { param($Path) Test-W1DirectoryAccess -Path $Path },
        [scriptblock]$RuleFactory = { param($Identity, $Rights, $Type) New-Object System.Security.AccessControl.FileSystemAccessRule($Identity, $Rights, $Type) },
        [switch]$SkipVerify
    )
    $r = [ordered]@{
        OriginalSaved = $false; Attempted = $false; Applied = $false; FixtureRead = $false
        VerifyOk = $false; RestoreAttempted = $false; RestoreOk = $false
        Classified = 'Skip'; Reason = ''
    }
    $originalAcl = $null; $fixtureAcl = $null

    # 阶段一/二：保存原始 ACL → 建立夹具（无关 Write Deny）→ 保存夹具基准。
    try {
        $originalAcl = & $Reader $Target
        $r.OriginalSaved = $true
        $fixture = & $Reader $Target
        $writeDeny = & $RuleFactory $Me 'Write' 'Deny'
        $fixture.AddAccessRule($writeDeny)
        $r.Attempted = $true
        & $Writer $Target $fixture
        $r.Applied = $true
        $fixtureAcl = & $Reader $Target
        $r.FixtureRead = $true
    } catch {
        $r.Reason = $_.Exception.Message
        # 只有能证明尚未尝试修改、且没有任何修改发生（原始未保存，或首次 Set-Acl 尚未尝试）才记 SKIP；
        # 一旦 Set-Acl 已尝试，修改状态无法确认，一律记 FAIL。
        if (-not $r.OriginalSaved -or -not $r.Attempted) { $r.Classified = 'Skip' }
        else { $r.Classified = 'Fail' }
    }

    # 阶段三：施加本次 Read Deny 并做真实拒绝验证（仅夹具建成后；异常/不符记 FAIL）。
    if ($r.Applied -and -not $SkipVerify) {
        try {
            $deny = & $RuleFactory $Me 'Read' 'Deny'
            $denyAcl = & $Reader $Target
            $denyAcl.AddAccessRule($deny)
            & $Writer $Target $denyAcl
            $pres = & $Presence $Target
            # 仅 UnauthorizedAccessException 判定为访问拒绝（Inaccessible）；Missing / Indeterminate / Present 均不得放行。
            if ($pres.State -eq 'Inaccessible' -and $pres.Reason -match 'UnauthorizedAccessException') {
                $r.VerifyOk = $true
            } else {
                $r.Reason = "验证未拒绝: $($pres.State) $($pres.Reason)"; $r.Classified = 'Fail'
            }
        } catch {
            $r.Reason = $_.Exception.Message; $r.Classified = 'Fail'
        }
    }

    # 阶段四：只要原始 ACL 已保存就必须尝试恢复；先回夹具基准（非空才回），再回原始 ACL。
    if ($null -ne $originalAcl) {
        $r.RestoreAttempted = $true
        try {
            if ($null -ne $fixtureAcl) { & $Writer $Target $fixtureAcl }
            & $Writer $Target $originalAcl
            $after = & $Reader $Target
            if (Compare-AclRules -A $after -B $originalAcl) {
                $r.RestoreOk = $true
                # 规则集合一致后，再真实枚举一次：恢复后目录必须可枚举（Present），否则仍判恢复未完成。
                $afterPres = & $Presence $Target
                if ($afterPres.State -ne 'Present') {
                    $r.Reason = "恢复后重新枚举未成功: $($afterPres.State) $($afterPres.Reason)"
                    $r.RestoreOk = $false
                }
            } else { $r.Reason = '恢复后 ACL 与原始规则集合不一致' }
        } catch {
            $r.Reason = $_.Exception.Message; $r.RestoreOk = $false
        }
    }

    # 最终三态收口：
    #   Pass —— 真实拒绝验证成功且原始 ACL 完整恢复并核验成功（全部必要条件满足）；
    #   Skip —— 仅限尚未尝试修改、且能证明没有发生修改的环境构造失败；
    #   Fail —— 真实验证失败、Set-Acl 后异常、恢复失败或状态无法确认。
    # SkipVerify 仅供故障替身回归，不得让生产跳过真实拒绝验证后被判 Pass。
    $success = $r.OriginalSaved -and $r.Attempted -and $r.Applied -and $r.FixtureRead `
        -and $r.VerifyOk -and $r.RestoreAttempted -and $r.RestoreOk -and (-not $SkipVerify)
    if ($success) { $r.Classified = 'Pass' }
    elseif ($r.RestoreAttempted -and -not $r.RestoreOk) { $r.Classified = 'Fail' }
    elseif ($r.Classified -ne 'Fail') { $r.Classified = 'Skip' }

    return [pscustomobject]$r
}

# 祖先链故障替身：仅对指定故障路径触发对应异常 / 返回 null，其余路径走真实 Get-Item。
# 用于在不另写近似判定逻辑的前提下，让真实 Test-AncestorPathLinks/Presence 走到对应分支。
function New-AncestorFaultLookup {
    param([string]$FaultPath, [string]$FaultKind)
    $lookup = {
        param([string]$P)
        if ([string]::Equals($P, $FaultPath, [System.StringComparison]::OrdinalIgnoreCase)) {
            switch ($FaultKind) {
                'unauth' { throw [System.UnauthorizedAccessException]::new('simulated access denied') }
                'io'     { throw [System.IO.IOException]::new('simulated io failure') }
                'null'   { return $null }
            }
        }
        return Get-Item -LiteralPath $P -Force -ErrorAction Stop
    }
    return $lookup.GetNewClosure()
}

# 端到端阻断断言：拒绝 + 原因明确 + 未建根 + 未写标记 + 外部目标不变（SHA-256 比对）。
function Assert-AncestorRejected {
    param([object]$Guard, [string]$Root, [string]$External, [string]$Label, [string]$BeforeHash)
    Assert-That (-not $Guard.Ok) ("$Label 被拒绝: " + $Guard.Reason)
    Assert-That (-not [string]::IsNullOrWhiteSpace($Guard.Reason)) ("$Label 拒绝原因明确")
    Assert-That (-not (Test-Path -LiteralPath $Root)) ("$Label 未创建隔离根目录")
    Assert-That (-not (Test-Path -LiteralPath (Join-Path $Root '.ncm2-verify-marker'))) ("$Label 未写身份标记")
    Assert-KeeperUnchanged -Dir $External -BeforeHash $BeforeHash -Label $Label
}

# ---------------------------------------------------------------------------
# P 平台判断兼容（纯函数，覆盖 PS 5.1 / PS 7.x Windows / Linux 三种情形）
# ---------------------------------------------------------------------------
Write-Host "`n=== P 平台判断兼容性（Test-IsWindowsPlatform 纯函数）==="
$p1 = Test-IsWindowsPlatform -OsEnv 'Windows_NT' -PsMajor 5 -IsWinVar $false
Assert-That $p1 'P1 Windows PowerShell 5.1（无 $IsWindows 变量）判为 Windows'
$p2 = Test-IsWindowsPlatform -OsEnv 'Windows_NT' -PsMajor 7 -IsWinVar $true
Assert-That $p2 'P2 PowerShell 7.x + Windows 判为 Windows'
$p3 = Test-IsWindowsPlatform -OsEnv 'Unix' -PsMajor 7 -IsWinVar $false
Assert-That (-not $p3) 'P3 PowerShell 7.x + Linux 判为非 Windows'
$p4 = Test-IsWindowsPlatform -OsEnv 'Windows_NT' -PsMajor 5
Assert-That $p4 'P4 PS 5.1 不传 IsWinVar 时仍按 OS 环境判为 Windows'
# 当前运行环境实际判断；Windows 本机 ACL 构造/恢复分支未在本机实测。
$pCur = Test-IsWindowsPlatform -OsEnv $env:OS -PsMajor $PSVersionTable.PSVersion.Major -IsWinVar (Get-RuntimeIsWinVar)
Write-Host ("[INFO] 当前环境平台判断: IsWindows={0}；PS={1}；Windows 本机 ACL 分支未实测" -f $pCur, $PSVersionTable.PSVersion)

# K1 keeper 哈希：可读非空、内容变化后改变、文件缺失返回 null（判失败）。
$k1Dir = Join-Path $script:TempBase ('keeper-probe-' + (New-Guid).ToString('N').Substring(0, 6))
New-Item -ItemType Directory -Path $k1Dir -Force | Out-Null
$k1File = Join-Path $k1Dir 'keeper.txt'
'keeper-content' | Out-File -FilePath $k1File -Encoding UTF8
$k1h1 = Get-KeeperHash $k1Dir
Assert-That (-not [string]::IsNullOrWhiteSpace($k1h1)) 'K1 keeper 哈希可读非空'
'keeper-tampered' | Out-File -FilePath $k1File -Encoding UTF8
$k1h2 = Get-KeeperHash $k1Dir
Assert-That ($k1h2 -ne $k1h1) 'K1 keeper 内容变化后哈希改变'
Remove-Item -LiteralPath $k1File -Force
$k1h3 = Get-KeeperHash $k1Dir
Assert-That ($null -eq $k1h3) 'K1 keeper 缺失返回 null（判失败）'

# ---------------------------------------------------------------------------
# R1 结果隔离：旧轮次六组结果不得混入本轮 summary（真实 Read-RoundResults）
# ---------------------------------------------------------------------------
Write-Host "`n=== R1 结果隔离（真实 Read-RoundResults）==="
$regressRoot = Join-Path $script:TempBase ("ncm2-iso-regress-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $regressRoot -Force | Out-Null

$oldRun = 'old-run-1111'
$newRun = 'new-run-2222'
$oldDir = Join-Path $regressRoot ("results\{0}" -f $oldRun)
$newDir = Join-Path $regressRoot ("results\{0}" -f $newRun)
New-Item -ItemType Directory -Path $oldDir -Force | Out-Null
New-Item -ItemType Directory -Path $newDir -Force | Out-Null

$oldGroups = @('G1_d7_a_to_f','G2_production_gate','G3_g0_new','G4_qt_ui','G5_full_suite','G0_d5_d6_security')
foreach ($g in $oldGroups) {
    $obj = [ordered]@{ run_id = $oldRun; group = $g; status = 'passed'; exit_code = 0;
        passed = 10; failed = 0; skipped = 0; errors = 0; log = (Join-Path $oldDir "$g.log") }
    ($obj | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $oldDir "$g.json") -Encoding UTF8
}
$newObj = [ordered]@{ run_id = $newRun; group = 'G0_d5_d6_security'; status = 'failed'; exit_code = 1;
    passed = 3; failed = 2; skipped = 0; errors = 0; log = (Join-Path $newDir 'G0_d5_d6_security.log') }
($newObj | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $newDir 'G0_d5_d6_security.json') -Encoding UTF8

# 调用公共模块真实汇总收集函数（带 RunId 完整性 + 分组一一对应校验），不自行复刻筛选。
$newRead = Read-RoundResults -ResultDir $newDir -RunId $newRun -ExpectedGroups @('G0_d5_d6_security')
$newResults = @($newRead.Results)
Assert-That $newRead.Ok ('本轮结果完整性校验通过，无错误: ' + ($newRead.Errors -join '; '))
$summaryGroups = @($newResults | ForEach-Object { $_.group })
foreach ($g in @('G1_d7_a_to_f','G2_production_gate','G3_g0_new','G4_qt_ui','G5_full_suite')) {
    Assert-That (-not ($summaryGroups -contains $g)) ("summary 未混入旧轮次组: $g")
}
Assert-That ($summaryGroups -contains 'G0_d5_d6_security') 'summary 包含本轮失败组（失败结果保留）'
Assert-That ($newResults[0].run_id -eq $newRun) '分组 JSON 记录本轮 run_id'
Assert-That ((Get-ChildItem -LiteralPath $oldDir -Filter '*.json').Count -eq 6) '旧轮次结果文件保留未被清理'

# ---------------------------------------------------------------------------
# R1b 结果完整性：旧 run_id 入目录 / 缺 run_id / run_id 不符 / JSON 损坏 / 字段缺失
#     必须记入错误并阻断，不静默丢弃；合法本轮结果保留；磁盘旧文件不删。
# ---------------------------------------------------------------------------
Write-Host "`n=== R1b 结果完整性校验（真实 Read-RoundResults）==="
$resBad = Join-Path $regressRoot ("results\{0}" -f 'bad-run-3333')
New-Item -ItemType Directory -Path $resBad -Force | Out-Null
$curRun = 'cur-run-4444'

# 1) 合法本轮结果
$okObj = [ordered]@{ run_id = $curRun; group = 'G0_d5_d6_security'; status = 'passed'; exit_code = 0;
    passed = 4; failed = 0; skipped = 0; errors = 0; log = (Join-Path $resBad 'ok.log') }
($okObj | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $resBad 'ok.json') -Encoding UTF8

# 2) 旧轮次结果放入当前目录（run_id 不匹配）
$staleObj = [ordered]@{ run_id = 'stale-run-9999'; group = 'G1_d7_a_to_f'; status = 'passed'; exit_code = 0;
    passed = 1; failed = 0; skipped = 0; errors = 0; log = (Join-Path $resBad 'stale.log') }
($staleObj | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $resBad 'stale.json') -Encoding UTF8

# 3) 缺少 run_id
$noRun = [ordered]@{ group = 'G2_production_gate'; status = 'passed'; exit_code = 0;
    passed = 1; failed = 0; skipped = 0; errors = 0; log = (Join-Path $resBad 'norun.log') }
($noRun | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $resBad 'norun.json') -Encoding UTF8

# 4) run_id 不匹配（显式写成别的值）
$mismatch = [ordered]@{ run_id = 'other-run-0000'; group = 'G3_g0_new'; status = 'passed'; exit_code = 0;
    passed = 1; failed = 0; skipped = 0; errors = 0; log = (Join-Path $resBad 'mismatch.log') }
($mismatch | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $resBad 'mismatch.json') -Encoding UTF8

# 5) JSON 格式损坏
'{ this is : not valid json ,,, ' | Out-File -FilePath (Join-Path $resBad 'broken.json') -Encoding UTF8

# 6) 必要字段缺失（缺 log）
$noField = [ordered]@{ run_id = $curRun; group = 'G4_qt_ui'; status = 'passed'; exit_code = 0;
    passed = 1; failed = 0; skipped = 0; errors = 0 }
($noField | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $resBad 'nofield.json') -Encoding UTF8

$badRead = Read-RoundResults -ResultDir $resBad -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That (-not $badRead.Ok) '完整性异常被识别：整体校验 Ok=false（阻断通过）'
Assert-That ($badRead.Errors.Count -ge 5) ("错误条数 >=5（实测 $($badRead.Errors.Count)），覆盖五类异常")
$badGroups = @($badRead.Results | ForEach-Object { $_.group })
Assert-That ($badGroups -contains 'G0_d5_d6_security') '合法本轮结果仍被收集'
Assert-That (-not ($badGroups -contains 'G1_d7_a_to_f')) '旧轮次(不匹配)结果未混入'
Assert-That (-not ($badGroups -contains 'G2_production_gate')) '缺 run_id 结果未混入'
Assert-That (-not ($badGroups -contains 'G3_g0_new')) 'run_id 不匹配结果未混入'
Assert-That (-not ($badGroups -contains 'G4_qt_ui')) '缺字段结果未混入'
$diskCount = (Get-ChildItem -LiteralPath $resBad -Filter '*.json').Count
Assert-That ($diskCount -eq 6) "异常结果文件保留在磁盘（$diskCount 个），未被静默删除"

# ---------------------------------------------------------------------------
# R1c 分组完整性：目录不存在 / 不可枚举 / 空目录 / 缺结果 / 重复 group / 未知 group /
#     未执行组不误判；全部走真实 Read-RoundResults（ExpectedGroups 为本轮已执行清单）。
# ---------------------------------------------------------------------------
Write-Host "`n=== R1c 结果目录与分组完整性（真实 Read-RoundResults）==="

function New-RoundResultFile {
    param([string]$Dir, [string]$Run, [string]$Group, [string]$FileName,
          [string]$Status = 'passed', [int]$ExitCode = 0)
    $o = [ordered]@{ run_id = $Run; group = $Group; status = $Status; exit_code = $ExitCode;
        passed = 1; failed = 0; skipped = 0; errors = 0; log = (Join-Path $Dir "$Group.log") }
    ($o | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $Dir $FileName) -Encoding UTF8
}

# R1c-1 正常完整：两组齐全，一一对应 → Ok=true，缺失/重复/未知均为空。
$dirFull = Join-Path $regressRoot 'results\full-c'
New-Item -ItemType Directory -Path $dirFull -Force | Out-Null
New-RoundResultFile -Dir $dirFull -Run $curRun -Group 'G0_d5_d6_security' -FileName 'G0_d5_d6_security.json'
New-RoundResultFile -Dir $dirFull -Run $curRun -Group 'G1_d7_a_to_f' -FileName 'G1_d7_a_to_f.json'
$fullRead = Read-RoundResults -ResultDir $dirFull -RunId $curRun -ExpectedGroups @('G0_d5_d6_security', 'G1_d7_a_to_f')
Assert-That $fullRead.Ok ('正常完整结果目录 Ok=true: ' + ($fullRead.Errors -join '; '))
Assert-That (@($fullRead.MissingGroups).Count -eq 0) '完整目录无缺失分组'
Assert-That (@($fullRead.DuplicateGroups).Count -eq 0) '完整目录无重复分组'
Assert-That (@($fullRead.UnknownGroups).Count -eq 0) '完整目录无未知分组'

# R1c-2 空目录：有已执行分组但无任何结果 → Ok=false，缺失该组。
$dirEmpty = Join-Path $regressRoot 'results\empty-c'
New-Item -ItemType Directory -Path $dirEmpty -Force | Out-Null
$emptyRead = Read-RoundResults -ResultDir $dirEmpty -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That (-not $emptyRead.Ok) '空结果目录 Ok=false（阻断通过）'
Assert-That (@($emptyRead.MissingGroups) -contains 'G0_d5_d6_security') '空目录已执行分组记入 MissingGroups'

# R1c-3 目录不存在 → Ok=false。
$missingDir = Join-Path $regressRoot 'results\absent-c'
$absentRead = Read-RoundResults -ResultDir $missingDir -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That (-not $absentRead.Ok) '结果目录不存在 Ok=false（阻断通过）'
Assert-That ($absentRead.Errors.Count -ge 1) '目录不存在已记入明确 Errors'

# R1c-4 目录无法枚举：环境不能可靠模拟时标 SKIP（保留 Windows 专用验证项，不伪造通过）。
# Linux 专用模拟依赖 id/chmod 权限位；Windows 无对应权限位模型，平台分支下直接 SKIP，不调用 Linux 命令。
$dirNoEnum = Join-Path $regressRoot 'results\noenum-c'
New-Item -ItemType Directory -Path $dirNoEnum -Force | Out-Null
$r1c4IsWin = Test-IsWindowsPlatform -OsEnv $env:OS -PsMajor $PSVersionTable.PSVersion.Major -IsWinVar (Get-RuntimeIsWinVar)
if ($r1c4IsWin) {
    Assert-Skip 'R1c-4 无法枚举目录：Windows 平台无 Linux id/chmod 权限位模型，不可用该方式模拟目录不可枚举（Linux 专用模拟项跳过；Windows ACL 拒绝路径由 W1 段另行验证）'
} else {
    $isRoot = $false
    try { if ([int](& id -u) -eq 0) { $isRoot = $true } } catch { $isRoot = $false }
    if ($isRoot) {
        Assert-Skip '无法枚举目录：当前为 root 可穿透权限，Linux 不可可靠模拟（保留 Windows 专用验证项）'
    } else {
        & chmod 000 $dirNoEnum
        $probeFailed = $false
        try { $null = @(Get-ChildItem -LiteralPath $dirNoEnum -Filter '*.json' -ErrorAction Stop) }
        catch { $probeFailed = $true }
        & chmod 755 $dirNoEnum
        if (-not $probeFailed) {
            Assert-Skip '无法枚举目录：当前环境仍可穿透读取，不可靠模拟（保留 Windows 专用验证项）'
        } else {
            $noEnumRead = Read-RoundResults -ResultDir $dirNoEnum -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
            Assert-That (-not $noEnumRead.Ok) '目录无法枚举 Ok=false（阻断通过）'
            Assert-That ($noEnumRead.Errors -join '; ' -match '无法枚举') '枚举失败记入明确 Errors'
        }
    }
}

# R1c-5 已执行分组缺少结果 → Ok=false，缺失该组。
$dirMiss = Join-Path $regressRoot 'results\miss-c'
New-Item -ItemType Directory -Path $dirMiss -Force | Out-Null
New-RoundResultFile -Dir $dirMiss -Run $curRun -Group 'G0_d5_d6_security' -FileName 'G0_d5_d6_security.json'
$missRead = Read-RoundResults -ResultDir $dirMiss -RunId $curRun -ExpectedGroups @('G0_d5_d6_security', 'G1_d7_a_to_f')
Assert-That (-not $missRead.Ok) '已执行分组缺结果 Ok=false（阻断通过）'
Assert-That (@($missRead.MissingGroups) -contains 'G1_d7_a_to_f') '缺失分组记入 MissingGroups'
Assert-That (-not (@($missRead.MissingGroups) -contains 'G0_d5_d6_security')) '已有分组不误判缺失'

# R1c-6 同一 group 两份结果 → Ok=false，重复分组。
$dirDup = Join-Path $regressRoot 'results\dup-c'
New-Item -ItemType Directory -Path $dirDup -Force | Out-Null
New-RoundResultFile -Dir $dirDup -Run $curRun -Group 'G0_d5_d6_security' -FileName 'g0-a.json'
New-RoundResultFile -Dir $dirDup -Run $curRun -Group 'G0_d5_d6_security' -FileName 'g0-b.json'
$dupRead = Read-RoundResults -ResultDir $dirDup -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That (-not $dupRead.Ok) '同组两份结果 Ok=false（阻断通过）'
Assert-That (@($dupRead.DuplicateGroups) -contains 'G0_d5_d6_security') '重复分组记入 DuplicateGroups'

# R1c-7 出现清单外未知分组 → Ok=false，未知分组。
$dirUnk = Join-Path $regressRoot 'results\unk-c'
New-Item -ItemType Directory -Path $dirUnk -Force | Out-Null
New-RoundResultFile -Dir $dirUnk -Run $curRun -Group 'G0_d5_d6_security' -FileName 'G0_d5_d6_security.json'
New-RoundResultFile -Dir $dirUnk -Run $curRun -Group 'G9_x_unknown' -FileName 'G9_x_unknown.json'
$unkRead = Read-RoundResults -ResultDir $dirUnk -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That (-not $unkRead.Ok) '未知分组结果 Ok=false（阻断通过）'
Assert-That (@($unkRead.UnknownGroups) -contains 'G9_x_unknown') '清单外分组记入 UnknownGroups'

# R1c-8 未执行分组无文件：不在清单内，不要求结果，不误判缺失 → Ok=true。
$dirNr = Join-Path $regressRoot 'results\nr-c'
New-Item -ItemType Directory -Path $dirNr -Force | Out-Null
New-RoundResultFile -Dir $dirNr -Run $curRun -Group 'G0_d5_d6_security' -FileName 'G0_d5_d6_security.json'
$nrRead = Read-RoundResults -ResultDir $dirNr -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That $nrRead.Ok ('未执行组无文件不误判缺失 Ok=true: ' + ($nrRead.Errors -join '; '))
Assert-That (@($nrRead.MissingGroups).Count -eq 0) '未执行组不进入 MissingGroups'

# ---------------------------------------------------------------------------
# R1d 状态/退出码语义一致性（真实 Read-RoundResults）：
#     status 仅 passed/failed/blocked；exit_code 必须为整数；passed=0、failed=正整数(>0)、blocked=-1。
# ---------------------------------------------------------------------------
Write-Host "`n=== R1d 状态与退出码语义校验（真实 Read-RoundResults）==="

# R1d-1 合法混合：passed/0、failed/1、blocked/-1 → Ok=true，三份保留，HasFailedOrBlocked=true。
$dirStatus = Join-Path $regressRoot 'results\status-d'
New-Item -ItemType Directory -Path $dirStatus -Force | Out-Null
New-RoundResultFile -Dir $dirStatus -Run $curRun -Group 'G0_d5_d6_security' -FileName 'G0_d5_d6_security.json' -Status 'passed' -ExitCode 0
New-RoundResultFile -Dir $dirStatus -Run $curRun -Group 'G1_d7_a_to_f' -FileName 'G1_d7_a_to_f.json' -Status 'failed' -ExitCode 1
New-RoundResultFile -Dir $dirStatus -Run $curRun -Group 'G2_production_gate' -FileName 'G2_production_gate.json' -Status 'blocked' -ExitCode -1
$stRead = Read-RoundResults -ResultDir $dirStatus -RunId $curRun -ExpectedGroups @('G0_d5_d6_security', 'G1_d7_a_to_f', 'G2_production_gate')
Assert-That $stRead.Ok ('合法状态组合 Ok=true: ' + ($stRead.Errors -join '; '))
$stGroups = @($stRead.Results | ForEach-Object { $_.group })
Assert-That ($stGroups -contains 'G1_d7_a_to_f') '合法 failed 结果保留在结果集（不当损坏丢弃）'
Assert-That ($stGroups -contains 'G2_production_gate') '合法 blocked 结果保留在结果集（不当损坏丢弃）'
Assert-That $stRead.HasFailedOrBlocked '存在 failed/blocked 结果时 HasFailedOrBlocked=true（不依赖内存标志）'

# R1d-2 仅 passed/0 → Ok=true，HasFailedOrBlocked=false。
$dirPass = Join-Path $regressRoot 'results\pass-d'
New-Item -ItemType Directory -Path $dirPass -Force | Out-Null
New-RoundResultFile -Dir $dirPass -Run $curRun -Group 'G0_d5_d6_security' -FileName 'G0_d5_d6_security.json' -Status 'passed' -ExitCode 0
$passRead = Read-RoundResults -ResultDir $dirPass -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That $passRead.Ok ('仅 passed 结果 Ok=true: ' + ($passRead.Errors -join '; '))
Assert-That (-not $passRead.HasFailedOrBlocked) '仅 passed 结果 HasFailedOrBlocked=false'

# R1d-3 passed + 非零退出码 → 矛盾，Ok=false，该文件不进结果集。
$dirPassBad = Join-Path $regressRoot 'results\passbad-d'
New-Item -ItemType Directory -Path $dirPassBad -Force | Out-Null
New-RoundResultFile -Dir $dirPassBad -Run $curRun -Group 'G0_d5_d6_security' -FileName 'p5.json' -Status 'passed' -ExitCode 5
$passBadRead = Read-RoundResults -ResultDir $dirPassBad -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That (-not $passBadRead.Ok) 'passed + 非零退出码 Ok=false（矛盾阻断）'
Assert-That ($passBadRead.Errors -join ';' -match '退出码非零') 'passed 非零矛盾记入明确错误'
Assert-That (-not (@($passBadRead.Results | ForEach-Object { $_.group }) -contains 'G0_d5_d6_security')) '矛盾文件不混入有效结果集'

# R1d-4 failed + 0 退出码 → 非法（failed 必须正整数），Ok=false。
$dirFailZero = Join-Path $regressRoot 'results\failzero-d'
New-Item -ItemType Directory -Path $dirFailZero -Force | Out-Null
New-RoundResultFile -Dir $dirFailZero -Run $curRun -Group 'G0_d5_d6_security' -FileName 'f0.json' -Status 'failed' -ExitCode 0
$failZeroRead = Read-RoundResults -ResultDir $dirFailZero -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That (-not $failZeroRead.Ok) 'failed + 0 退出码 Ok=false（非法阻断）'
Assert-That ($failZeroRead.Errors -join ';' -match '正整数') 'failed/0 记入明确错误（必须正整数）'

# R1d-5 未知 status → Ok=false。
$dirWeird = Join-Path $regressRoot 'results\weird-d'
New-Item -ItemType Directory -Path $dirWeird -Force | Out-Null
New-RoundResultFile -Dir $dirWeird -Run $curRun -Group 'G0_d5_d6_security' -FileName 'weird.json' -Status 'weird' -ExitCode 0
$weirdRead = Read-RoundResults -ResultDir $dirWeird -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That (-not $weirdRead.Ok) '未知 status Ok=false（阻断）'
Assert-That ($weirdRead.Errors -join ';' -match '未知 status') '未知状态记入明确错误'

# R1d-6 exit_code 为字符串 → 类型非法，Ok=false。
$dirStrCode = Join-Path $regressRoot 'results\strcode-d'
New-Item -ItemType Directory -Path $dirStrCode -Force | Out-Null
$strCodeObj = [ordered]@{ run_id = $curRun; group = 'G0_d5_d6_security'; status = 'passed'; exit_code = '2';
    passed = 1; failed = 0; skipped = 0; errors = 0; log = (Join-Path $dirStrCode 'G0_d5_d6_security.log') }
($strCodeObj | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $dirStrCode 'strcode.json') -Encoding UTF8
$strCodeRead = Read-RoundResults -ResultDir $dirStrCode -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That (-not $strCodeRead.Ok) 'exit_code 字符串 Ok=false（类型非法阻断）'
Assert-That ($strCodeRead.Errors -join ';' -match '类型非法') '字符串退出码记入类型非法错误'

# R1d-7 exit_code 缺失 → 缺字段，Ok=false。
$dirNoCode = Join-Path $regressRoot 'results\nocode-d'
New-Item -ItemType Directory -Path $dirNoCode -Force | Out-Null
$noCodeObj = [ordered]@{ run_id = $curRun; group = 'G0_d5_d6_security'; status = 'passed';
    passed = 1; failed = 0; skipped = 0; errors = 0; log = (Join-Path $dirNoCode 'G0_d5_d6_security.log') }
($noCodeObj | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $dirNoCode 'nocode.json') -Encoding UTF8
$noCodeRead = Read-RoundResults -ResultDir $dirNoCode -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That (-not $noCodeRead.Ok) '缺少 exit_code Ok=false（字段缺失阻断）'
Assert-That ($noCodeRead.Errors -join ';' -match '缺少必要字段: exit_code') '缺 exit_code 记入明确错误'

# R1d-8 失败/阻断结果保留在结果集，但整体不可通过：dirStatus 已验证保留；
#     HasFailedOrBlocked 供主脚本汇总复核，不依赖内存 OverallFailed。
Assert-That $stRead.HasFailedOrBlocked 'failed/blocked 结果纳入汇总阻断判定（保留结果但整体不通过）'

# ---------------------------------------------------------------------------
# R1e failed/blocked 退出码严格不重叠 + 越界整数安全阻断（真实 Read-RoundResults）：
#     passed=0；failed=正整数(>0)；blocked=-1；其余组合一律阻断，越界不抛转换异常。
# ---------------------------------------------------------------------------
Write-Host "`n=== R1e 退出码不重叠与越界阻断（真实 Read-RoundResults）==="

# R1e-1 failed + 2（正整数）合法：结果保留，HasFailedOrBlocked=true，整体仍不可通过。
$dirFail2 = Join-Path $regressRoot 'results\fail2-e'
New-Item -ItemType Directory -Path $dirFail2 -Force | Out-Null
New-RoundResultFile -Dir $dirFail2 -Run $curRun -Group 'G0_d5_d6_security' -FileName 'f2.json' -Status 'failed' -ExitCode 2
$fail2Read = Read-RoundResults -ResultDir $dirFail2 -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That $fail2Read.Ok ('failed + 2 退出码合法: ' + ($fail2Read.Errors -join '; '))
Assert-That ($fail2Read.HasFailedOrBlocked) 'failed/2 合法但计入 HasFailedOrBlocked（整体失败）'
Assert-That (@($fail2Read.Results | ForEach-Object { $_.group }) -contains 'G0_d5_d6_security') 'failed/2 合法结果保留在结果集'

# R1e-2 failed + -1 非法：与 blocked 专用退出码重叠，阻断。
$dirFailNeg = Join-Path $regressRoot 'results\failneg-e'
New-Item -ItemType Directory -Path $dirFailNeg -Force | Out-Null
New-RoundResultFile -Dir $dirFailNeg -Run $curRun -Group 'G0_d5_d6_security' -FileName 'fneg.json' -Status 'failed' -ExitCode -1
$failNegRead = Read-RoundResults -ResultDir $dirFailNeg -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That (-not $failNegRead.Ok) 'failed + -1 退出码 Ok=false（与 blocked 重叠，阻断）'
Assert-That ($failNegRead.Errors -join ';' -match '正整数') 'failed/-1 记入明确错误（必须正整数 >0）'
Assert-That (-not (@($failNegRead.Results | ForEach-Object { $_.group }) -contains 'G0_d5_d6_security')) 'failed/-1 非法文件不混入有效结果集'

# R1e-3 blocked + 1 非法：blocked 专用退出码必须 -1，阻断。
$dirBlockedPos = Join-Path $regressRoot 'results\blockpos-e'
New-Item -ItemType Directory -Path $dirBlockedPos -Force | Out-Null
New-RoundResultFile -Dir $dirBlockedPos -Run $curRun -Group 'G0_d5_d6_security' -FileName 'bpos.json' -Status 'blocked' -ExitCode 1
$blockPosRead = Read-RoundResults -ResultDir $dirBlockedPos -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That (-not $blockPosRead.Ok) 'blocked + 1 退出码 Ok=false（阻断）'
Assert-That ($blockPosRead.Errors -join ';' -match 'blocked 退出码必须为 -1') 'blocked/1 记入明确错误（必须 -1）'

# R1e-4 超出安全整数范围的退出码：明确报错阻断，函数正常返回，不因类型转换异常中断汇总。
$dirOverflow = Join-Path $regressRoot 'results\overflow-e'
New-Item -ItemType Directory -Path $dirOverflow -Force | Out-Null
$overflowObj = [ordered]@{ run_id = $curRun; group = 'G0_d5_d6_security'; status = 'failed'; exit_code = 9999999999;
    passed = 1; failed = 0; skipped = 0; errors = 0; log = (Join-Path $dirOverflow 'G0_d5_d6_security.log') }
($overflowObj | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $dirOverflow 'overflow.json') -Encoding UTF8
$overflowRead = Read-RoundResults -ResultDir $dirOverflow -RunId $curRun -ExpectedGroups @('G0_d5_d6_security')
Assert-That (-not $overflowRead.Ok) '越界整数退出码 Ok=false（安全范围阻断）'
Assert-That ($overflowRead.Errors -join ';' -match '超出安全整数范围') '越界退出码记入明确错误（int 安全范围）'
Assert-That ($null -ne $overflowRead.Results) '越界用例函数正常返回结果对象，未因转换异常中断汇总'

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
# R3 连续两轮复用：同一 RootId，不同 RunId；结果互不混入；未执行组真实推导
# ---------------------------------------------------------------------------
Write-Host "`n=== R3 连续两轮复用（RootId 稳定 / RunId 独立 / 结果隔离）==="
$reuseRoot = Join-Path $script:TempBase ("ncm2-win-verify-reuse-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
$sc = New-Scaffold -Root $reuseRoot -RunId 'run-A'
$rootIdA = $sc.RootId

# 第一轮结果：run-A 目录两组 passed。
$resA = Join-Path $reuseRoot 'results\run-A'
New-Item -ItemType Directory -Path $resA -Force | Out-Null
foreach ($g in @('G0_d5_d6_security', 'G1_d7_a_to_f')) {
    $o = [ordered]@{ run_id = 'run-A'; group = $g; status = 'passed'; exit_code = 0; passed = 5; failed = 0; skipped = 0; errors = 0; log = (Join-Path $resA "$g.log") }
    ($o | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $resA "$g.json") -Encoding UTF8
}

# 第二轮：新 RunId，复用同一 RootId；刷新标记 run_id，建 run-B 目录与一组失败结果。
$runB = 'run-B'
$null = Update-VerifyMarkerRun -WorkRoot $reuseRoot -RunId $runB
$markerB = Read-VerifyMarker -WorkRoot $reuseRoot
Assert-That ($markerB.root_id -eq $rootIdA) '两轮复用 RootId 保持不变'
Assert-That ($markerB.run_id -eq $runB) '第二轮标记 run_id 已刷新为本轮 RunId'
Assert-That ($markerB.run_id -ne 'run-A') '两轮 RunId 不同'

$resB = Join-Path $reuseRoot 'results\run-B'
New-Item -ItemType Directory -Path $resB -Force | Out-Null
$ob = [ordered]@{ run_id = $runB; group = 'G0_d5_d6_security'; status = 'failed'; exit_code = 1; passed = 1; failed = 1; skipped = 0; errors = 0; log = (Join-Path $resB 'G0_d5_d6_security.log') }
($ob | ConvertTo-Json -Depth 4) | Out-File -FilePath (Join-Path $resB 'G0_d5_d6_security.json') -Encoding UTF8

# 第二轮汇总只读 run-B 目录，不含 run-A 组（带 RunId 完整性 + 分组一一对应校验）。
$bRead = Read-RoundResults -ResultDir $resB -RunId $runB -ExpectedGroups @('G0_d5_d6_security')
$bResults = @($bRead.Results)
Assert-That $bRead.Ok ('第二轮结果完整性校验通过，无错误: ' + ($bRead.Errors -join '; '))
$bGroups = @($bResults | ForEach-Object { $_.group })
Assert-That ($bGroups -contains 'G0_d5_d6_security') '第二轮 summary 含本轮失败组'
Assert-That (-not ($bGroups -contains 'G1_d7_a_to_f')) '第二轮 summary 未混入第一轮 G1 结果'
Assert-That ((Get-ChildItem -LiteralPath $resA -Filter '*.json').Count -eq 2) '第一轮结果文件保留，未被第二轮并入或删除'

# 未执行组真实推导：已执行仅 G0，全量未跑 → 未执行含 G1..G4 + G5。
$executed = [ordered]@{ 'G0_d5_d6_security' = $ob }
$allNames = @('G0_d5_d6_security','G1_d7_a_to_f','G2_production_gate','G3_g0_new','G4_qt_ui')
$notRun = @(Get-NotRunGroups -Executed $executed -AllNames $allNames -FullSuiteRan $false)
foreach ($g in @('G1_d7_a_to_f','G2_production_gate','G3_g0_new','G4_qt_ui','G5_full_suite')) {
    Assert-That ($notRun -contains $g) "未执行组标记 not-run: $g"
}
Assert-That (-not ($notRun -contains 'G0_d5_d6_security')) '已执行组不进未执行清单'

# RootId 不符必须被根身份核验拒绝。
$badId = Test-RootIdentity -WorkRoot $reuseRoot -RootId ('root-' + (New-Guid).ToString('N').Substring(0, 8)) `
    -BaselineSha 'regress-baseline' -ExpectedDirs $script:ExpectedDirs
Assert-That (-not $badId.Ok) 'RootId 不符被根身份核验拒绝'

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

$nonSpecific = Join-Path ([System.IO.Path]::GetDirectoryName($script:TempBase)) ('ncm2-other-' + (New-Guid).ToString('N').Substring(0, 6))
$gOther = Test-AllowedWorkRoot -FullPath (Get-NormPath $nonSpecific) -SourceProjRoot $script:SourceProjRoot
Assert-That (-not $gOther.Ok) '非专用、非 TEMP 目录被安全根规则拒绝'

# C0.1 临时变量快照（场景用例模拟 Windows 默认 TEMP 层级，结束后还原宿主环境）
$savedEnv = @{}
foreach ($v in 'TEMP', 'TMP', 'USERPROFILE', 'LOCALAPPDATA', 'HOME') {
    $savedEnv[$v] = [Environment]::GetEnvironmentVariable($v)
}
try {
    # 场景 A：TEMP 位于用户主目录（%USERPROFILE%\AppData\Local\Temp）之下，专用隔离根允许
    $env:USERPROFILE = Join-Path $script:TempBase 'u'
    $env:LOCALAPPDATA = Join-Path $env:USERPROFILE 'AppData\Local'
    $env:TEMP = Join-Path $env:LOCALAPPDATA 'Temp'
    $env:TMP = $env:TEMP
    $aRoot = Join-Path $env:TEMP ('ncm2-win-verify-a1-' + (New-Guid).ToString('N').Substring(0, 6))
    $a1 = Test-AllowedWorkRoot -FullPath (Get-NormPath $aRoot) -SourceProjRoot $script:SourceProjRoot
    Assert-That $a1.Ok ('TEMP 位于 USERPROFILE 下时专用隔离根通过: ' + $a1.Reason)

    # 场景 B：TEMP 位于 LOCALAPPDATA（与 USERPROFILE 分离）之下，专用隔离根允许
    $env:USERPROFILE = Join-Path $script:TempBase 'u2'
    $env:LOCALAPPDATA = Join-Path $script:TempBase 'l2\AppData\Local'
    $env:TEMP = Join-Path $env:LOCALAPPDATA 'Temp'
    $env:TMP = $env:TEMP
    $bRoot = Join-Path $env:TEMP ('ncm2-win-verify-b1-' + (New-Guid).ToString('N').Substring(0, 6))
    $b1 = Test-AllowedWorkRoot -FullPath (Get-NormPath $bRoot) -SourceProjRoot $script:SourceProjRoot
    Assert-That $b1.Ok ('TEMP 位于 LOCALAPPDATA 下时专用隔离根通过: ' + $b1.Reason)

    # 场景 C：用户主目录本身拒绝（即使其下存在 TEMP 子目录）
    $cHome = Test-AllowedWorkRoot -FullPath (Get-NormPath $env:USERPROFILE) -SourceProjRoot $script:SourceProjRoot
    Assert-That (-not $cHome.Ok) '用户主目录本身被拒绝'

    # 场景 D：LOCALAPPDATA 本身拒绝
    $cLocal = Test-AllowedWorkRoot -FullPath (Get-NormPath $env:LOCALAPPDATA) -SourceProjRoot $script:SourceProjRoot
    Assert-That (-not $cLocal.Ok) 'LOCALAPPDATA 本身被拒绝'

    # 场景 E：LOCALAPPDATA 下非 TEMP 子目录拒绝（不得借锚点前缀放行）
    $eOther = Join-Path $env:LOCALAPPDATA ('ncm2-app-' + (New-Guid).ToString('N').Substring(0, 6))
    $e1 = Test-AllowedWorkRoot -FullPath (Get-NormPath $eOther) -SourceProjRoot $script:SourceProjRoot
    Assert-That (-not $e1.Ok) 'LOCALAPPDATA 下非 TEMP 子目录被拒绝'

    # 场景 F–M：TEMP/TMP 分离，临时根一层专用目录边界收紧（真实 Test-AllowedWorkRoot）
    $env:USERPROFILE = Join-Path $script:TempBase 'u3'
    $env:LOCALAPPDATA = Join-Path $env:USERPROFILE 'AppData\Local'
    $env:TEMP = Join-Path $env:LOCALAPPDATA 'Temp'
    $env:TMP = Join-Path $script:TempBase 'tmp-other'

    # F：TEMP 临时根目录本身拒绝
    $fTemp = Test-AllowedWorkRoot -FullPath (Get-NormPath $env:TEMP) -SourceProjRoot $script:SourceProjRoot
    Assert-That (-not $fTemp.Ok) 'TEMP 临时根目录本身被拒绝'

    # G：TEMP 下普通目录拒绝
    $gPlain = Join-Path $env:TEMP ('plain-' + (New-Guid).ToString('N').Substring(0, 6))
    $g1 = Test-AllowedWorkRoot -FullPath (Get-NormPath $gPlain) -SourceProjRoot $script:SourceProjRoot
    Assert-That (-not $g1.Ok) 'TEMP 下普通目录被拒绝'

    # H：TEMP 下普通目录的子目录拒绝（任意层级非专用目录都不放行）
    $hPlain = Join-Path $env:TEMP ('plain-' + (New-Guid).ToString('N').Substring(0, 6))
    $hSub = Join-Path $hPlain 'sub'
    $h1 = Test-AllowedWorkRoot -FullPath (Get-NormPath $hSub) -SourceProjRoot $script:SourceProjRoot
    Assert-That (-not $h1.Ok) 'TEMP 下普通目录的子目录被拒绝'

    # I：TEMP 下专用隔离目录允许
    $iRoot = Join-Path $env:TEMP ('ncm2-win-verify-i1-' + (New-Guid).ToString('N').Substring(0, 6))
    $i1 = Test-AllowedWorkRoot -FullPath (Get-NormPath $iRoot) -SourceProjRoot $script:SourceProjRoot
    Assert-That $i1.Ok ('TEMP 下专用隔离目录通过: ' + $i1.Reason)

    # J：专用隔离目录的内部子目录作为 WorkRoot 拒绝
    $jSub = Join-Path $iRoot 'inner'
    $j1 = Test-AllowedWorkRoot -FullPath (Get-NormPath $jSub) -SourceProjRoot $script:SourceProjRoot
    Assert-That (-not $j1.Ok) '专用隔离目录的内部子目录被拒绝'

    # K：TMP 与 TEMP 不同，TMP 下普通目录拒绝（不因 TEMP 允许而豁免）
    $kPlain = Join-Path $env:TMP ('plain-' + (New-Guid).ToString('N').Substring(0, 6))
    $k1 = Test-AllowedWorkRoot -FullPath (Get-NormPath $kPlain) -SourceProjRoot $script:SourceProjRoot
    Assert-That (-not $k1.Ok) 'TMP 下普通目录被拒绝（不因 TEMP 允许而豁免）'

    # L：TMP 下专用隔离目录允许
    $lRoot = Join-Path $env:TMP ('ncm2-win-verify-l1-' + (New-Guid).ToString('N').Substring(0, 6))
    $l1 = Test-AllowedWorkRoot -FullPath (Get-NormPath $lRoot) -SourceProjRoot $script:SourceProjRoot
    Assert-That $l1.Ok ('TMP 下专用隔离目录通过: ' + $l1.Reason)

    # M：受保护锚点下、非临时根的专用前缀目录也拒绝（前缀不绕过锚点保护）
    $mOther = Join-Path $env:LOCALAPPDATA ('ncm2-win-verify-m1-' + (New-Guid).ToString('N').Substring(0, 6))
    $m1 = Test-AllowedWorkRoot -FullPath (Get-NormPath $mOther) -SourceProjRoot $script:SourceProjRoot
    Assert-That (-not $m1.Ok) '锚点下非临时根的前缀目录被拒绝（前缀不绕过锚点保护）'
}
finally {
    foreach ($v in 'TEMP', 'TMP', 'USERPROFILE', 'LOCALAPPDATA', 'HOME') {
        if ($null -eq $savedEnv[$v]) { [Environment]::SetEnvironmentVariable($v, $null) }
        else { [Environment]::SetEnvironmentVariable($v, $savedEnv[$v]) }
    }
}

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
# C1 合法隔离根：校验通过但保留现场（retained），不做自动递归删除
# ---------------------------------------------------------------------------
Write-Host "`n=== C1 合法根保留现场（retained）==="
$c1 = Join-Path $script:TempBase ("ncm2-win-verify-c1-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
$s1 = New-Scaffold -Root $c1 -RunId 'run-c1'
$r1 = Remove-VerifyWorkRootSafe -WorkRoot $c1 -RootId $s1.RootId -BaselineSha 'regress-baseline' `
    -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
Assert-That $r1.Ok ("合法根校验通过: " + $r1.Reason)
Assert-That ($r1.Action -eq 'retained' -and $r1.Cleaned -eq $false -and $r1.Retained -eq $true) "状态记为 retained，cleaned=false，retained=true"
Assert-That (Test-Path -LiteralPath $c1) '合法根目录与日志保留，未被自动删除'

# ---------------------------------------------------------------------------
# C2 根自身为链接：拒绝清理，外部目标完整保留
# ---------------------------------------------------------------------------
Write-Host "`n=== C2 根自身链接拒绝 ==="
$c2Target = New-ExternalTarget 'c2'
$c2Before = Get-KeeperHash $c2Target
$c2 = Join-Path $script:TempBase ("ncm2-win-verify-c2-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
try {
    New-Item -ItemType SymbolicLink -Path $c2 -Target $c2Target -ErrorAction Stop | Out-Null
    $s2 = New-Scaffold -Root $c2Target -RunId 'run-c2'  # 仅用于取 RootId；根本身是链接
    $r2 = Remove-VerifyWorkRootSafe -WorkRoot $c2 -RootId $s2.RootId -BaselineSha 'regress-baseline' `
        -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
    Assert-That (-not $r2.Ok) ("根为符号链接被拒绝: " + $r2.Reason)
    Assert-That ($r2.Action -eq 'rejected') "根链接拒绝动作记为 rejected，未报成功"
    Assert-KeeperUnchanged -Dir $c2Target -BeforeHash $c2Before -Label '根链接'
} catch {
    Assert-Skip ("当前环境无法创建符号链接: " + $_.Exception.Message)
}

# ---------------------------------------------------------------------------
# C3 repo 子目录为 Junction：拒绝清理（环境不支持则 SKIP）
# ---------------------------------------------------------------------------
Write-Host "`n=== C3 repo 子目录 Junction 拒绝 ==="
if ($script:JunctionSupported) {
    $c3Target = New-ExternalTarget 'c3'
    $c3Before = Get-KeeperHash $c3Target
    $c3 = Join-Path $script:TempBase ("ncm2-win-verify-c3-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
    $s3 = New-Scaffold -Root $c3 -RunId 'run-c3'
    Remove-Item -LiteralPath (Join-Path $c3 'repo') -Recurse -Force
    New-Item -ItemType Junction -Path (Join-Path $c3 'repo') -Target $c3Target -ErrorAction Stop | Out-Null
    $r3 = Remove-VerifyWorkRootSafe -WorkRoot $c3 -RootId $s3.RootId -BaselineSha 'regress-baseline' `
        -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
    Assert-That (-not $r3.Ok) ("repo 为 Junction 被拒绝: " + $r3.Reason)
    Assert-KeeperUnchanged -Dir $c3Target -BeforeHash $c3Before -Label 'Junction'
} else {
    Assert-Skip '当前环境（Linux）不支持创建 Junction（Windows 专有）；Junction 分支由静态规则与 Windows 本机回归覆盖'
}

# ---------------------------------------------------------------------------
# C4 data 子目录为 SymbolicLink：拒绝清理，外部目标保留
# ---------------------------------------------------------------------------
Write-Host "`n=== C4 data 子目录 SymbolicLink 拒绝 ==="
$c4Target = New-ExternalTarget 'c4'
$c4Before = Get-KeeperHash $c4Target
$c4 = Join-Path $script:TempBase ("ncm2-win-verify-c4-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
$s4 = New-Scaffold -Root $c4 -RunId 'run-c4'
Remove-Item -LiteralPath (Join-Path $c4 'data') -Recurse -Force
try {
    New-Item -ItemType SymbolicLink -Path (Join-Path $c4 'data') -Target $c4Target -ErrorAction Stop | Out-Null
    $r4 = Remove-VerifyWorkRootSafe -WorkRoot $c4 -RootId $s4.RootId -BaselineSha 'regress-baseline' `
        -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
    Assert-That (-not $r4.Ok) ("data 为符号链接被拒绝: " + $r4.Reason)
    Assert-KeeperUnchanged -Dir $c4Target -BeforeHash $c4Before -Label '符号链接'
} catch {
    Assert-Skip ("当前环境无法创建符号链接: " + $_.Exception.Message)
}

# ---------------------------------------------------------------------------
# C5 logs/results 内部嵌套链接：拒绝清理
# ---------------------------------------------------------------------------
Write-Host "`n=== C5 内部嵌套链接拒绝 ==="
$c5Target = New-ExternalTarget 'c5'
$c5Before = Get-KeeperHash $c5Target
$c5 = Join-Path $script:TempBase ("ncm2-win-verify-c5-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
$s5 = New-Scaffold -Root $c5 -RunId 'run-c5'
$nested = Join-Path $c5 'logs' 'nested-link'
try {
    New-Item -ItemType SymbolicLink -Path $nested -Target $c5Target -ErrorAction Stop | Out-Null
    $r5 = Remove-VerifyWorkRootSafe -WorkRoot $c5 -RootId $s5.RootId -BaselineSha 'regress-baseline' `
        -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
    Assert-That (-not $r5.Ok) ("logs 内部嵌套链接被拒绝: " + $r5.Reason)
    Assert-KeeperUnchanged -Dir $c5Target -BeforeHash $c5Before -Label '嵌套链接'
} catch {
    Assert-Skip ("当前环境无法创建符号链接: " + $_.Exception.Message)
}

# ---------------------------------------------------------------------------
# C10 祖先路径链链接检查（真实 Test-AncestorPathLinks）+ TEMP/TMP 重叠边界
# ---------------------------------------------------------------------------
Write-Host "`n=== C10 祖先路径链链接与 TEMP/TMP 重叠 ==="

$ancSaved = @{}
foreach ($v in 'TEMP', 'TMP', 'USERPROFILE', 'LOCALAPPDATA', 'HOME') {
    $ancSaved[$v] = [Environment]::GetEnvironmentVariable($v)
}
try {
    $ancBase = Join-Path $script:TempBase ("ncm2-anc-" + (New-Guid).ToString('N').Substring(0, 8))
    New-Item -ItemType Directory -Path $ancBase -Force | Out-Null

    # 场景 N：正常 TEMP/TMP 路径，祖先链无链接 → 允许
    $env:USERPROFILE = Join-Path $ancBase 'u'
    $env:LOCALAPPDATA = Join-Path $env:USERPROFILE 'AppData\Local'
    $env:TEMP = Join-Path $env:LOCALAPPDATA 'Temp'
    $env:TMP = $env:TEMP
    New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
    $nRoot = Join-Path $env:TEMP ('ncm2-win-verify-n1-' + (New-Guid).ToString('N').Substring(0, 6))
    $nAnc = Test-AncestorPathLinks -WorkRoot $nRoot
    Assert-That $nAnc.Ok ('正常 TEMP 路径祖先链无链接: ' + $nAnc.Reason)

    # 场景 O：TEMP 本身为 SymbolicLink → 拒绝，外部目标保留
    $oTarget = New-ExternalTarget 'o1'
    $oBefore = Get-KeeperHash $oTarget
    $oLink = Join-Path $ancBase ('temp-link-' + (New-Guid).ToString('N').Substring(0, 6))
    try {
        New-Item -ItemType SymbolicLink -Path $oLink -Target $oTarget -ErrorAction Stop | Out-Null
        $env:TEMP = $oLink
        $env:TMP = $oLink
        $oRoot = Join-Path $oLink ('ncm2-win-verify-o1-' + (New-Guid).ToString('N').Substring(0, 6))
        $oAnc = Test-AncestorPathLinks -WorkRoot $oRoot
        Assert-That (-not $oAnc.Ok) ("TEMP 本身为符号链接被拒绝: " + $oAnc.Reason)
        Assert-KeeperUnchanged -Dir $oTarget -BeforeHash $oBefore -Label '符号链接'
        Assert-That (-not (Test-Path -LiteralPath $oRoot)) '拒绝后未创建隔离根目录'
    } catch {
        Assert-Skip ("当前环境无法创建符号链接: " + $_.Exception.Message)
    }

    # 场景 P：TEMP 上级目录为 Junction → 拒绝（Linux 不可构造则 SKIP）
    if ($script:JunctionSupported) {
        $pTarget = New-ExternalTarget 'p1'
        $pBefore = Get-KeeperHash $pTarget
        $pLink = Join-Path $ancBase ('junction-link-' + (New-Guid).ToString('N').Substring(0, 6))
        New-Item -ItemType Junction -Path $pLink -Target $pTarget -ErrorAction Stop | Out-Null
        $env:TEMP = Join-Path $pLink 'Temp'
        $env:TMP = $env:TEMP
        New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
        $pRoot = Join-Path $env:TEMP ('ncm2-win-verify-p1-' + (New-Guid).ToString('N').Substring(0, 6))
        $pAnc = Test-AncestorPathLinks -WorkRoot $pRoot
        Assert-That (-not $pAnc.Ok) ("TEMP 上级为 Junction 被拒绝: " + $pAnc.Reason)
        Assert-KeeperUnchanged -Dir $pTarget -BeforeHash $pBefore -Label 'Junction'
        Remove-Item -LiteralPath $pLink -Force -ErrorAction SilentlyContinue
    } else {
        Assert-Skip 'TEMP 上级为 Junction：当前环境（Linux）不支持创建 Junction（Windows 专有）'
    }

    # 场景 Q：TMP 本身为符号链接 → 拒绝（TEMP 为正常目录）
    $qTemp = Join-Path $ancBase ('qtemp-' + (New-Guid).ToString('N').Substring(0, 6))
    New-Item -ItemType Directory -Path $qTemp -Force | Out-Null
    $qTarget = New-ExternalTarget 'q1'
    $qBefore = Get-KeeperHash $qTarget
    $qLink = Join-Path $ancBase ('tmp-link-' + (New-Guid).ToString('N').Substring(0, 6))
    try {
        New-Item -ItemType SymbolicLink -Path $qLink -Target $qTarget -ErrorAction Stop | Out-Null
        $env:TEMP = $qTemp
        $env:TMP = $qLink
        $qRoot = Join-Path $qTemp ('ncm2-win-verify-q1-' + (New-Guid).ToString('N').Substring(0, 6))
        $qAnc = Test-AncestorPathLinks -WorkRoot $qRoot
        Assert-That (-not $qAnc.Ok) ("TMP 本身为符号链接被拒绝: " + $qAnc.Reason)
        Assert-KeeperUnchanged -Dir $qTarget -BeforeHash $qBefore -Label 'TMP 链接'
        Assert-That (-not (Test-Path -LiteralPath $qRoot)) '拒绝后未创建隔离根目录'
    } catch {
        Assert-Skip ("当前环境无法创建符号链接: " + $_.Exception.Message)
    }

    # 场景 R：WorkRoot 任一现存父级为链接 → 拒绝
    $rTemp = Join-Path $ancBase ('rtemp-' + (New-Guid).ToString('N').Substring(0, 6))
    New-Item -ItemType Directory -Path $rTemp -Force | Out-Null
    $rTarget = New-ExternalTarget 'r1'
    $rBefore = Get-KeeperHash $rTarget
    $rLinkParent = Join-Path $rTemp ('parent-link-' + (New-Guid).ToString('N').Substring(0, 6))
    try {
        New-Item -ItemType SymbolicLink -Path $rLinkParent -Target $rTarget -ErrorAction Stop | Out-Null
        $env:TEMP = $rTemp
        $env:TMP = $rTemp
        $rRoot = Join-Path $rLinkParent ('ncm2-win-verify-r1-' + (New-Guid).ToString('N').Substring(0, 6))
        $rAnc = Test-AncestorPathLinks -WorkRoot $rRoot
        Assert-That (-not $rAnc.Ok) ("WorkRoot 父级为链接被拒绝: " + $rAnc.Reason)
        Assert-KeeperUnchanged -Dir $rTarget -BeforeHash $rBefore -Label '父级链接'
        Assert-That (-not (Test-Path -LiteralPath $rRoot)) '拒绝后未创建隔离根目录'
    } catch {
        Assert-Skip ("当前环境无法创建符号链接: " + $_.Exception.Message)
    }

    # 场景 T：WorkRoot 与其直接父级均尚未创建（连续缺失叶子段），TEMP 已存在 → 允许
    $tTemp = Join-Path $ancBase ('ttemp-' + (New-Guid).ToString('N').Substring(0, 6))
    New-Item -ItemType Directory -Path $tTemp -Force | Out-Null
    $env:TEMP = $tTemp; $env:TMP = $tTemp
    $tParent = Join-Path $tTemp ('missing-parent-' + (New-Guid).ToString('N').Substring(0, 6))
    $tRoot = Join-Path $tParent ('ncm2-win-verify-t1-' + (New-Guid).ToString('N').Substring(0, 6))
    $tAnc = Test-AncestorPathLinks -WorkRoot $tRoot
    Assert-That $tAnc.Ok ('待创建叶子段连续缺失，祖先链允许: ' + $tAnc.Reason)
    Assert-That (-not (Test-Path -LiteralPath $tRoot)) '祖先链检查未创建隔离根目录'

    # 场景 U/V：四态分类与重解析条目异常，调用真实公共模块函数 + 可控替身触发真实判定分支；
    # 不复刻近似判断，不只断言代码文本。访问拒绝/属性异常/身份不确定一律 fail-closed。
    # 场景 U：四态分类单元判定（直接调用真实 Test-AncestorPathPresence，替身注入触发真实
    # switch 分支，不复刻近似判断）。只有 ItemNotFoundException 进 Missing；其余不确定一律阻断。
    Write-Host "`n=== C10-U 祖先路径四态分类（真实 Presence 函数）==="

    # U1 确认不存在（ItemNotFoundException）→ Missing，不阻断
    $u1 = Test-AncestorPathPresence -Path ('/ncm2-missing-' + (New-Guid).ToString('N').Substring(0, 8)) `
        -ItemLookup { param($P) throw [System.Management.Automation.ItemNotFoundException]::new('simulated not found') }
    Assert-That ($u1.State -eq 'Missing') ("U1 ItemNotFoundException → Missing: " + $u1.State)
    Assert-That ($u1.Reason -match '确认不存在') ("U1 Missing 原因明确: " + $u1.Reason)

    # U2 访问被拒绝（UnauthorizedAccessException）→ Inaccessible 阻断
    $u2 = Test-AncestorPathPresence -Path ('/ncm2-denied-' + (New-Guid).ToString('N').Substring(0, 8)) `
        -ItemLookup { param($P) throw [System.UnauthorizedAccessException]::new('simulated access denied') }
    Assert-That ($u2.State -eq 'Inaccessible') ("U2 UnauthorizedAccessException → Inaccessible: " + $u2.State)
    Assert-That ($u2.Reason -match '访问被拒绝或无法读取') ("U2 阻断原因明确: " + $u2.Reason)

    # U3 IO 异常（IOException）→ Inaccessible 阻断
    $u3 = Test-AncestorPathPresence -Path ('/ncm2-io-' + (New-Guid).ToString('N').Substring(0, 8)) `
        -ItemLookup { param($P) throw [System.IO.IOException]::new('simulated io failure') }
    Assert-That ($u3.State -eq 'Inaccessible') ("U3 IOException → Inaccessible: " + $u3.State)
    Assert-That ($u3.Reason -match 'IOException') ("U3 原因含异常类型: " + $u3.Reason)

    # U4 目录不存在（DirectoryNotFoundException，非 PowerShell ItemNotFound）→ Inaccessible 阻断
    $u4 = Test-AncestorPathPresence -Path ('/ncm2-dnf-' + (New-Guid).ToString('N').Substring(0, 8)) `
        -ItemLookup { param($P) throw [System.IO.DirectoryNotFoundException]::new('simulated directory not found') }
    Assert-That ($u4.State -eq 'Inaccessible') ("U4 DirectoryNotFoundException → Inaccessible: " + $u4.State)
    Assert-That ($u4.Reason -match 'DirectoryNotFoundException') ("U4 原因含异常类型: " + $u4.Reason)

    # U5 未返回对象（Indeterminate）→ 身份不可确认阻断
    $u5 = Test-AncestorPathPresence -Path ('/ncm2-null-' + (New-Guid).ToString('N').Substring(0, 8)) `
        -ItemLookup { param($P) return $null }
    Assert-That ($u5.State -eq 'Indeterminate') ("U5 未返回对象 → Indeterminate: " + $u5.State)
    Assert-That ($u5.Reason -match '身份不可确认') ("U5 阻断原因明确: " + $u5.Reason)

    # U6 正常存在可读 → Present（对照，确保替身不误伤正常路径）
    $u6Temp = Join-Path $ancBase ('u6-' + (New-Guid).ToString('N').Substring(0, 6))
    New-Item -ItemType Directory -Path $u6Temp -Force | Out-Null
    $u6 = Test-AncestorPathPresence -Path $u6Temp
    Assert-That ($u6.State -eq 'Present') ("U6 正常存在可读 → Present: " + $u6.State)

    # 场景 V：Test-ReparseEntry 属性 / 链接类型读取异常 → fail-closed 阻断（读取器替身触发真实 catch）
    Write-Host "`n=== C10-V 重解析条目属性/类型读取异常（真实 Test-ReparseEntry）==="
    $vEntry = New-Object psobject
    $v1 = Test-ReparseEntry -Entry $vEntry `
        -AttrReader { param($E) throw [System.UnauthorizedAccessException]::new('attr denied') } `
        -LinkTypeReader { param($E) return '' }
    Assert-That ($v1.IsLink) ("V1 Attributes 读取异常 → 保守阻断: " + $v1.Reason)
    Assert-That ($v1.LinkType -eq '<unknown>') ("V1 阻断类型标记 unknown: " + $v1.LinkType)

    $v2 = Test-ReparseEntry -Entry $vEntry `
        -AttrReader { param($E) return [System.IO.FileAttributes]::Directory } `
        -LinkTypeReader { param($E) throw [System.IO.IOException]::new('linktype io') }
    Assert-That ($v2.IsLink) ("V2 LinkType 读取异常 → 保守阻断: " + $v2.Reason)
    Assert-That ($v2.LinkType -eq '<unknown>') ("V2 阻断类型标记 unknown: " + $v2.LinkType)

    # 场景 E：祖先链端到端（真实 Test-AncestorPathLinks + 替身注入），验证拒绝、原因明确、
    # 未建根、未写标记、外部目标不变。替身只对故障祖先触发异常，其余祖先仍走真实 Get-Item。
    Write-Host "`n=== C10-E 祖先链端到端阻断（真实 Links 函数）==="

    # E1 祖先目录无权读取（UnauthorizedAccess）→ 拒绝
    $e1Anc = Join-Path $ancBase ('e1-anc-' + (New-Guid).ToString('N').Substring(0, 6))
    New-Item -ItemType Directory -Path $e1Anc -Force | Out-Null
    'keeper-content' | Out-File -FilePath (Join-Path $e1Anc 'keeper.txt') -Encoding UTF8
    $e1Before = Get-KeeperHash $e1Anc
    $env:TEMP = $e1Anc; $env:TMP = $e1Anc
    $e1Root = Join-Path $e1Anc ('ncm2-win-verify-e1-' + (New-Guid).ToString('N').Substring(0, 6))
    $e1Lookup = New-AncestorFaultLookup -FaultPath $e1Anc -FaultKind 'unauth'
    $e1Guard = Test-AncestorPathLinks -WorkRoot $e1Root -ItemLookup $e1Lookup
    Assert-AncestorRejected -Guard $e1Guard -Root $e1Root -External $e1Anc -Label 'E1 祖先无权读取' -BeforeHash $e1Before

    # E2 祖先身份不可确认（替身返回 null）→ 拒绝
    $e2Anc = Join-Path $ancBase ('e2-anc-' + (New-Guid).ToString('N').Substring(0, 6))
    New-Item -ItemType Directory -Path $e2Anc -Force | Out-Null
    'keeper-content' | Out-File -FilePath (Join-Path $e2Anc 'keeper.txt') -Encoding UTF8
    $e2Before = Get-KeeperHash $e2Anc
    $env:TEMP = $e2Anc; $env:TMP = $e2Anc
    $e2Root = Join-Path $e2Anc ('ncm2-win-verify-e2-' + (New-Guid).ToString('N').Substring(0, 6))
    $e2Lookup = New-AncestorFaultLookup -FaultPath $e2Anc -FaultKind 'null'
    $e2Guard = Test-AncestorPathLinks -WorkRoot $e2Root -ItemLookup $e2Lookup
    Assert-AncestorRejected -Guard $e2Guard -Root $e2Root -External $e2Anc -Label 'E2 祖先身份不可确认' -BeforeHash $e2Before

    # E3 祖先 IO 异常（IOException）→ 拒绝
    $e3Anc = Join-Path $ancBase ('e3-anc-' + (New-Guid).ToString('N').Substring(0, 6))
    New-Item -ItemType Directory -Path $e3Anc -Force | Out-Null
    'keeper-content' | Out-File -FilePath (Join-Path $e3Anc 'keeper.txt') -Encoding UTF8
    $e3Before = Get-KeeperHash $e3Anc
    $env:TEMP = $e3Anc; $env:TMP = $e3Anc
    $e3Root = Join-Path $e3Anc ('ncm2-win-verify-e3-' + (New-Guid).ToString('N').Substring(0, 6))
    $e3Lookup = New-AncestorFaultLookup -FaultPath $e3Anc -FaultKind 'io'
    $e3Guard = Test-AncestorPathLinks -WorkRoot $e3Root -ItemLookup $e3Lookup
    Assert-AncestorRejected -Guard $e3Guard -Root $e3Root -External $e3Anc -Label 'E3 祖先 IO 异常' -BeforeHash $e3Before

    # E4 TEMP 祖先访问异常、TMP 为正常目录：TEMP 异常不得被 TMP 正常豁免，仍拒绝
    $e4Bad = Join-Path $ancBase ('e4-bad-' + (New-Guid).ToString('N').Substring(0, 6))
    New-Item -ItemType Directory -Path $e4Bad -Force | Out-Null
    $e4Good = Join-Path $ancBase ('e4-good-' + (New-Guid).ToString('N').Substring(0, 6))
    New-Item -ItemType Directory -Path $e4Good -Force | Out-Null
    'keeper-content' | Out-File -FilePath (Join-Path $e4Bad 'keeper.txt') -Encoding UTF8
    $e4Before = Get-KeeperHash $e4Bad
    $env:TEMP = $e4Bad; $env:TMP = $e4Good
    $e4Root = Join-Path $e4Good ('ncm2-win-verify-e4-' + (New-Guid).ToString('N').Substring(0, 6))
    $e4Lookup = New-AncestorFaultLookup -FaultPath $e4Bad -FaultKind 'io'
    $e4Guard = Test-AncestorPathLinks -WorkRoot $e4Root -ItemLookup $e4Lookup
    Assert-AncestorRejected -Guard $e4Guard -Root $e4Root -External $e4Bad -Label 'E4 TEMP 异常不被 TMP 豁免' -BeforeHash $e4Before

    # 场景 W：真实目录访问拒绝（不使用替身）。Windows 用受控 ACL 拒绝读属性；Linux 普通用户
    # chmod 000 通常仍可读取目录属性，无法复现时如实 SKIP 并记录原因，不把 SKIP 计作 PASS。
    Write-Host "`n=== C10-W 真实访问拒绝（无替身，按平台可构造性判定）==="
    $wTarget = New-ExternalTarget 'w1'
    $wIsWin = Test-IsWindowsPlatform -OsEnv $env:OS -PsMajor $PSVersionTable.PSVersion.Major -IsWinVar (Get-RuntimeIsWinVar)
    if ($wIsWin) {
        # 三层 ACL 编排（原始/夹具/拒绝态）与恢复分类由 Invoke-W1AclFixture 统一处理；
        # 仅证明尚未尝试修改且未发生修改才记 SKIP，Set-Acl 已尝试后的异常一律记 FAIL。
        $me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
        $w = Invoke-W1AclFixture -Target $wTarget -Me $me
        # 三态分流 + 清理决策 + 清理动作统一走 Invoke-W1ProductionFlow（与回归同一生产分支）；
        # 三态记账与清理结果记录统一走 Invoke-W1ProductionTally（生产与回归共用，不另写近似统计）。
        $flow = Invoke-W1ProductionFlow -Result $w -Target $wTarget
        # 生产记账模式：显式开启 RecordGlobal，结果进入全局 PASS/SKIP/FAIL；返回增量不重复叠加。
        $null = Invoke-W1ProductionTally -Flow $flow -Reason $w.Reason -Target $wTarget -RecordGlobal
    } else {
        # Linux：尝试 chmod 000 触发真实 Get-Item；若仍返回 Present，说明本平台无法模拟该拒绝。
        $chmodRestoreFailed = $false
        try {
            & chmod 000 $wTarget
            $wPresence = Test-AncestorPathPresence -Path $wTarget
            if ($wPresence.State -eq 'Inaccessible') {
                Assert-Pass ("W1 Linux 受限目录触发 Inaccessible: " + $wPresence.Reason)
            } else {
                Assert-Skip ("W1 Linux chmod 000 下 Get-Item 仍返回 " + $wPresence.State + "，普通用户无法模拟 Windows ACL 拒绝读属性；该分支由 Windows 本机回归覆盖")
            }
        } catch {
            Assert-Skip ("W1 Linux 受限目录构造异常: " + $_.Exception.Message)
        } finally {
            # 权限恢复必须如实记录；chmod 非零退出码记 FAIL，不能被后续删除错误掩盖。
            & chmod 755 $wTarget 2>&1 | Out-Null
            if ($LASTEXITCODE -ne 0) {
                Assert-Fail ("W1 Linux 权限恢复异常，退出码 ${LASTEXITCODE}: " + $wTarget)
                $chmodRestoreFailed = $true
            }
        }
        # 清理：只删除本轮创建的 $wTarget；可观察错误处理，删除异常/复查仍存在均记 FAIL，不计 SKIP。
        if (-not $chmodRestoreFailed) {
            if (Test-Path -LiteralPath $wTarget) {
                try {
                    Remove-Item -LiteralPath $wTarget -Recurse -Force -ErrorAction Stop
                    if (Test-Path -LiteralPath $wTarget) {
                        Assert-Fail ("W1 Linux 清理后目录仍存在: " + $wTarget)
                    } else {
                        Assert-Pass "W1 Linux 测试目录及测试文件已清理"
                    }
                } catch {
                    Assert-Fail ("W1 Linux 测试目录删除失败（现场保留）: " + $wTarget + " : " + $_.Exception.Message)
                }
            }
        } else {
            Assert-Fail ("W1 Linux 权限未恢复，保留现场: " + $wTarget)
        }
    }

    # ---- W1a/W1b 受控故障替身回归（Invoke-W1AclFixture 状态时机与恢复尝试）----
    Write-Host "`n=== W1a/W1b ACL 修改状态时机与恢复尝试（可注入替身）==="

    # W1a：Set-Acl 成功后，夹具读取 Get-Acl 抛异常。
    # 预期：不得记 SKIP；Applied=$true；原始 ACL 已保存必须进入恢复流程；读取不可用时恢复核验失败记 FAIL，不冒充成功。
    $w1aTarget = New-ExternalTarget 'w1a'
    $script:w1aReadN = 0; $script:w1aWriterCalls = 0
    $w1aOriginal = New-AclSham; $w1aFixture = New-AclSham
    $w1aReader = {
        param($Path)
        $script:w1aReadN++
        switch ($script:w1aReadN) {
            1 { return $w1aOriginal }
            2 { return $w1aFixture }
            default { throw "模拟读取 ACL 失败（W1a 故障注入）" }
        }
    }
    $w1aWriter = { param($Path, $Acl) $script:w1aWriterCalls++ }
    $w1aRule = {
        param($Identity, $Rights, $Type)
        [pscustomobject]@{ IdentityReference=$Identity; FileSystemRights=$Rights; AccessControlType=$Type }
    }
    $w1a = Invoke-W1AclFixture -Target $w1aTarget -Me 'W1A-ME' -Reader $w1aReader -Writer $w1aWriter -RuleFactory $w1aRule -SkipVerify
    Assert-That ($w1a.Classified -eq 'Fail') "W1a Set-Acl 成功后读取失败记 FAIL（非 SKIP）"
    Assert-That $w1a.Applied "W1a Set-Acl 已成功（Applied=$true）"
    Assert-That $w1a.Attempted "W1a 首次 Set-Acl 已尝试"
    Assert-That $w1a.RestoreAttempted "W1a 原始 ACL 已保存，恢复流程被触发"
    Assert-That (-not $w1a.RestoreOk) "W1a 读取不可用导致恢复核验失败，不冒充恢复成功"
    Assert-That ($w1aWriterCalls -ge 1) "W1a 恢复阶段确实回写过 ACL 委托"

    # W1b：首次 Set-Acl 调用即抛异常，修改状态无法确认。
    # 预期：不得记 SKIP；Applied=$false；恢复流程仍被触发且恢复成功；Writer 首次调用异常、恢复调用空操作。
    $w1bTarget = New-ExternalTarget 'w1b'
    $script:w1bWriteN = 0
    $w1bReader = { param($Path) New-AclSham }
    $w1bWriter = {
        param($Path, $Acl)
        $script:w1bWriteN++
        if ($script:w1bWriteN -eq 1) { throw "模拟 Set-Acl 调用异常（W1b 故障注入）" }
    }
    $w1bRule = {
        param($Identity, $Rights, $Type)
        [pscustomobject]@{ IdentityReference=$Identity; FileSystemRights=$Rights; AccessControlType=$Type }
    }
    $w1b = Invoke-W1AclFixture -Target $w1bTarget -Me 'W1B-ME' -Reader $w1bReader -Writer $w1bWriter -RuleFactory $w1bRule -SkipVerify
    Assert-That ($w1b.Classified -eq 'Fail') "W1b Set-Acl 调用异常记 FAIL（非 SKIP）"
    Assert-That (-not $w1b.Applied) "W1b 修改未确认成功（Applied=$false）"
    Assert-That $w1b.Attempted "W1b 首次 Set-Acl 已尝试"
    Assert-That $w1b.RestoreAttempted "W1b 原始 ACL 已保存，恢复流程被触发"
    Assert-That $w1b.RestoreOk "W1b 恢复阶段回写成功"

    # 故障替身目录清理：只删本轮创建目录，可观察错误处理 + 删除后复查，异常/残留记 FAIL，不计 SKIP。
    foreach ($w1f in @($w1aTarget, $w1bTarget)) {
        if (Test-Path -LiteralPath $w1f) {
            try {
                Remove-Item -LiteralPath $w1f -Recurse -Force -ErrorAction Stop
                if (Test-Path -LiteralPath $w1f) { Assert-Fail ("W1 故障替身目录清理后仍存在: " + $w1f) }
                else { Assert-Pass ("W1 故障替身目录已清理: " + $w1f) }
            } catch {
                Assert-Fail ("W1 故障替身目录删除失败（现场保留）: " + $w1f + " : " + $_.Exception.Message)
            }
        }
    }

    # ---- W1c/W1d/W1e 三态分类替身回归（Pass / Fail / Skip 互斥）----
    $w1RuleSham = {
        param($Identity, $Rights, $Type)
        [pscustomobject]@{ IdentityReference=$Identity; FileSystemRights=$Rights; AccessControlType=$Type }
    }
    $w1Inaccessible = {
        param($Path) @{ State='Inaccessible'; Reason='访问被拒绝: UnauthorizedAccessException :: 模拟访问拒绝（W1 替身）' }
    }

    # W1c：真实拒绝验证成功且原始 ACL 完整恢复 → 必须 Pass（非 Skip / 非 Fail）。
    # Presence 时序：第 1 次为阶段三拒绝验证（Inaccessible）；第 2 次为阶段四恢复后重新枚举（Present）。
    $w1cTarget = New-ExternalTarget 'w1c'
    $script:w1cPresenceN = 0
    $w1cReader = { param($Path) New-AclSham }
    $w1cWriter = { param($Path, $Acl) }
    $w1cPresence = {
        param($Path)
        $script:w1cPresenceN++
        if ($script:w1cPresenceN -eq 1) {
            return @{ State='Inaccessible'; Reason='访问被拒绝: UnauthorizedAccessException :: 模拟访问拒绝（W1c 替身）' }
        }
        return @{ State='Present'; Item=$null; Reason='恢复后枚举成功（W1c 替身）' }
    }
    $w1c = Invoke-W1AclFixture -Target $w1cTarget -Me 'W1C-ME' -Reader $w1cReader -Writer $w1cWriter -Presence $w1cPresence -RuleFactory $w1RuleSham
    Assert-That ($w1c.Classified -eq 'Pass') "W1c 验证成功且恢复成功记 PASS（非 Skip/非 Fail）"
    Assert-That $w1c.VerifyOk "W1c 真实拒绝验证通过"
    Assert-That $w1c.RestoreOk "W1c 原始 ACL 完整恢复并核验成功"
    Assert-That ($w1c.OriginalSaved -and $w1c.Attempted -and $w1c.Applied -and $w1c.FixtureRead -and $w1c.RestoreAttempted) "W1c 各必要状态位均为 true"
    Assert-That ($script:w1cPresenceN -eq 2) "W1c 拒绝验证与恢复后枚举各调用一次 Presence 探测"

    # W1d：真实拒绝验证成功，但 ACL 恢复失败 → 必须 Fail（不得因 VerifyOk=true 记 Pass）。
    $w1dTarget = New-ExternalTarget 'w1d'
    $script:w1dWriteN = 0
    $w1dReader = { param($Path) New-AclSham }
    $w1dWriter = {
        param($Path, $Acl)
        $script:w1dWriteN++
        if ($script:w1dWriteN -ge 3) { throw "模拟 ACL 恢复回写异常（W1d 故障注入）" }
    }
    $w1d = Invoke-W1AclFixture -Target $w1dTarget -Me 'W1D-ME' -Reader $w1dReader -Writer $w1dWriter -Presence $w1Inaccessible -RuleFactory $w1RuleSham
    Assert-That ($w1d.Classified -eq 'Fail') "W1d 验证成功但恢复失败记 FAIL（非 Pass/非 Skip）"
    Assert-That $w1d.VerifyOk "W1d 拒绝验证本身通过"
    Assert-That (-not $w1d.RestoreOk) "W1d 恢复未成功，不冒充恢复完成"

    # W1e：环境无法构造、尚未尝试修改 ACL → 必须 Skip（非 Pass / 非 Fail）。
    $w1eTarget = New-ExternalTarget 'w1e'
    $w1eReader = { param($Path) throw "模拟原始 ACL 读取失败（W1e 故障注入）" }
    $w1eWriter = { param($Path, $Acl) }
    $w1e = Invoke-W1AclFixture -Target $w1eTarget -Me 'W1E-ME' -Reader $w1eReader -Writer $w1eWriter -RuleFactory $w1RuleSham
    Assert-That ($w1e.Classified -eq 'Skip') "W1e 未尝试修改且无法构造记 SKIP（非 Pass/非 Fail）"
    Assert-That (-not $w1e.Applied) "W1e 未发生 Set-Acl 成功"
    Assert-That (-not $w1e.RestoreAttempted) "W1e 原始 ACL 未保存，未进入恢复流程"

    # 三态替身目录清理：只删本轮创建目录，可观察错误处理 + 删除后复查。
    foreach ($w1f in @($w1cTarget, $w1dTarget, $w1eTarget)) {
        if (Test-Path -LiteralPath $w1f) {
            try {
                Remove-Item -LiteralPath $w1f -Recurse -Force -ErrorAction Stop
                if (Test-Path -LiteralPath $w1f) { Assert-Fail ("W1 三态替身目录清理后仍存在: " + $w1f) }
                else { Assert-Pass ("W1 三态替身目录已清理: " + $w1f) }
            } catch {
                Assert-Fail ("W1 三态替身目录删除失败（现场保留）: " + $w1f + " : " + $_.Exception.Message)
            }
        }
    }

    # ---- W1f 目录访问探测分类回归：真实枚举 + 注入异常四态严格归类 ----
    # Present=枚举成功；Inaccessible=仅 UnauthorizedAccessException；Missing=确认不存在；
    # Indeterminate=其他 IO/未知异常（不得把 Present/普通 IO 错误/未知异常伪装成 Inaccessible）。
    $w1fTarget = New-ExternalTarget 'w1f'

    # P1 真实目录枚举成功 → Present。
    $p1 = Test-W1DirectoryAccess -Path $w1fTarget
    Assert-That ($p1.State -eq 'Present') "W1f-P1 正常目录枚举判定 Present"

    # P2 访问拒绝 → Inaccessible，原因明确标注 UnauthorizedAccessException。
    $enumUnauth = { param($P) throw [System.UnauthorizedAccessException]::new('simulated access denied') }
    $p2 = Test-W1DirectoryAccess -Path $w1fTarget -Enumerator $enumUnauth
    Assert-That ($p2.State -eq 'Inaccessible') "W1f-P2 UnauthorizedAccessException 判定 Inaccessible"
    Assert-That ($p2.Reason -match 'UnauthorizedAccessException') "W1f-P2 拒绝原因标注 UnauthorizedAccessException"

    # P3 普通 IO 异常 → Indeterminate，不得记为 Inaccessible。
    $enumIo = { param($P) throw [System.IO.IOException]::new('simulated io failure') }
    $p3 = Test-W1DirectoryAccess -Path $w1fTarget -Enumerator $enumIo
    Assert-That ($p3.State -eq 'Indeterminate') "W1f-P3 IOException 判定 Indeterminate（非 Inaccessible）"
    Assert-That ($p3.State -ne 'Inaccessible') "W1f-P3 IO 异常不得伪装成访问拒绝"

    # P4 路径不存在 → Missing，不得记为 Inaccessible。
    $enumMissing = { param($P) throw [System.Management.Automation.ItemNotFoundException]::new('simulated missing') }
    $p4 = Test-W1DirectoryAccess -Path $w1fTarget -Enumerator $enumMissing
    Assert-That ($p4.State -eq 'Missing') "W1f-P4 ItemNotFoundException 判定 Missing"
    Assert-That ($p4.State -ne 'Inaccessible') "W1f-P4 不存在不得伪装成访问拒绝"

    Invoke-W1TargetCleanup -Target $w1fTarget | Out-Null

    # ---- Compare-AclRules 规则字段：IsInherited 纳入比对 ----
    $mkShamRule = {
        param($IsInherited)
        [pscustomobject]@{
            IdentityReference = 'W1-COMPARE-ME'; FileSystemRights = 'Read'
            AccessControlType = 'Deny'; InheritanceFlags = 'None'; PropagationFlags = 'None'
            IsInherited = $IsInherited
        }
    }
    $cmpA = New-AclSham; $cmpA.AddAccessRule((& $mkShamRule $false))
    $cmpB = New-AclSham; $cmpB.AddAccessRule((& $mkShamRule $true))
    $cmpC = New-AclSham; $cmpC.AddAccessRule((& $mkShamRule $false))
    Assert-That (-not (Compare-AclRules -A $cmpA -B $cmpB)) 'ACL 规则仅 IsInherited 不同时判定为不相同'
    Assert-That (Compare-AclRules -A $cmpA -B $cmpC) 'ACL 规则全部字段一致时判定为相同'

    # ---- W1 清理决策回归：六情形，未触碰只以 Attempted=false 为准；矛盾态 fail-closed ----
    # D1 Skip + OriginalSaved=false + Attempted=false + RestoreOk=false：允许清理。
    $decD1 = Get-W1CleanupDecision -Result ([pscustomobject]@{ Classified='Skip'; OriginalSaved=$false; Attempted=$false; RestoreOk=$false })
    Assert-That $decD1.CanClean 'W1 D1 Skip 未触碰(OS=false/At=false)：允许清理'
    # D2 Skip + OriginalSaved=true + Attempted=false + RestoreOk=false：允许清理。
    $decD2 = Get-W1CleanupDecision -Result ([pscustomobject]@{ Classified='Skip'; OriginalSaved=$true;  Attempted=$false; RestoreOk=$false })
    Assert-That $decD2.CanClean 'W1 D2 Skip 未触碰(OS=true/At=false)：允许清理'
    # D3 Skip + OriginalSaved=false + Attempted=true + RestoreOk=false：矛盾/状态不可信，保留现场。
    $decD3 = Get-W1CleanupDecision -Result ([pscustomobject]@{ Classified='Skip'; OriginalSaved=$false; Attempted=$true;  RestoreOk=$false })
    Assert-That (-not $decD3.CanClean) 'W1 D3 矛盾态(OS=false/At=true)：不得按可清理路径删除'
    Assert-That $decD3.Retain 'W1 D3 矛盾态：fail-closed 保留现场'
    # D4 Skip + OriginalSaved=true + Attempted=true + RestoreOk=false：已尝试，保留现场。
    $decD4 = Get-W1CleanupDecision -Result ([pscustomobject]@{ Classified='Skip'; OriginalSaved=$true;  Attempted=$true;  RestoreOk=$false })
    Assert-That (-not $decD4.CanClean) 'W1 D4 Skip 已尝试(OS=true/At=true)：不得按可清理路径删除'
    Assert-That $decD4.Retain 'W1 D4 已尝试：保留现场'
    # D5 Fail + Attempted=true + RestoreOk=false：保留现场。
    $decD5 = Get-W1CleanupDecision -Result ([pscustomobject]@{ Classified='Fail';  OriginalSaved=$true;  Attempted=$true;  RestoreOk=$false })
    Assert-That (-not $decD5.CanClean) 'W1 D5 Fail 已尝试且恢复失败：保留现场'
    # D6 Pass + RestoreOk=true：允许清理。
    $decD6 = Get-W1CleanupDecision -Result ([pscustomobject]@{ Classified='Pass';  OriginalSaved=$true;  Attempted=$true;  RestoreOk=$true })
    Assert-That $decD6.CanClean 'W1 D6 Pass 恢复成功：允许清理'

    # ---- W1 生产分流集成回归：真实执行 Invoke-W1ProductionFlow + Invoke-W1ProductionTally 生产分支（非近似复刻）----
    # 三态计数直接来自生产共用记账函数 Invoke-W1ProductionTally，回归只读全局增量，不在测试内手工构造预期数字。
    # F1 合法 Skip、未尝试修改、清理成功：PASS=0 / SKIP=1 / FAIL=0，目录已清理，Retain=false。
    $f1Target = New-ExternalTarget 'w1f1'
    $f1Result = [pscustomobject]@{ Classified='Skip'; OriginalSaved=$false; Attempted=$false; RestoreOk=$false; Reason='构造失败' }
    $f1 = Invoke-W1ProductionFlow -Result $f1Result -Target $f1Target
    $f1Tally = Invoke-W1ProductionTally -Flow $f1 -Reason $f1Result.Reason -Target $f1Target -RecordGlobal:$false
    Assert-That ($f1.Status -eq 'Skip') 'W1 F1 合法 Skip 分流为 SKIP'
    Assert-That $f1.Cleaned 'W1 F1 清理成功，目录已删除'
    Assert-That (-not $f1.RestoreFailure) 'W1 F1 不记恢复失败'
    Assert-That (-not $f1.CleanupFailure) 'W1 F1 无清理失败'
    Assert-That (-not $f1.Retain) 'W1 F1 清理成功后 Retain=false（反映最终实际状态）'
    Assert-That (-not (Test-Path -LiteralPath $f1Target)) 'W1 F1 目录复查不存在'
    Assert-That ($f1Tally.dPass -eq 0 -and $f1Tally.dSkip -eq 1 -and $f1Tally.dFail -eq 0) 'W1 F1 计数：PASS=0 / SKIP=1 / FAIL=0'

    # F2 Fail、已尝试修改、恢复失败：PASS=0 / SKIP=0 / FAIL=1（恢复/验证失败），保留现场、不执行清理，Retain=true。
    $f2Target = New-ExternalTarget 'w1f2'
    $f2Remover = { param($Path) throw 'F2 不应调用 Remover' }
    $f2Result = [pscustomobject]@{ Classified='Fail'; OriginalSaved=$true; Attempted=$true; RestoreOk=$false; Reason='恢复失败' }
    $f2 = Invoke-W1ProductionFlow -Result $f2Result -Target $f2Target -Remover $f2Remover
    $f2Tally = Invoke-W1ProductionTally -Flow $f2 -Reason $f2Result.Reason -Target $f2Target -RecordGlobal:$false
    Assert-That ($f2.Status -eq 'Fail') 'W1 F2 恢复失败分流为 FAIL'
    Assert-That $f2.RestoreFailure 'W1 F2 记为恢复/验证失败（仅一次）'
    Assert-That (-not $f2.CleanupFailure) 'W1 F2 不记清理失败'
    Assert-That $f2.Retain 'W1 F2 保留现场，未执行清理'
    Assert-That (Test-Path -LiteralPath $f2Target) 'W1 F2 目录保留未删'
    Assert-That ($f2Tally.dPass -eq 0 -and $f2Tally.dSkip -eq 0 -and $f2Tally.dFail -eq 1) 'W1 F2 计数：PASS=0 / SKIP=0 / FAIL=1（恢复失败）'
    Invoke-W1TargetCleanup -Target $f2Target | Out-Null

    # F3 Pass、恢复成功、清理成功：PASS=1 / SKIP=0 / FAIL=0，目录已清理，Retain=false。
    $f3Target = New-ExternalTarget 'w1f3'
    $f3Result = [pscustomobject]@{ Classified='Pass'; OriginalSaved=$true; Attempted=$true; RestoreOk=$true; Reason='拒绝被识别' }
    $f3 = Invoke-W1ProductionFlow -Result $f3Result -Target $f3Target
    $f3Tally = Invoke-W1ProductionTally -Flow $f3 -Reason $f3Result.Reason -Target $f3Target -RecordGlobal:$false
    Assert-That ($f3.Status -eq 'Pass') 'W1 F3 成功分流为 PASS'
    Assert-That $f3.Cleaned 'W1 F3 清理成功，目录已删除'
    Assert-That (-not $f3.RestoreFailure) 'W1 F3 无恢复失败'
    Assert-That (-not $f3.CleanupFailure) 'W1 F3 无清理失败'
    Assert-That (-not $f3.Retain) 'W1 F3 清理成功后 Retain=false（反映最终实际状态）'
    Assert-That (-not (Test-Path -LiteralPath $f3Target)) 'W1 F3 目录复查不存在'
    Assert-That ($f3Tally.dPass -eq 1 -and $f3Tally.dSkip -eq 0 -and $f3Tally.dFail -eq 0) 'W1 F3 计数：PASS=1 / SKIP=0 / FAIL=0'

    # F4 合法 Skip、未尝试修改、清理失败：PASS=0 / SKIP=1 / FAIL=1（清理问题，非恢复失败），目录保留，Retain=true。
    $f4Target = New-ExternalTarget 'w1f4'
    $f4Remover = { param($Path) throw '模拟删除失败（清理故障注入）' }
    $f4Result = [pscustomobject]@{ Classified='Skip'; OriginalSaved=$false; Attempted=$false; RestoreOk=$false; Reason='构造失败' }
    $f4 = Invoke-W1ProductionFlow -Result $f4Result -Target $f4Target -Remover $f4Remover
    $f4Tally = Invoke-W1ProductionTally -Flow $f4 -Reason $f4Result.Reason -Target $f4Target -RecordGlobal:$false
    Assert-That ($f4.Status -eq 'Skip') 'W1 F4 合法 Skip 分流仍为 SKIP'
    Assert-That $f4.CleanupFailure 'W1 F4 清理失败独立记为清理问题'
    Assert-That (-not $f4.RestoreFailure) 'W1 F4 不得把清理失败记为恢复失败'
    Assert-That (-not [string]::IsNullOrWhiteSpace($f4.CleanupError)) 'W1 F4 保留明确清理失败原因'
    Assert-That $f4.Retain 'W1 F4 清理失败目录保留，Retain=true'
    Assert-That (Test-Path -LiteralPath $f4Target) 'W1 F4 清理失败目录保留'
    Assert-That ($f4Tally.dPass -eq 0 -and $f4Tally.dSkip -eq 1 -and $f4Tally.dFail -eq 1) 'W1 F4 计数：PASS=0 / SKIP=1 / FAIL=1（清理失败，非恢复失败）'
    Invoke-W1TargetCleanup -Target $f4Target | Out-Null

    # F5 Remover 表面成功（不抛异常）但删除后复查目录仍存在：CleanupFailure=true、Retain=true、RestoreFailure=false，记一条清理 FAIL。
    $f5Target = New-ExternalTarget 'w1f5'
    $f5Remover = { param($Path) }  # 空操作：不抛异常但不删除，模拟删除动作表面成功、复查仍存在。
    $f5Result = [pscustomobject]@{ Classified='Skip'; OriginalSaved=$false; Attempted=$false; RestoreOk=$false; Reason='构造失败' }
    $f5 = Invoke-W1ProductionFlow -Result $f5Result -Target $f5Target -Remover $f5Remover
    $f5Tally = Invoke-W1ProductionTally -Flow $f5 -Reason $f5Result.Reason -Target $f5Target -RecordGlobal:$false
    Assert-That $f5.CleanupFailure 'W1 F5 复查仍存在判定为清理失败'
    Assert-That (-not $f5.RestoreFailure) 'W1 F5 不得记为恢复失败'
    Assert-That $f5.Retain 'W1 F5 复查仍存在，Retain=true'
    Assert-That (Test-Path -LiteralPath $f5Target) 'W1 F5 目录复查仍存在并保留'
    Assert-That ($f5Tally.dPass -eq 0 -and $f5Tally.dSkip -eq 1 -and $f5Tally.dFail -eq 1) 'W1 F5 计数：PASS=0 / SKIP=1 / FAIL=1（清理失败）'
    Invoke-W1TargetCleanup -Target $f5Target | Out-Null

    # ---- W1 记账双模式回归：生产模式（RecordGlobal 开）真实累加全局，回归模式（:false）不污染全局 ----
    # 计数差值直接读 $script:Pass/Skip/Fail 前后差，不依赖函数返回值；生产与回归共用 Invoke-W1ProductionTally。
    # T1 生产模式 · Pass 清理成功：全局只增加 PASS。
    $t1Target = New-ExternalTarget 'w1t1'
    $t1Flow = Invoke-W1ProductionFlow -Result ([pscustomobject]@{ Classified='Pass'; OriginalSaved=$true; Attempted=$true; RestoreOk=$true; Reason='拒绝被识别' }) -Target $t1Target
    $bp=$script:Pass; $bs=$script:Skip; $bf=$script:Fail
    $t1 = Invoke-W1ProductionTally -Flow $t1Flow -Reason '拒绝被识别' -Target $t1Target   # 生产模式（默认 RecordGlobal 开）
    # 抵消前先读取实际注入增量；随后只抵消注入票，断言在抵消之后再跑，断言 PASS/FAIL 不被回滚。
    $dp1=$script:Pass-$bp; $ds1=$script:Skip-$bs; $df1=$script:Fail-$bf
    Undo-W1InjectedTally -Tally $t1
    Assert-That ($dp1 -eq 1 -and $ds1 -eq 0 -and $df1 -eq 0) 'W1 T1 生产模式 Pass：全局只 +1 PASS'
    Assert-That ($t1.dPass -eq 1 -and $t1.dSkip -eq 0 -and $t1.dFail -eq 0) 'W1 T1 返回增量与全局一致'

    # T2 生产模式 · Skip 未触碰清理成功：全局只增加 SKIP。
    $t2Target = New-ExternalTarget 'w1t2'
    $t2Flow = Invoke-W1ProductionFlow -Result ([pscustomobject]@{ Classified='Skip'; OriginalSaved=$false; Attempted=$false; RestoreOk=$false; Reason='构造失败' }) -Target $t2Target
    $bp=$script:Pass; $bs=$script:Skip; $bf=$script:Fail
    $t2 = Invoke-W1ProductionTally -Flow $t2Flow -Reason '构造失败' -Target $t2Target
    $dp2=$script:Pass-$bp; $ds2=$script:Skip-$bs; $df2=$script:Fail-$bf
    Undo-W1InjectedTally -Tally $t2
    Assert-That ($dp2 -eq 0 -and $ds2 -eq 1 -and $df2 -eq 0) 'W1 T2 生产模式 Skip：全局只 +1 SKIP'
    Assert-That ($t2.dPass -eq 0 -and $t2.dSkip -eq 1 -and $t2.dFail -eq 0) 'W1 T2 返回增量与全局一致'

    # T3 生产模式 · Fail 已尝试恢复失败：全局只增加 1 条 FAIL，不重复计数。
    $t3Target = New-ExternalTarget 'w1t3'
    $t3Remover = { param($Path) throw 'T3 不应调用 Remover' }
    $t3Flow = Invoke-W1ProductionFlow -Result ([pscustomobject]@{ Classified='Fail'; OriginalSaved=$true; Attempted=$true; RestoreOk=$false; Reason='恢复失败' }) -Target $t3Target -Remover $t3Remover
    $bp=$script:Pass; $bs=$script:Skip; $bf=$script:Fail
    $t3 = Invoke-W1ProductionTally -Flow $t3Flow -Reason '恢复失败' -Target $t3Target
    $dp3=$script:Pass-$bp; $ds3=$script:Skip-$bs; $df3=$script:Fail-$bf
    Undo-W1InjectedTally -Tally $t3
    Assert-That ($dp3 -eq 0 -and $ds3 -eq 0 -and $df3 -eq 1) 'W1 T3 生产模式 Fail：全局只 +1 FAIL（不重复）'
    Assert-That ($t3.dPass -eq 0 -and $t3.dSkip -eq 0 -and $t3.dFail -eq 1) 'W1 T3 返回增量与全局一致'
    Invoke-W1TargetCleanup -Target $t3Target | Out-Null

    # T4 生产模式 · Skip + 清理失败：全局 SKIP+1、FAIL+1，失败属清理问题而非恢复失败。
    $t4Target = New-ExternalTarget 'w1t4'
    $t4Remover = { param($Path) throw '模拟删除失败（清理故障注入）' }
    $t4Flow = Invoke-W1ProductionFlow -Result ([pscustomobject]@{ Classified='Skip'; OriginalSaved=$false; Attempted=$false; RestoreOk=$false; Reason='构造失败' }) -Target $t4Target -Remover $t4Remover
    $bp=$script:Pass; $bs=$script:Skip; $bf=$script:Fail
    $t4 = Invoke-W1ProductionTally -Flow $t4Flow -Reason '构造失败' -Target $t4Target
    $dp4=$script:Pass-$bp; $ds4=$script:Skip-$bs; $df4=$script:Fail-$bf
    Undo-W1InjectedTally -Tally $t4
    Assert-That ($dp4 -eq 0 -and $ds4 -eq 1 -and $df4 -eq 1) 'W1 T4 生产模式 Skip+清理失败：SKIP+1 / FAIL+1'
    Assert-That $t4Flow.CleanupFailure 'W1 T4 失败归类为清理问题'
    Assert-That (-not $t4Flow.RestoreFailure) 'W1 T4 不是恢复失败'
    Assert-That ($t4.dPass -eq 0 -and $t4.dSkip -eq 1 -and $t4.dFail -eq 1) 'W1 T4 返回增量与全局一致'
    Invoke-W1TargetCleanup -Target $t4Target | Out-Null

    # T5 回归模式 · RecordGlobal=false：全局三计数完全不变，仅返回正确归类增量。
    $t5Target = New-ExternalTarget 'w1t5'
    $t5Flow = Invoke-W1ProductionFlow -Result ([pscustomobject]@{ Classified='Pass'; OriginalSaved=$true; Attempted=$true; RestoreOk=$true; Reason='拒绝被识别' }) -Target $t5Target
    $bp=$script:Pass; $bs=$script:Skip; $bf=$script:Fail
    $t5 = Invoke-W1ProductionTally -Flow $t5Flow -Reason '拒绝被识别' -Target $t5Target -RecordGlobal:$false
    Assert-That ($script:Pass-$bp -eq 0 -and $script:Skip-$bs -eq 0 -and $script:Fail-$bf -eq 0) 'W1 T5 RecordGlobal=false：全局计数完全不变'
    Assert-That ($t5.dPass -eq 1 -and $t5.dSkip -eq 0 -and $t5.dFail -eq 0) 'W1 T5 回归模式仍返回正确增量'
    Invoke-W1TargetCleanup -Target $t5Target | Out-Null

    # ---- 反向自检（仅 $env:W1_TALLY_FAULT_SELFTEST=1 触发）：故意失败仍保留 FAIL、注入票不污染汇总 ----
    if ($env:W1_TALLY_FAULT_SELFTEST -eq '1') {
        Write-Host "`n=== W1 Tally 反向自检：断言 FAIL 不被回滚、注入票不污染汇总 ==="
        $r3Remover = { param($Path) throw 'R3 不应调用 Remover' }
        $r4Remover = { param($Path) throw '模拟删除失败（清理故障注入）' }
        Invoke-W1TallyFaultSelfTest -Tag 'w1r1' `
            -Result ([pscustomobject]@{ Classified='Pass'; OriginalSaved=$true; Attempted=$true; RestoreOk=$true; Reason='反向' }) `
            -ExpPass 1 -ExpSkip 0 -ExpFail 0
        Invoke-W1TallyFaultSelfTest -Tag 'w1r2' `
            -Result ([pscustomobject]@{ Classified='Skip'; OriginalSaved=$false; Attempted=$false; RestoreOk=$false; Reason='反向' }) `
            -ExpPass 0 -ExpSkip 1 -ExpFail 0
        Invoke-W1TallyFaultSelfTest -Tag 'w1r3' `
            -Result ([pscustomobject]@{ Classified='Fail'; OriginalSaved=$true; Attempted=$true; RestoreOk=$false; Reason='反向' }) `
            -Remover $r3Remover -ExpPass 0 -ExpSkip 0 -ExpFail 1
        Invoke-W1TallyFaultSelfTest -Tag 'w1r4' `
            -Result ([pscustomobject]@{ Classified='Skip'; OriginalSaved=$false; Attempted=$false; RestoreOk=$false; Reason='反向' }) `
            -Remover $r4Remover -ExpPass 0 -ExpSkip 1 -ExpFail 1
    }



    # ---- TEMP/TMP 重叠四类（Test-AllowedWorkRoot）----
    # S1 二者相同：一层专用目录允许
    $s1Temp = Join-Path $ancBase ('s1-' + (New-Guid).ToString('N').Substring(0, 6))
    New-Item -ItemType Directory -Path $s1Temp -Force | Out-Null
    $env:TEMP = $s1Temp; $env:TMP = $s1Temp
    $s1Root = Join-Path $s1Temp ('ncm2-win-verify-s1-' + (New-Guid).ToString('N').Substring(0, 6))
    $s1g = Test-AllowedWorkRoot -FullPath (Get-NormPath $s1Root) -SourceProjRoot $script:SourceProjRoot
    Assert-That $s1g.Ok ('TEMP/TMP 相同，一层专用目录通过: ' + $s1g.Reason)

    # S2 二者互不相关：TEMP 一层专用允许（TMP 无关）
    $s2Temp = Join-Path $ancBase ('s2t-' + (New-Guid).ToString('N').Substring(0, 6))
    $s2Tmp  = Join-Path $ancBase ('s2m-' + (New-Guid).ToString('N').Substring(0, 6))
    New-Item -ItemType Directory -Path $s2Temp -Force | Out-Null
    New-Item -ItemType Directory -Path $s2Tmp -Force | Out-Null
    $env:TEMP = $s2Temp; $env:TMP = $s2Tmp
    $s2Root = Join-Path $s2Temp ('ncm2-win-verify-s2-' + (New-Guid).ToString('N').Substring(0, 6))
    $s2g = Test-AllowedWorkRoot -FullPath (Get-NormPath $s2Root) -SourceProjRoot $script:SourceProjRoot
    Assert-That $s2g.Ok ('TEMP/TMP 互不相关，TEMP 一层专用通过: ' + $s2g.Reason)

    # S3 TEMP 是 TMP 父级（TMP 嵌套在 TEMP 下）：WorkRoot 在 TMP 一层，相对 TEMP 为深层 → 拒绝
    $s3Temp = Join-Path $ancBase ('s3t-' + (New-Guid).ToString('N').Substring(0, 6))
    $s3Tmp  = Join-Path $s3Temp ('s3m-' + (New-Guid).ToString('N').Substring(0, 6))
    New-Item -ItemType Directory -Path $s3Tmp -Force | Out-Null
    $env:TEMP = $s3Temp; $env:TMP = $s3Tmp
    $s3Root = Join-Path $s3Tmp ('ncm2-win-verify-s3-' + (New-Guid).ToString('N').Substring(0, 6))
    $s3g = Test-AllowedWorkRoot -FullPath (Get-NormPath $s3Root) -SourceProjRoot $script:SourceProjRoot
    Assert-That (-not $s3g.Ok) ('TEMP 为 TMP 父级，嵌套深层被拒绝: ' + $s3g.Reason)

    # S4 TMP 是 TEMP 父级（TEMP 嵌套在 TMP 下）：对称，深层 → 拒绝
    $s4Tmp  = Join-Path $ancBase ('s4m-' + (New-Guid).ToString('N').Substring(0, 6))
    $s4Temp = Join-Path $s4Tmp ('s4t-' + (New-Guid).ToString('N').Substring(0, 6))
    New-Item -ItemType Directory -Path $s4Temp -Force | Out-Null
    $env:TEMP = $s4Temp; $env:TMP = $s4Tmp
    $s4Root = Join-Path $s4Temp ('ncm2-win-verify-s4-' + (New-Guid).ToString('N').Substring(0, 6))
    $s4g = Test-AllowedWorkRoot -FullPath (Get-NormPath $s4Root) -SourceProjRoot $script:SourceProjRoot
    Assert-That (-not $s4g.Ok) ('TMP 为 TEMP 父级，嵌套深层被拒绝: ' + $s4g.Reason)
}
finally {
    foreach ($v in 'TEMP', 'TMP', 'USERPROFILE', 'LOCALAPPDATA', 'HOME') {
        if ($null -eq $ancSaved[$v]) { [Environment]::SetEnvironmentVariable($v, $null) }
        else { [Environment]::SetEnvironmentVariable($v, $ancSaved[$v]) }
    }
}

# ---------------------------------------------------------------------------
# C6 缺标记 / RootId 不符 / 路径不符：拒绝清理
# ---------------------------------------------------------------------------
Write-Host "`n=== C6 根身份不符拒绝 ==="
# C6-a 缺标记
$c6a = Join-Path $script:TempBase ("ncm2-win-verify-c6a-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
foreach ($d in $script:ExpectedDirs) { New-Item -ItemType Directory -Path (Join-Path $c6a $d) -Force | Out-Null }
$r6a = Remove-VerifyWorkRootSafe -WorkRoot $c6a -RootId 'root-missing' -BaselineSha 'regress-baseline' `
    -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
Assert-That (-not $r6a.Ok) ("缺专用标记被拒绝: " + $r6a.Reason)

# C6-b RootId 不符
$c6b = Join-Path $script:TempBase ("ncm2-win-verify-c6b-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
$s6b = New-Scaffold -Root $c6b -RunId 'run-c6b'
$r6b = Remove-VerifyWorkRootSafe -WorkRoot $c6b -RootId ('root-' + (New-Guid).ToString('N').Substring(0, 8)) `
    -BaselineSha 'regress-baseline' -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
Assert-That (-not $r6b.Ok) ("RootId 不匹配被拒绝: " + $r6b.Reason)

# C6-c 路径不符（标记内 work_root 指向另一路径）
$c6c = Join-Path $script:TempBase ("ncm2-win-verify-c6c-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
$s6c = New-Scaffold -Root $c6c -RunId 'run-c6c'
$otherRoot = Join-Path $script:TempBase ("ncm2-win-verify-other-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
$marker = Read-VerifyMarker -WorkRoot $c6c
$marker.work_root = $otherRoot
$marker | ConvertTo-Json -Depth 4 | Out-File -FilePath (Join-Path $c6c '.ncm2-verify-marker') -Encoding UTF8
$r6c = Remove-VerifyWorkRootSafe -WorkRoot $c6c -RootId $s6c.RootId -BaselineSha 'regress-baseline' `
    -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
Assert-That (-not $r6c.Ok) ("标记路径不匹配被拒绝: " + $r6c.Reason)

# ---------------------------------------------------------------------------
# C7 子目录缺失 / 被替换为非目录：拒绝清理
# ---------------------------------------------------------------------------
Write-Host "`n=== C7 结构不符拒绝 ==="
# C7-a 缺少 data 目录
$c7a = Join-Path $script:TempBase ("ncm2-win-verify-c7a-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
foreach ($d in @('repo', '.venv', 'logs', 'results')) { New-Item -ItemType Directory -Path (Join-Path $c7a $d) -Force | Out-Null }
$rootId7a = New-RootId
Write-VerifyMarker -WorkRoot $c7a -RootId $rootId7a -RunId 'run-c7a' -BaselineSha 'regress-baseline' -ExpectedDirs $script:ExpectedDirs
$r7a = Remove-VerifyWorkRootSafe -WorkRoot $c7a -RootId $rootId7a -BaselineSha 'regress-baseline' `
    -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
Assert-That (-not $r7a.Ok) ("缺少期望子目录被拒绝: " + $r7a.Reason)

# C7-b repo 被替换为普通文件
$c7b = Join-Path $script:TempBase ("ncm2-win-verify-c7b-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
$s7b = New-Scaffold -Root $c7b -RunId 'run-c7b'
Remove-Item -LiteralPath (Join-Path $c7b 'repo') -Recurse -Force
'not-a-dir' | Out-File -FilePath (Join-Path $c7b 'repo') -Encoding UTF8
$r7b = Remove-VerifyWorkRootSafe -WorkRoot $c7b -RootId $s7b.RootId -BaselineSha 'regress-baseline' `
    -SourceProjRoot $script:SourceProjRoot -ExpectedDirs $script:ExpectedDirs
Assert-That (-not $r7b.Ok) ("子目录被替换为非目录被拒绝: " + $r7b.Reason)

# ---------------------------------------------------------------------------
# C11 隔离子目录身份校验（真实 Test-IsolatedChildDir）：空/相等根/越界/链接/身份不可读
# 拒绝，普通目录通过；复用根时同样拦截预置链接替换。链接创建按环境可构造性区分
# 真实测试 / 权限阻断(SKIP) / 未覆盖，不把 SKIP 计作 PASS。
# ---------------------------------------------------------------------------
Write-Host "`n=== C11 隔离子目录身份校验 ==="

$c11Root = Join-Path $script:TempBase ("ncm2-win-verify-c11-{0}" -f (New-Guid).ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $c11Root -Force | Out-Null

# C11-1 空子目录路径 → 拒绝
$c11a = Test-IsolatedChildDir -WorkRoot $c11Root -Child ''
Assert-That (-not $c11a.Ok) ("C11-1 空子目录路径被拒绝: " + $c11a.Reason)

# C11-2 子目录等于隔离根本身 → 拒绝
$c11b = Test-IsolatedChildDir -WorkRoot $c11Root -Child $c11Root
Assert-That (-not $c11b.Ok) ("C11-2 等于隔离根被拒绝: " + $c11b.Reason)

# C11-3 越出隔离根（TempBase 下另一目录）→ 拒绝
$c11Outside = Join-Path $script:TempBase ("ncm2-win-verify-c11-out-{0}" -f (New-Guid).ToString('N').Substring(0, 6))
New-Item -ItemType Directory -Path $c11Outside -Force | Out-Null
$c11c = Test-IsolatedChildDir -WorkRoot $c11Root -Child $c11Outside
Assert-That (-not $c11c.Ok) ("C11-3 越出隔离根被拒绝: " + $c11c.Reason)

# C11-4 待创建叶子目录（不存在）→ 允许，State=Missing（创建前校验口径）
$c11Missing = Join-Path $c11Root 'trial'
$c11d = Test-IsolatedChildDir -WorkRoot $c11Root -Child $c11Missing
Assert-That $c11d.Ok ("C11-4 待创建叶子目录放行: " + $c11d.Reason)
Assert-That ($c11d.State -eq 'Missing') ("C11-4 状态为 Missing: " + $c11d.State)

# C11-5 正常普通目录（存在、非链接）→ 允许，State=Present
New-Item -ItemType Directory -Path $c11Missing -Force | Out-Null
$c11e = Test-IsolatedChildDir -WorkRoot $c11Root -Child $c11Missing
Assert-That $c11e.Ok ("C11-5 普通目录通过: " + $c11e.Reason)
Assert-That ($c11e.State -eq 'Present') ("C11-5 状态为 Present: " + $c11e.State)

# C11-6 trial 被 Junction 替换 → 拒绝（环境不支持则 SKIP，不伪造通过）
$c11Target = New-ExternalTarget 'c11'
$c11Before = Get-KeeperHash $c11Target
if ($script:JunctionSupported) {
    $c11Trial = Join-Path $c11Root 'trial'
    Remove-Item -LiteralPath $c11Trial -Recurse -Force
    New-Item -ItemType Junction -Path $c11Trial -Target $c11Target -ErrorAction Stop | Out-Null
    $c11f = Test-IsolatedChildDir -WorkRoot $c11Root -Child $c11Trial
    Assert-That (-not $c11f.Ok) ("C11-6 trial 为 Junction 被拒绝: " + $c11f.Reason)
    Assert-KeeperUnchanged -Dir $c11Target -BeforeHash $c11Before -Label 'C11-6 Junction'
} else {
    Assert-Skip 'C11-6 trial Junction 替换：当前环境（Linux）不支持创建 Junction（Windows 专有），由 Windows 本机回归覆盖'
}

# C11-7 signing 被 SymbolicLink 替换 → 拒绝（无特权则 SKIP）
$c11Sign = Join-Path $c11Root 'signing'
try {
    New-Item -ItemType SymbolicLink -Path $c11Sign -Target $c11Target -ErrorAction Stop | Out-Null
    $c11g = Test-IsolatedChildDir -WorkRoot $c11Root -Child $c11Sign
    Assert-That (-not $c11g.Ok) ("C11-7 signing 为符号链接被拒绝: " + $c11g.Reason)
    Assert-KeeperUnchanged -Dir $c11Target -BeforeHash $c11Before -Label 'C11-7 符号链接'
} catch {
    Assert-Skip ("C11-7 signing 符号链接：当前环境无法创建: " + $_.Exception.Message)
}

# C11-8 appdata 被 Junction 替换 → 拒绝
$c11App = Join-Path $c11Root 'appdata'
if ($script:JunctionSupported) {
    New-Item -ItemType Junction -Path $c11App -Target $c11Target -ErrorAction Stop | Out-Null
    $c11h = Test-IsolatedChildDir -WorkRoot $c11Root -Child $c11App
    Assert-That (-not $c11h.Ok) ("C11-8 appdata 为 Junction 被拒绝: " + $c11h.Reason)
    Assert-KeeperUnchanged -Dir $c11Target -BeforeHash $c11Before -Label 'C11-8 Junction'
} else {
    Assert-Skip 'C11-8 appdata Junction 替换：当前环境（Linux）不支持创建 Junction（Windows 专有）'
}

# C11-9 条目无权读取（替身 UnauthorizedAccess）→ fail-closed
$c11iPath = Join-Path $c11Root 'appdata'
$c11iLookup = New-AncestorFaultLookup -FaultPath $c11iPath -FaultKind 'unauth'
$c11i = Test-IsolatedChildDir -WorkRoot $c11Root -Child $c11iPath -ItemLookup $c11iLookup
Assert-That (-not $c11i.Ok) ("C11-9 条目无权读取被拒绝: " + $c11i.Reason)

# C11-10 条目身份不可确认（替身返回 null）→ fail-closed
$c11jPath = Join-Path $c11Root 'signing'
$c11jLookup = New-AncestorFaultLookup -FaultPath $c11jPath -FaultKind 'null'
$c11j = Test-IsolatedChildDir -WorkRoot $c11Root -Child $c11jPath -ItemLookup $c11jLookup
Assert-That (-not $c11j.Ok) ("C11-10 条目身份不可确认被拒绝: " + $c11j.Reason)

# C11-11 条目属性读取异常（替身 AttrReader 抛错）→ 保守阻断
$c11k = Test-IsolatedChildDir -WorkRoot $c11Root -Child $c11Missing `
    -AttrReader { param($E) throw [System.UnauthorizedAccessException]::new('attr denied') } `
    -LinkTypeReader { param($E) return '' }
Assert-That (-not $c11k.Ok) ("C11-11 属性读取异常被拒绝: " + $c11k.Reason)

# 目录枚举失败分支由祖先链既有 C8/C10 覆盖；本批替身覆盖身份读取/属性读取异常。

# ---------------------------------------------------------------------------
# C8 无法枚举 / 无法判断链接类型（环境不可靠构造，标 SKIP，静态规则覆盖）
# ---------------------------------------------------------------------------
Write-Host "`n=== C8 不可枚举/类型未知 ==="
Assert-Skip '当前 Linux 环境无法稳定构造不可枚举目录或无法读取属性的条目；该拒绝分支由静态检查与代码审查覆盖'

# ---------------------------------------------------------------------------
# C9 处置前窗口替换（复核重扫全后代；环境不可在检查→处置窗口外部触发，标 SKIP）
# ---------------------------------------------------------------------------
Write-Host "`n=== C9 处置前竞态复核 ==="
Assert-Skip '处置前复核在单次调用内完成全后代重扫，外部无法在检查→处置窗口间替换；TOCTOU 仅被缩小未被消除，竞态拒绝分支由代码审查 + C2/C4/C5 覆盖'

# ---------------------------------------------------------------------------
# 收尾：清理回归自建临时目录（脚本自有隔离样例，非用户数据）
# ---------------------------------------------------------------------------
$cleanupCandidates = @($reuseRoot, $c1, $c6a, $c6b, $c6c, $c7a, $c7b, $c4, $c5, $c3, $c2, $c3Target, $c4Target, $c5Target, $c2Target, $regressRoot, $c11Root, $c11Target, $c11Outside)
foreach ($p in $cleanupCandidates) {
    if ($p -and (Test-Path -LiteralPath $p)) {
        Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Write-Host ("`n回归结果: PASS={0} FAIL={1} SKIP={2}" -f $script:Pass, $script:Fail, $script:Skip)
if ($script:Fail -gt 0) { exit 1 } else { exit 0 }
