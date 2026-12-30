<#
.SYNOPSIS
    NCM 2.0 Windows 隔离验证脚本 · 公共安全函数模块。

.DESCRIPTION
    被 Run-WindowsVerify.ps1 与 test_windows_verify_isolation.ps1 共同 dot-source，
    主脚本与行为回归调用同一份实现，不各自复刻近似逻辑。

    覆盖：隔离根安全校验、根身份（RootId）标记读写与核验、后代重解析点
    （符号链接 / Junction / 其他 ReparsePoint）递归扫描（不跟随链接）、
    本轮结果收集与完整性校验、安全清理编排（只校验与记录，不自动递归删除）。

    身份模型：隔离根使用稳定 RootId（跨多轮复用保持不变）；单轮运行使用独立
    RunId（每轮不同，仅记录最近轮次）。复用核对 RootId / 路径 / 基线 / 结构，
    不要求标记中的 run_id 等于本轮 RunId。

    本模块不执行 pytest、不连接云盘、不接触正式书库；所有判定均围绕临时隔离根。

.NOTES
    清理边界：当前实现无法提供“不跟随 ReparsePoint、不会删除外部目标”的可靠
    递归删除保证，因此**取消自动递归清理**：校验通过也只保留现场（retained），
    提示用户手动处理。两次链接扫描只能缩小 TOCTOU 窗口，不能完全消除竞态；
    根/后代出现链接、无法枚举、属性未知、身份或结构变化时一律 fail-closed 拒绝，
    不删除、不覆盖用户已有文件。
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

    $norm = Get-NormPath $FullPath

    # 磁盘根目录拒绝
    $root = [System.IO.Path]::GetPathRoot($norm)
    if ([string]::IsNullOrWhiteSpace($root) -or $norm -eq $root) {
        return @{ Ok = $false; Reason = "拒绝磁盘根目录: $norm" }
    }

    function Test-PathUnder {
        param([string]$Path, [string]$Base)
        if ([string]::IsNullOrWhiteSpace($Base)) { return $false }
        if ($Path -eq $Base) { return $true }
        $bp = $Base.TrimEnd('\', '/')
        return $Path.StartsWith($bp + '\', [System.StringComparison]::OrdinalIgnoreCase) -or
               $Path.StartsWith($bp + '/', [System.StringComparison]::OrdinalIgnoreCase)
    }
    function Test-PathDirectChild {
        param([string]$Path, [string]$Base)
        if ([string]::IsNullOrWhiteSpace($Base)) { return $false }
        $bp = $Base.TrimEnd('\', '/')
        $prefix = $bp + [System.IO.Path]::DirectorySeparatorChar
        if (-not $Path.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) { return $false }
        $rest = $Path.Substring($prefix.Length)
        # 剩余段不得再含分隔符，确保是直接一层（不把深层子级误判为一层）。
        return (-not $rest.Contains('\')) -and (-not $rest.Contains('/'))
    }

    # 工程目录本身及其任意子级一律拒绝（即使落在 TEMP 下也不豁免；前缀不能绕过）。
    if (-not [string]::IsNullOrWhiteSpace($SourceProjRoot)) {
        $proj = Get-NormPath $SourceProjRoot
        if (Test-PathUnder $norm $proj) {
            return @{ Ok = $false; Reason = "拒绝工程目录及其子级: $norm" }
        }
    }

    # 受保护锚点：锚点本身拒绝；锚点下其余位置由后续临时根专用规则统一判定。
    # 前缀目录若不在允许临时根内，仍会被后续规则拒绝，不得借前缀绕过锚点保护。
    $protected = @($env:USERPROFILE, $env:HOME, $env:LOCALAPPDATA,
                   ${env:ProgramFiles}, ${env:ProgramFiles(x86)}) |
        Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
        ForEach-Object { Get-NormPath $_ } | Select-Object -Unique

    foreach ($dp in $protected) {
        if ([string]::IsNullOrWhiteSpace($dp)) { continue }
        if ($norm -eq $dp) {
            return @{ Ok = $false; Reason = "拒绝受保护目录本身: $norm（锚点 $dp）" }
        }
    }

    # 临时根（TEMP / TMP）分别规范化、分别做完整边界校验。两个根互不豁免：
    # 不因先匹配一个临时根就跳过另一个临时根的层级限制。对每个根分别判定
    # 关系（相等 / 下一层 / 深层子级 / 无关），任一根判为相等或深层即拒绝。
    $tempRoots = @($env:TEMP, $env:TMP) |
        Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
        ForEach-Object { Get-NormPath $_ } | Select-Object -Unique

    $equalTemp = $false
    $deepTemp  = $false
    $directRoots = @()
    foreach ($tp in $tempRoots) {
        if ([string]::IsNullOrWhiteSpace($tp)) { continue }
        if ($norm -eq $tp) { $equalTemp = $true; continue }
        if (Test-PathDirectChild $norm $tp) { $directRoots += $tp; continue }
        if (Test-PathUnder $norm $tp) { $deepTemp = $true; continue }
    }

    if ($equalTemp) {
        return @{ Ok = $false; Reason = "拒绝临时根目录本身: $norm（仅允许其下一层专用隔离目录）" }
    }
    if ($deepTemp) {
        # 临时根下更深层级（专用目录内部子目录、普通目录子目录、嵌套临时根下的深层）一律拒绝。
        return @{ Ok = $false; Reason = "拒绝临时根下非专用根目录: $norm（仅允许临时根下一层 ncm2-win-verify-* 目录）" }
    }
    if ($directRoots.Count -eq 0) {
        return @{ Ok = $false; Reason = "拒绝非临时位置: $norm（WorkRoot 必须位于 TEMP/TMP 下一层专用隔离目录）" }
    }

    # 仅临时根下一层、叶名符合 ncm2-win-verify- 前缀的专用隔离目录允许。
    $leaf = [System.IO.Path]::GetFileName($norm)
    if (-not $leaf.StartsWith('ncm2-win-verify-', [System.StringComparison]::OrdinalIgnoreCase)) {
        return @{ Ok = $false; Reason = "拒绝临时根下普通目录: $norm（叶名须以 ncm2-win-verify- 开头）" }
    }

    return @{ Ok = $true; Reason = '允许' }
}

# 生成稳定根身份标识（新建隔离根时生成一次，复用时沿用）。
function New-RootId {
    return 'root-' + (New-Guid).ToString('N')
}

function Write-VerifyMarker {
    param([string]$WorkRoot, [string]$RootId, [string]$RunId, [string]$BaselineSha, [string[]]$ExpectedDirs)
    if (-not (Test-Path -LiteralPath $WorkRoot)) { New-Item -ItemType Directory -Path $WorkRoot -Force | Out-Null }
    $marker = [ordered]@{
        tool          = 'ncm2-win-verify'
        root_id       = $RootId
        run_id        = $RunId
        work_root     = $WorkRoot
        baseline_sha  = $BaselineSha
        created_at    = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')
        last_run_at   = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')
        expected_dirs = $ExpectedDirs
    }
    $markerPath = Join-Path $WorkRoot '.ncm2-verify-marker'
    $marker | ConvertTo-Json -Depth 4 | Out-File -FilePath $markerPath -Encoding UTF8
}

# 复用既有隔离根：仅刷新最近轮次 RunId 与时间戳，不改动 root_id / 路径 / 基线 / 结构。
function Update-VerifyMarkerRun {
    param([string]$WorkRoot, [string]$RunId)
    $marker = Read-VerifyMarker -WorkRoot $WorkRoot
    if ($null -eq $marker) { return $false }
    $marker.run_id = $RunId
    $marker.last_run_at = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')
    $marker | ConvertTo-Json -Depth 4 | Out-File -FilePath (Join-Path $WorkRoot '.ncm2-verify-marker') -Encoding UTF8
    return $true
}

function Read-VerifyMarker {
    param([string]$WorkRoot)
    $markerPath = Join-Path $WorkRoot '.ncm2-verify-marker'
    if (-not (Test-Path -LiteralPath $markerPath)) { return $null }
    try { return (Get-Content -LiteralPath $markerPath -Raw | ConvertFrom-Json) } catch { return $null }
}

function Test-RootIdentity {
    # 核验隔离根身份：root_id / 路径 / 基线 / 目录结构；不比对 run_id（复用允许跨轮）。
    param([string]$WorkRoot, [string]$RootId, [string]$BaselineSha, [string[]]$ExpectedDirs)

    $marker = Read-VerifyMarker -WorkRoot $WorkRoot
    if ($null -eq $marker) { return @{ Ok = $false; Reason = '缺少专用标记文件'; Marker = $null } }

    if ([string]::IsNullOrWhiteSpace([string]$marker.root_id)) {
        return @{ Ok = $false; Reason = '标记缺少 root_id（旧格式，拒绝复用，不自动迁移）'; Marker = $marker }
    }
    if ([string]$marker.root_id -ne $RootId) {
        return @{ Ok = $false; Reason = "根身份不一致: 标记=$($marker.root_id)，当前=$RootId"; Marker = $marker }
    }

    $markerRoot = Get-NormPath $marker.work_root
    $normRoot = Get-NormPath $WorkRoot
    if ($markerRoot -ne $normRoot) {
        return @{ Ok = $false; Reason = "标记路径不一致: 标记=$markerRoot，当前=$normRoot"; Marker = $marker }
    }
    if ([string]$marker.baseline_sha -ne $BaselineSha) {
        return @{ Ok = $false; Reason = "标记基线不一致: 标记=$($marker.baseline_sha)，当前=$BaselineSha"; Marker = $marker }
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
    return @{ Ok = $true; Reason = '根身份一致'; Marker = $marker }
}

function Test-ReparseEntry {
    param($Entry, [scriptblock]$AttrReader, [scriptblock]$LinkTypeReader)
    # 返回 @{ IsLink=[bool]; LinkType=[string]; Reason=[string] }
    # $AttrReader / $LinkTypeReader 为可选测试钩子（签名: param($Entry) 返回属性值）；
    # 生产路径不传，默认读取成员属性，行为不变。
    $isReparse = $false
    try {
        $attr = if ($null -ne $AttrReader) { & $AttrReader $Entry } else { $Entry.Attributes }
        $isReparse = (($attr -band [System.IO.FileAttributes]::ReparsePoint) -ne 0)
    } catch {
        return @{ IsLink = $true; LinkType = '<unknown>'; Reason = "无法读取属性: $($_.Exception.Message)" }
    }
    $linkType = ''
    try {
        $linkType = if ($null -ne $LinkTypeReader) { [string](& $LinkTypeReader $Entry) } else { [string]$Entry.LinkType }
    } catch {
        # 链接类型属性无法读取：身份不确定，按 fail-closed 阻断，不跟随、不判为普通目录。
        return @{ IsLink = $true; LinkType = '<unknown>'; Reason = "无法读取链接类型: $($_.Exception.Message)" }
    }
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

function Test-AncestorPathPresence {
    # 对单一路径做四态身份判定，避免把“不存在”与“不可访问 / 判断异常”混为一谈直接放行。
    # 返回 @{ State='Present'|'Missing'|'Inaccessible'|'Indeterminate'; Item=$item; Reason=[string] }
    # 分类口径：只有 ItemNotFoundException（确认不存在）才进入 Missing；
    # UnauthorizedAccessException、IOException、DirectoryNotFoundException、
    # 其他读取/访问异常，以及 Get-Item 未返回对象，全部归为不可访问 / 身份不确定并阻断。
    # $ItemLookup 为可选测试钩子（签名: param([string]$Path) 返回条目或抛异常）；
    # 生产路径不传，默认走 Get-Item，行为不变。
    param([string]$Path, [scriptblock]$ItemLookup)
    $item = $null
    try {
        if ($null -ne $ItemLookup) {
            $item = & $ItemLookup $Path
        } else {
            $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
        }
    } catch {
        $ex = $_.Exception
        if ($null -ne $ex -and ($ex -is [System.Management.Automation.ItemNotFoundException])) {
            return @{ State = 'Missing'; Item = $null; Reason = '确认不存在' }
        }
        $exType = if ($null -ne $ex) { $ex.GetType().FullName } else { '<unknown>' }
        $exMsg  = if ($null -ne $ex) { $ex.Message } else { '<unknown>' }
        return @{ State = 'Inaccessible'; Item = $null; Reason = "访问被拒绝或无法读取: $exType :: $exMsg" }
    }
    if ($null -eq $item) {
        return @{ State = 'Indeterminate'; Item = $null; Reason = 'Get-Item 未返回对象且未抛错，路径身份不可确认' }
    }
    return @{ State = 'Present'; Item = $item; Reason = '' }
}

function Test-AncestorPathLinks {
    # 在任何隔离根写操作（创建目录 / 写标记）之前调用：检查磁盘根到 WorkRoot 的
    # 完整现存父级路径链，以及 TEMP/TMP 本身及其父级链，是否存在 Junction /
    # SymbolicLink / 其他 ReparsePoint。
    # 路径身份四态：Present（存在且可读）/ Missing（确认不存在）/ Inaccessible（拒绝或不可读）/
    # Indeterminate（身份不可确认）。后两者一律 fail-closed；Missing 仅允许出现在待创建的
    # 叶子段，已存在祖先之后不得再出现缺失层级（避免遮蔽上层链接检查）。
    # 不跟随链接目标。本检查与后续创建之间仍存在 TOCTOU 窗口，只能缩小、不能消除。
    # $ItemLookup 为可选测试钩子，透传给 Test-AncestorPathPresence；生产路径不传。
    param([string]$WorkRoot, [scriptblock]$ItemLookup)

    $starts = New-Object System.Collections.Generic.List[string]
    if (-not [string]::IsNullOrWhiteSpace($WorkRoot)) { $starts.Add((Get-NormPath $WorkRoot)) }
    foreach ($v in @($env:TEMP, $env:TMP)) {
        if (-not [string]::IsNullOrWhiteSpace($v)) { $starts.Add((Get-NormPath $v)) }
    }

    $links = @()
    $visited = New-Object System.Collections.Generic.List[string]

    foreach ($s in $starts) {
        $cur = $s
        $seenPresent = $false
        while (-not [string]::IsNullOrWhiteSpace($cur)) {
            $already = $false
            foreach ($c in $visited) {
                if ([string]::Equals($c, $cur, [System.StringComparison]::OrdinalIgnoreCase)) { $already = $true; break }
            }
            if ($already) { break }

            $presence = Test-AncestorPathPresence -Path $cur -ItemLookup $ItemLookup
            switch ($presence.State) {
                'Present' {
                    $visited.Add($cur)
                    $seenPresent = $true
                    $probe = Test-ReparseEntry -Entry $presence.Item
                    if ($probe.IsLink) {
                        $links += [pscustomobject]@{ Path = $cur; LinkType = $probe.LinkType; Stage = 'ancestor' }
                    }
                }
                'Missing' {
                    if ($seenPresent) {
                        return @{ Ok = $false; Links = $links; Reason = "祖先链中间出现不存在目录: $cur（已存在祖先之后不得再出现缺失层级，避免遮蔽上层已存在祖先的链接检查）" }
                    }
                    # 待创建叶子段：确认不存在，不计入已核验集合，继续上溯检查其上层祖先。
                }
                'Inaccessible' {
                    return @{ Ok = $false; Links = $links; Reason = "祖先路径访问被拒绝或不可读: $cur :: $($presence.Reason)" }
                }
                default {
                    return @{ Ok = $false; Links = $links; Reason = "祖先路径身份无法确认: $cur :: $($presence.Reason)" }
                }
            }

            $root = [System.IO.Path]::GetPathRoot($cur)
            if ($cur -eq $root) { break }
            $parent = Split-Path -Parent $cur
            if ([string]::IsNullOrWhiteSpace($parent)) { break }
            $cur = $parent
        }
    }

    if ($links.Count -gt 0) {
        return @{ Ok = $false; Links = $links; Reason = "祖先路径链发现 $($links.Count) 个链接/重解析点，拒绝隔离根: $($links[0].Path)（LinkType=$($links[0].LinkType)）" }
    }
    return @{ Ok = $true; Links = @(); Reason = '祖先路径链无链接/重解析点' }
}

function Test-IsolatedChildDir {
    # 校验候选隔离子目录严格位于 WorkRoot 内部，且现存条目 / 祖先链无重解析点、身份可读。
    # 与 Test-AncestorPathLinks / Test-AncestorPathPresence / Test-ReparseEntry 复用同一套
    # 身份四态与重解析判定，不另造弱化版。
    # 身份四态：Missing=待创建叶子段（创建前校验允许）；Present=普通目录且非链接；
    # Inaccessible / Indeterminate 一律 fail-closed 拒绝。不跟随链接目标。
    # 可选测试钩子透传公共判定函数；生产路径不传，行为不变。
    param(
        [string]$WorkRoot,
        [string]$Child,
        [scriptblock]$ItemLookup,
        [scriptblock]$AttrReader,
        [scriptblock]$LinkTypeReader
    )

    # 1. WorkRoot 规范化与空值 fail-closed。
    $wr = ''
    try { $wr = Get-NormPath $WorkRoot } catch {
        return @{ Ok = $false; Reason = "WorkRoot 规范化失败: $($_.Exception.Message)"; State = 'Indeterminate'; Links = @() }
    }
    if ([string]::IsNullOrWhiteSpace($wr)) {
        return @{ Ok = $false; Reason = 'WorkRoot 路径为空'; State = 'Indeterminate'; Links = @() }
    }

    # 2. 子目录规范化与空值 fail-closed。
    $ch = ''
    try { $ch = Get-NormPath $Child } catch {
        return @{ Ok = $false; Reason = "子目录规范化失败: $($_.Exception.Message)"; State = 'Indeterminate'; Links = @() }
    }
    if ([string]::IsNullOrWhiteSpace($ch)) {
        return @{ Ok = $false; Reason = '子目录路径为空'; State = 'Indeterminate'; Links = @() }
    }

    # 3. 严格内部：等于 WorkRoot 拒绝；段边界前缀仅作层级语法，身份 / 链接由下面条目与祖先链判定。
    if ([string]::Equals($ch, $wr, [System.StringComparison]::OrdinalIgnoreCase)) {
        return @{ Ok = $false; Reason = "子目录等于隔离根本身: $ch"; State = 'Present'; Links = @() }
    }
    $prefix = $wr + [System.IO.Path]::DirectorySeparatorChar
    if (-not $ch.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        return @{ Ok = $false; Reason = "子目录越出隔离根: $ch（父级 $wr）"; State = 'Present'; Links = @() }
    }

    # 4. 祖先链（磁盘根到子目录现存链）重解析点 / 身份四态检查，复用公共祖先链实现。
    $anc = Test-AncestorPathLinks -WorkRoot $ch -ItemLookup $ItemLookup
    if (-not $anc.Ok) {
        return @{ Ok = $false; Reason = "祖先链校验: $($anc.Reason)"; State = 'Indeterminate'; Links = $anc.Links }
    }

    # 5. 叶子条目身份四态：Missing 待创建放行；Present 必须普通目录非链接；其余 fail-closed。
    $presence = Test-AncestorPathPresence -Path $ch -ItemLookup $ItemLookup
    switch ($presence.State) {
        'Missing' {
            return @{ Ok = $true; Reason = '待创建叶子目录，祖先链无链接'; State = 'Missing'; Links = @() }
        }
        'Present' {
            $probe = Test-ReparseEntry -Entry $presence.Item -AttrReader $AttrReader -LinkTypeReader $LinkTypeReader
            if ($probe.IsLink) {
                return @{ Ok = $false; Reason = "隔离子目录为链接/$($probe.LinkType): $ch"; State = 'Present';
                         Links = @([pscustomobject]@{ Path = $ch; LinkType = $probe.LinkType }) }
            }
            if (-not $presence.Item.PSIsContainer) {
                return @{ Ok = $false; Reason = "隔离子目录不是目录: $ch"; State = 'Present'; Links = @() }
            }
            return @{ Ok = $true; Reason = '隔离子目录存在且为普通目录'; State = 'Present'; Links = @() }
        }
        'Inaccessible' {
            return @{ Ok = $false; Reason = "隔离子目录不可访问: $($presence.Reason)"; State = 'Inaccessible'; Links = @() }
        }
        default {
            return @{ Ok = $false; Reason = "隔离子目录身份不可确认: $($presence.Reason)"; State = 'Indeterminate'; Links = @() }
        }
    }
}

function Read-RoundResults {
    # 收集本轮 results 目录内的分组 JSON（排除 summary/cleanup 汇总文件）。
    # 只读传入目录本身，不向上或跨目录读取其他轮次结果。
    # 完整性校验：
    #   目录层：目录不存在 / 不是目录 / 无法读取 / 无法枚举，一律 Ok=false 并记入 Errors（不静默吞异常）；
    #   文件层：逐文件核对 run_id 与本轮 RunId 一致、必要字段齐全；JSON 损坏 / 缺 run_id /
    #           run_id 不匹配 / 字段缺失记入 Errors，不静默丢弃；
    #   状态层：status 仅允许 passed/failed/blocked；exit_code 必须为整数类型且落在安全 int 范围；
    #           状态与退出码严格不重叠：passed=0；failed=正整数(>0)；blocked=-1；
    #           未知状态/类型非法/越界/矛盾记入错误；越界先判范围再收窄，不因转换异常中断汇总；
    #           合法的 failed/blocked 结果保留在 Results，只阻断整体通过，不当作损坏丢弃；
    #   分组层：-ExpectedGroups 为本轮实际已执行分组清单；每个已执行分组必须有且只有一份有效结果；
    #           缺失结果、同组重复、清单外未知分组均阻断；未执行分组不在清单内，不要求结果文件。
    # 返回 @{ Ok=[bool]; Results=[object[]]; Errors=[string[]];
    #         MissingGroups=[string[]]; DuplicateGroups=[string[]]; UnknownGroups=[string[]];
    #         HasFailedOrBlocked=[bool] }。
    param([string]$ResultDir, [string]$RunId, [string[]]$ExpectedGroups)

    $results   = @()
    $errors    = @()
    $missing   = @()
    $duplicate = @()
    $unknown   = @()

    $exclude  = @('summary.json', 'cleanup.json')
    $required = @('run_id', 'group', 'status', 'exit_code', 'log')
    $validStatus = @('passed', 'failed', 'blocked')

    function New-Result($ok) {
        $hasFailedOrBlocked = $false
        foreach ($r in $results) {
            if ($validStatus -contains [string]$r.status -and [string]$r.status -ne 'passed') {
                $hasFailedOrBlocked = $true
            }
        }
        return @{ Ok = $ok; Results = $results; Errors = $errors;
                  MissingGroups = $missing; DuplicateGroups = $duplicate; UnknownGroups = $unknown;
                  HasFailedOrBlocked = $hasFailedOrBlocked }
    }

    # 1. 目录不存在：阻断，不视为空目录通过。
    if (-not (Test-Path -LiteralPath $ResultDir)) {
        $errors += "结果目录不存在: $ResultDir"
        return New-Result $false
    }

    # 2. 目录可读取性与类型核对（异常不吞）。
    $dirItem = $null
    try {
        $dirItem = Get-Item -LiteralPath $ResultDir -Force -ErrorAction Stop
    } catch {
        $errors += "结果目录无法读取: $ResultDir :: $($_.Exception.Message)"
        return New-Result $false
    }
    if (-not $dirItem.PSIsContainer) {
        $errors += "结果路径不是目录: $ResultDir"
        return New-Result $false
    }

    # 3. 枚举目录（不用 SilentlyContinue；枚举失败记入错误并阻断）。
    $files = @()
    try {
        $files = @(Get-ChildItem -LiteralPath $ResultDir -Filter '*.json' -ErrorAction Stop |
            Where-Object { $exclude -notcontains $_.Name })
    } catch {
        $errors += "结果目录无法枚举: $ResultDir :: $($_.Exception.Message)"
        return New-Result $false
    }
    # 4. 逐文件解析 + run_id / 必要字段校验。
    foreach ($file in $files) {
        $obj = $null
        try {
            $obj = Get-Content -LiteralPath $file.FullName -Raw | ConvertFrom-Json
        } catch {
            $errors += "JSON 解析失败: $($file.Name) :: $($_.Exception.Message)"
            continue
        }

        $fileErrors = @()
        $fileRunId = [string]$obj.run_id
        if ([string]::IsNullOrWhiteSpace($fileRunId)) {
            $fileErrors += '缺少 run_id 字段'
        } elseif ($fileRunId -ne [string]$RunId) {
            $fileErrors += "run_id 不匹配: 文件=$fileRunId，本轮=$RunId"
        }

        foreach ($req in $required) {
            $val = $obj.$req
            if ($null -eq $val -or [string]::IsNullOrWhiteSpace([string]$val)) {
                $fileErrors += "缺少必要字段: $req"
            }
        }

        # 状态枚举与退出码类型/范围/一致性校验（字段缺失时已记错误，不再做类型/一致性判定）。
        $status = [string]$obj.status
        $codeInt = $null
        $codeIsInt = $false
        if ($fileErrors.Count -eq 0) {
            if ($validStatus -notcontains $status) {
                $fileErrors += "未知 status: $status（允许: $($validStatus -join '/')）"
            }

            $codeRaw = $obj.exit_code
            $intMin = [int]::MinValue
            $intMax = [int]::MaxValue
            if ($codeRaw -is [int]) {
                $codeInt = [int]$codeRaw
                $codeIsInt = $true
            } elseif ($codeRaw -is [long] -or $codeRaw -is [int64]) {
                # 先判安全整数范围再收窄到 int，避免类型转换 OverflowException 中断汇总。
                if ($codeRaw -ge $intMin -and $codeRaw -le $intMax) {
                    $codeInt = [int]$codeRaw
                    $codeIsInt = $true
                } else {
                    $fileErrors += "exit_code 超出安全整数范围: $codeRaw（允许范围 $intMin..$intMax）"
                }
            } else {
                $typeName = if ($null -eq $codeRaw) { '<null>' } else { $codeRaw.GetType().Name }
                $fileErrors += "exit_code 类型非法: 必须为整数，实测类型=$typeName，值=$codeRaw"
            }

            if ($codeIsInt) {
                switch ($status) {
                    'passed'  { if ($codeInt -ne 0) { $fileErrors += "status=passed 但退出码非零: $codeInt" } }
                    'failed'  { if ($codeInt -le 0) { $fileErrors += "status=failed 退出码必须为正整数(>0)，实测 $codeInt" } }
                    'blocked' { if ($codeInt -ne -1) { $fileErrors += "status=blocked 退出码必须为 -1，实测 $codeInt" } }
                }
            }
        }

        if ($fileErrors.Count -gt 0) {
            $errors += "$($file.Name): " + ($fileErrors -join '；')
            continue
        }
        $results += $obj
    }

    # 5. 分组完整性核对。
    $expected = @{}
    if ($ExpectedGroups) {
        foreach ($g in $ExpectedGroups) { if (-not [string]::IsNullOrWhiteSpace($g)) { $expected[$g] = $true } }
    }

    $byGroup = @{}
    foreach ($r in $results) {
        $g = [string]$r.group
        if (-not $byGroup.ContainsKey($g)) { $byGroup[$g] = @() }
        $byGroup[$g] += $r
    }

    foreach ($g in $expected.Keys) {
        if (-not $byGroup.ContainsKey($g) -or $byGroup[$g].Count -eq 0) { $missing += $g }
    }
    foreach ($g in $byGroup.Keys) {
        if ($byGroup[$g].Count -gt 1) { $duplicate += $g }
        if (-not $expected.ContainsKey($g)) { $unknown += $g }
    }
    foreach ($g in $missing)   { $errors += "缺少已执行分组结果: $g" }
    foreach ($g in $duplicate) { $errors += "分组结果重复: $g（$($byGroup[$g].Count) 份）" }
    foreach ($g in $unknown)   { $errors += "未知分组结果（不在本轮已执行清单）: $g" }

    # 6. 空目录：本轮已有已执行分组但无任何有效结果，阻断（未执行分组不要求结果）。
    if ($results.Count -eq 0 -and $expected.Count -gt 0) {
        $errors += "结果目录为空，缺少本轮 $($expected.Count) 个已执行分组结果"
    }

    return New-Result ($errors.Count -eq 0)
}

function Get-NotRunGroups {
    # 依据本轮已执行分组集合推导未执行分组；不读取旧轮次结果。
    param($Executed, [string[]]$AllNames, [bool]$FullSuiteRan)
    $not = @()
    foreach ($n in $AllNames) {
        if (-not $Executed.Contains($n)) { $not += $n }
    }
    if (-not $FullSuiteRan) { $not += 'G5_full_suite' }
    return $not
}

function Remove-VerifyWorkRootSafe {
    # 现场处置编排（**不执行自动递归删除**）。
    # 返回 @{ Ok=[bool]; Action=[string]; Reason=[string]; Cleaned=[bool]; Retained=[bool] }
    # Action：absent=根不存在；rejected=fail-closed 拒绝（保留现场）；
    #         retained=校验通过但保留现场待人工处理；failed=处置异常（保留现场）。
    # 因无法保证不跟随 ReparsePoint 删除外部目标，本轮不产出 cleaned 动作。
    param(
        [string]$WorkRoot,
        [string]$RootId,
        [string]$BaselineSha,
        [string]$SourceProjRoot,
        [string[]]$ExpectedDirs
    )

    $norm = Get-NormPath $WorkRoot
    if ([string]::IsNullOrWhiteSpace($norm)) {
        return @{ Ok = $false; Action = 'rejected'; Reason = '路径为空'; Cleaned = $false; Retained = $true }
    }
    if (-not (Test-Path -LiteralPath $norm)) {
        return @{ Ok = $true; Action = 'absent'; Reason = '隔离根不存在，无需处理'; Cleaned = $false; Retained = $false }
    }

    # 1. 根自身链接类型检查。
    try {
        $rootItem = Get-Item -LiteralPath $norm -Force
        $rootProbe = Test-ReparseEntry -Entry $rootItem
        if ($rootProbe.IsLink) {
            return @{ Ok = $false; Action = 'rejected'; Reason = "根为链接/$($rootProbe.LinkType)，拒绝处置: $norm"; Cleaned = $false; Retained = $true }
        }
    } catch {
        return @{ Ok = $false; Action = 'rejected'; Reason = "无法读取根属性: $($_.Exception.Message)"; Cleaned = $false; Retained = $true }
    }

    # 2. 安全根校验（禁根目录/用户目录/工程目录/非专用目录）。
    $guard = Test-AllowedWorkRoot -FullPath $norm -SourceProjRoot $SourceProjRoot
    if (-not $guard.Ok) {
        return @{ Ok = $false; Action = 'rejected'; Reason = $guard.Reason; Cleaned = $false; Retained = $true }
    }

    # 3. 根身份与结构核验（RootId / 路径 / 基线 / 结构；不比对 run_id）。
    $markerCheck = Test-RootIdentity -WorkRoot $norm -RootId $RootId -BaselineSha $BaselineSha -ExpectedDirs $ExpectedDirs
    if (-not $markerCheck.Ok) {
        return @{ Ok = $false; Action = 'rejected'; Reason = $markerCheck.Reason; Cleaned = $false; Retained = $true }
    }

    # 4. 后代链接递归扫描（不跟随）。
    $scan = Find-ReparseLinks -Root $norm
    if (-not $scan.Ok) {
        return @{ Ok = $false; Action = 'rejected'; Reason = $scan.Reason; Cleaned = $false; Retained = $true }
    }

    # 5. 处置前复核：重读标记身份/路径/基线/结构，并对全部后代再做一次完整链接扫描。
    #    两次扫描只能缩小 TOCTOU 窗口，不能完全消除竞态；任一变化、链接、属性未知
    #    或异常即 fail-closed 拒绝，保留现场交人工处理。
    try {
        $reMarker = Read-VerifyMarker -WorkRoot $norm
        if ($null -eq $reMarker) {
            return @{ Ok = $false; Action = 'rejected'; Reason = '处置前复核标记已丢失'; Cleaned = $false; Retained = $true }
        }
        if ([string]$reMarker.root_id -ne $RootId) {
            return @{ Ok = $false; Action = 'rejected'; Reason = '处置前复核 root_id 已变更'; Cleaned = $false; Retained = $true }
        }
        if ((Get-NormPath $reMarker.work_root) -ne $norm) {
            return @{ Ok = $false; Action = 'rejected'; Reason = '处置前复核路径已变更'; Cleaned = $false; Retained = $true }
        }
        if ([string]$reMarker.baseline_sha -ne $BaselineSha) {
            return @{ Ok = $false; Action = 'rejected'; Reason = '处置前复核基线已变更'; Cleaned = $false; Retained = $true }
        }
        if ($null -ne $ExpectedDirs) {
            foreach ($d in $ExpectedDirs) {
                $child = Join-Path $norm $d
                if (-not (Test-Path -LiteralPath $child) -or -not (Test-Path -LiteralPath $child -PathType Container)) {
                    return @{ Ok = $false; Action = 'rejected'; Reason = "处置前复核结构变化: $d"; Cleaned = $false; Retained = $true }
                }
            }
        }
        $reScan = Find-ReparseLinks -Root $norm
        if (-not $reScan.Ok) {
            return @{ Ok = $false; Action = 'rejected'; Reason = "处置前复核发现链接/不可判定: " + $reScan.Reason; Cleaned = $false; Retained = $true }
        }
    } catch {
        return @{ Ok = $false; Action = 'failed'; Reason = "处置前复核异常: $($_.Exception.Message)；保留现场，交人工处理"; Cleaned = $false; Retained = $true }
    }

    # 6. 不做自动递归删除：校验通过也保留隔离根与日志，提示用户手动处理。
    return @{
        Ok      = $true
        Action  = 'retained'
        Reason  = '校验通过；按安全策略保留现场，隔离根与日志需用户手动处理: ' + $norm
        Cleaned = $false
        Retained = $true
    }
}
