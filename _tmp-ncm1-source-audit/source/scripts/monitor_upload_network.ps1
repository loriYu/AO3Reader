$ErrorActionPreference = "SilentlyContinue"
$out = "F:\NCM\data\UploadReady\网页补传测试_网络监控.csv"
$statusFile = "F:\NCM\data\UploadReady\上传监控状态.txt"
"时间,发送MB每秒,发送Mbps,桌面完成数" | Set-Content -LiteralPath $out -Encoding UTF8
$last = (Get-NetAdapterStatistics -Name "WLAN").SentBytes
$lastTime = Get-Date
for ($i = 0; $i -lt 720; $i++) {
    Start-Sleep -Seconds 5
    $nowStat = Get-NetAdapterStatistics -Name "WLAN"
    $now = Get-Date
    $elapsed = ($now - $lastTime).TotalSeconds
    if ($elapsed -le 0) { $elapsed = 5 }
    $delta = $nowStat.SentBytes - $last
    $mbs = $delta / $elapsed / 1e6
    $mbps = $mbs * 8
    $done = ""
    $status = Get-Content -LiteralPath $statusFile -Encoding UTF8
    if ($status -match "已完成\s+(\d+)") { $done = $matches[1] }
    "{0:yyyy-MM-dd HH:mm:ss},{1:N3},{2:N2},{3}" -f $now, $mbs, $mbps, $done | Add-Content -LiteralPath $out -Encoding UTF8
    $last = $nowStat.SentBytes
    $lastTime = $now
}
