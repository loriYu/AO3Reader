# 云端批量迁移完成通知：后台等 cloud_batch_move.py 结束，然后弹窗提醒。
# 只读进度 CSV，不改数据库、不动迁移进程。
$ErrorActionPreference = 'SilentlyContinue'

$ProgressCsv = 'F:\NCM\data\Database\云端批量迁移进度-20261129-162738.csv'
$PlanCsv     = 'F:\NCM\data\Database\云端批量迁移计划-20261129-162702.csv'
$StateFile   = 'F:\NCM\data\Database\云端批量迁移通知状态.txt'
$LogFile     = 'F:\NCM\data\Database\云端批量迁移通知.log'

function Write-Log([string]$msg) {
    $line = '[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg
    Add-Content -LiteralPath $LogFile -Value $line -Encoding UTF8
}

function Show-Notice([string]$title, [string]$message) {
    # WScript.Popup 在桌面会话里是真正的置顶弹窗，不依赖 BurntToast。
    try { [System.Media.SystemSounds]::Exclamation.Play() } catch {}
    try {
        $shell = New-Object -ComObject WScript.Shell
        $null = $shell.Popup($message, 0, $title, 64)
    } catch {
        Add-Type -AssemblyName System.Windows.Forms
        $null = [System.Windows.Forms.MessageBox]::Show($message, $title,
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Information)
    }
}

if (Test-Path -LiteralPath $StateFile) {
    # 已经通知过就不要重复弹。
    exit 0
}

$total = 1076
if (Test-Path -LiteralPath $PlanCsv) {
    $total = @(Import-Csv -LiteralPath $PlanCsv).Count
}

Write-Log "开始监视：目标 $total 本"

while ($true) {
    $count = 0
    if (Test-Path -LiteralPath $ProgressCsv) {
        $count = @(Import-Csv -LiteralPath $ProgressCsv).Count
    }
    $procs = @(Get-CimInstance Win32_Process |
        Where-Object { $_.CommandLine -match 'cloud_batch_move\.py' })
    $running = $procs.Count -gt 0

    Write-Log "进度 $count/$total，迁移进程 $(if ($running) { '运行中' } else { '已结束' })"

    if (-not $running) {
        $bad = 0
        if (Test-Path -LiteralPath $ProgressCsv) {
            $rows = @(Import-Csv -LiteralPath $ProgressCsv)
            $bad = @($rows | Where-Object { $_.结果 -and $_.结果 -notlike '*成功*' }).Count
        }

        if ($count -ge $total) {
            $title = '云端批量迁移完成'
            $message = "云端 1,076 本批量迁移已完成。`n`n进度：$count/$total`n失败：$bad 条`n`n现在可以启动 NovelCloudManager 了。"
        } else {
            $title = '云端批量迁移已停止'
            $message = "迁移进程已结束，但没有跑到目标数量。`n`n进度：$count/$total`n失败：$bad 条`n`n请查看进度 CSV，确认是否有中断或失败项。"
        }
        Set-Content -LiteralPath $StateFile -Value $message -Encoding UTF8
        Write-Log "通知：$title（$count/$total，失败 $bad）"
        Show-Notice $title $message
        exit 0
    }

    Start-Sleep -Seconds 20
}
