<#
.SYNOPSIS
    NCM 2.0 Windows 隔离验证脚本 · 公共安全函数模块。

.DESCRIPTION
    被 Run-WindowsVerify.ps1 与 test_windows_verify_isolation.ps1 共同 dot-source，
    主脚本与行为回归调用同一份实现，不各自复刻近似逻辑。

    覆盖：隔离根安全校验、专用身份标记读写与核验、后代重解析点（符号链接 /
    Junction / 其他 ReparsePoint）递归扫描（不跟随链接）、安全清理编排。

    本模块不执行 pytest、不连接云盘、不接触正式书库；所有判定均围绕临时隔离根。
#>

# 期望子目录结构（与主脚本保持一致）。
$script:VerifyExpectedDirs = @('repo', '.venv', 'data', 'logs', 'results')

function Get-NormPath {
    param([string]$Path)
    if ([string]::IsNullOrWhiteSpace($Path)) { return '' }
    return [System.IO.Path]::GetFullPath($Path).TrimEnd('\', '/')
}

function Test-AllowedWorkRoot {
    param([string]$FullPath, [string]$SourceProjRoot)
    if ([string]::IsNullOrWhiteSpace($FullPath)) { return @{ Ok = $false; Reason = '路径为空' } }

    $root = [System.IO.Path]::GetPathRoot($FullPath)
    if ($FullPath -eq $root) { return @{ Ok = $false; Reason = "拒绝磁盘根目录: $FullPath" } }

    $denyPrefixes = @($env:USERPROFILE, $env:HOME, $env:LOCALAPPDATA,
                      ${env:ProgramFiles}, ${env:ProgramFiles(x86)}, $SourceProjRoot) |
        Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
        ForEach-Object { Get-NormPath $_ }

    foreach ($dp in $denyPrefixes) {
        if ([string]::IsNullOrWhiteSpace($dp)) { continue }
        if ($FullPath -eq $dp -or $FullPath.StartsWith($dp + '\', [System.StringComparison]::OrdinalIgnoreCase)) {
            return @{ Ok = $false; Reason = "拒绝位于受保护目录: $FullPath（前缀 $dp）" }
        }
    }

    $tempRoots = @($env:TEMP, $env:TMP) |
        Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
        ForEach-Object { Get-NormPath $_ } | Select-Object -Unique
    $inTemp = $false
    foreach ($tp in $tempRoots) {
        if ($FullPath -eq $tp -or $FullPath.StartsWith($tp + '\', [System.StringComparison]::OrdinalIgnoreCase)) { $inTemp = $true }
    }
    $leaf = [System.IO.Path]::GetFileName($FullPath)
    $专用 = $leaf.StartsWith('ncm2-win-verify-', [System.StringComparison]::OrdinalIgnoreCase)
    if (-not ($inTemp -or $专用)) {
        return @{ Ok = $false; Reason = "拒绝非专用隔离目录: $FullPath（须在 TEMP 下或使用 ncm2-win-verify- 前缀）" }
    }
    return @{ Ok = $true; Reason = '允许' }
}

function Write-VerifyMarker {
    param([string]$WorkRoot, [string]$RunId, [string]$BaselineSha, [string[]]$ExpectedDirs)
    if (-not (Test-Path -LiteralPath $WorkRoot)) { New-Item -ItemType Directory -Path $WorkRoot -Force | Out-Null }
    $marker = [ordered]@{
        tool          = 'ncm2-win-verify'
        run_id        = $RunId
        work_root     = $WorkRoot
        baseline_sha  = $BaselineSha
        created_at    = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')
        expected_dirs = $ExpectedDirs
    }
    $markerPath = Join-Path $WorkRoot '.ncm2-verify-marker'
    $marker | ConvertTo-Json -Depth 4 | Out-File -FilePath $markerPath -Encoding UTF8
}

function Read-VerifyMarker {
    param([string]$WorkRoot)
    $markerPath = Join-Path $WorkRoot '.ncm2-verify-marker'
    if (-not (Test-Path -LiteralPath $markerPath)) { return $null }
    try { return (Get-Content -LiteralPath $markerPath -Raw | ConvertFrom-Json) } catch { return $null }
}

function Test-MarkerIdentity {
    param([string]$WorkRoot, [string]$RunId, [string[]]$ExpectedDirs)

    $marker = Read-VerifyMarker -WorkRoot $WorkRoot
    if ($null -eq $marker) { return @{ Ok = $false; Reason = '缺少专用标记文件'; Marker = $null } }

    $markerRoot = Get-NormPath $marker.work_root
    $normRoot = Get-NormPath $WorkRoot
    if ($markerRoot -ne $normRoot) {
        return @{ Ok = $false; Reason = "标记路径不一致: 标记=$markerRoot，当前=$normRoot"; Marker = $marker }
    }
    if ([string]$marker.run_id -ne $RunId) {
        return @{ Ok = $false; Reason = "标记 RunId 不一致: 标记=$($marker.run_id)，当前=$RunId"; Marker = $marker }
    }
    if ($null -ne $ExpectedDirs) {
        foreach ($d in $ExpectedDirs) {
            $child = Join-Path $WorkRoot $d
            if (-not (Test-Path -LiteralPath $child)) {
                return @{ Ok = $false; Reason = "缺少期望子目录: $d"; Marker = $marker }
            }
            if (-not (Test-Path -LiteralPath $child -PathType Container)) {
                return @{ Ok = $false; Reason = "期望子目录被替换为非目录: $d"; Marker = $marker }
            }
        }
    }
    return @{ Ok = $true; Reason = '标记身份一致'; Marker = $marker }
}

function Test-ReparseEntry {
    param($Entry)
    # 返回 @{ IsLink=[bool]; LinkType=[string]; Reason=[string] }
    $isReparse = $false
    try {
        $isReparse = (($Entry.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0)
    } catch {
        return @{ IsLink = $true; LinkType = '<unknown>'; Reason = "无法读取属性: $($_.Exception.Message)" }
    }
    $linkType = [string]$Entry.LinkType
    if ($isReparse -or -not [string]::IsNullOrWhiteSpace($linkType)) {
        return @{ IsLink = $true; LinkType = $linkType; Reason = '重解析点 / 链接' }
    }
    return @{ IsLink = $false; LinkType = ''; Reason = '' }
}

function Find-ReparseLinks {
    # 递归枚举全部后代；遇到链接/重解析点不跟随进入其目标目录。
    # 任一后代为链接、或无法枚举/无法判断类型，整体判拒绝。
    param([string]$Root)

    $links = @()
    $stack = New-Object System.Collections.Stack
    $stack.Push($Root)

    while ($stack.Count -gt 0) {
        $dir = $stack.Pop()
        $entries = @()
        try {
            $entries = @(Get-ChildItem -LiteralPath $dir -Force -ErrorAction Stop)
        } catch {
            return @{ Ok = $false; Links = $links; Reason = "无法枚举目录: $dir :: $($_.Exception.Message)" }
        }
        foreach ($entry in $entries) {
            $probe = Test-ReparseEntry -Entry $entry
            if ($probe.IsLink) {
                $links += [pscustomobject]@{
                    Path      = $entry.FullName
                    LinkType  = $probe.LinkType
                    Attributes = [string]$entry.Attributes
                }
                continue   # 不跟随链接目录/文件，不入栈
            }
            if ($entry.PSIsContainer) { $stack.Push($entry.FullName) }
        }
    }

    if ($links.Count -gt 0) {
        return @{ Ok = $false; Links = $links; Reason = "发现 $($links.Count) 个链接/重解析点，拒绝清理" }
    }
    return @{ Ok = $true; Links = @(); Reason = '无后代链接/重解析点' }
}

function Remove-VerifyWorkRootSafe {
    # 安全清理编排。返回 @{ Ok=[bool]; Action=[string]; Reason=[string]; Cleaned=[bool] }
    param(
        [string]$WorkRoot,
        [string]$RunId,
        [string]$BaselineSha,
        [string]$SourceProjRoot,
        [string[]]$ExpectedDirs
    )

    $norm = Get-NormPath $WorkRoot
    if ([string]::IsNullOrWhiteSpace($norm)) { return @{ Ok = $false; Action = 'rejected'; Reason = '路径为空'; Cleaned = $false } }
    if (-not (Test-Path -LiteralPath $norm)) { return @{ Ok = $true; Action = 'absent'; Reason = '隔离根不存在，无需清理'; Cleaned = $false } }

    # 1. 根自身链接类型检查。
    try {
        $rootItem = Get-Item -LiteralPath $norm -Force
        $rootProbe = Test-ReparseEntry -Entry $rootItem
        if ($rootProbe.IsLink) {
            return @{ Ok = $false; Action = 'rejected'; Reason = "根为链接/$($rootProbe.LinkType)，拒绝清理: $norm"; Cleaned = $false }
        }
    } catch {
        return @{ Ok = $false; Action = 'rejected'; Reason = "无法读取根属性: $($_.Exception.Message)"; Cleaned = $false }
    }

    # 2. 安全根校验（禁根目录/用户目录/工程目录/非专用目录）。
    $guard = Test-AllowedWorkRoot -FullPath $norm -SourceProjRoot $SourceProjRoot
    if (-not $guard.Ok) { return @{ Ok = $false; Action = 'rejected'; Reason = $guard.Reason; Cleaned = $false } }

    # 3. 标记身份与结构核验。
    $markerCheck = Test-MarkerIdentity -WorkRoot $norm -RunId $RunId -ExpectedDirs $ExpectedDirs
    if (-not $markerCheck.Ok) { return @{ Ok = $false; Action = 'rejected'; Reason = $markerCheck.Reason; Cleaned = $false } }

    # 4. 后代链接递归扫描（不跟随）。
    $scan = Find-ReparseLinks -Root $norm
    if (-not $scan.Ok) { return @{ Ok = $false; Action = 'rejected'; Reason = $scan.Reason; Cleaned = $false } }

    # 5. 删除前二次轻量复核，缩小检查→删除竞态窗口：根仍存在、仍非链接、标记仍在。
    try {
        $recheck = Get-Item -LiteralPath $norm -Force
        if ((Test-ReparseEntry -Entry $recheck).IsLink) {
            return @{ Ok = $false; Action = 'rejected'; Reason = '删除前复核发现根已被替换为链接'; Cleaned = $false }
        }
        $reMarker = Read-VerifyMarker -WorkRoot $norm
        if ($null -eq $reMarker -or [string]$reMarker.run_id -ne $RunId) {
            return @{ Ok = $false; Action = 'rejected'; Reason = '删除前复核标记已变更或丢失'; Cleaned = $false }
        }
    } catch {
        return @{ Ok = $false; Action = 'rejected'; Reason = "删除前复核异常: $($_.Exception.Message)"; Cleaned = $false }
    }

    # 6. 执行删除并验证结果，失败不静默吞掉。
    try {
        Remove-Item -LiteralPath $norm -Recurse -Force -ErrorAction Stop
        if (Test-Path -LiteralPath $norm) {
            return @{ Ok = $false; Action = 'failed'; Reason = '删除后路径仍存在，清理未完成'; Cleaned = $false }
        }
        return @{ Ok = $true; Action = 'cleaned'; Reason = '校验通过，隔离根已清理'; Cleaned = $true }
    } catch {
        return @{ Ok = $false; Action = 'failed'; Reason = "删除异常: $($_.Exception.Message)"; Cleaned = $false }
    }
}
