# Windows 隔离验证 · 实测结果回传说明

> 完成本机隔离验证后，按本说明把结果回传给独立复核（ChatGPT）。回传的是**本轮实际产出**，不得补造、不得只贴截图。

## 一、需要回传的内容

在本轮隔离根 `%TEMP%\ncm2-win-verify-<RunId>\` 下，整体保留并打包：

| 目录/文件 | 内容 | 是否必传 |
|---|---|---|
| `logs\<RunId>\environment.txt` | 系统、PowerShell、git/python 版本、基线 SHA、RootId、RunId、WorkRoot、检出 HEAD、工作区 porcelain 输出 | 必传 |
| `logs\<RunId>\*.log` | 各分组 pytest 命令、开始/结束时间、退出码、完整输出（`--tb=long` 堆栈） | 必传 |
| `logs\<RunId>\venv-packages.txt` | 隔离 venv 内已安装依赖清单 | 必传 |
| `results\<RunId>\summary.json` | 本轮汇总：RunId、基线/HEAD、`overall_passed`、执行/未执行分组、完整性错误、处置状态 | 必传 |
| `results\<RunId>\summary.txt` | 人读汇总：各组 status/exit/passed/failed/skipped/errors、未执行分组、完整性错误、处置状态 | 必传 |
| `results\<RunId>\*.json` | 各分组结果记录（run_id、group、status、exit_code、计数、起止时间、日志路径） | 必传 |
| `results\<RunId>\cleanup.json` | 现场处置状态（action/reason/cleaned/retained） | 必传 |
| 其他轮次目录 | **不要回传**；汇总只读本轮，旧轮次结果不混入本轮 | — |

## 二、打包步骤（PowerShell）

1. 确认本轮 RunId（见 `environment.txt` 或汇总输出中的 `RunId`）。
2. 在隔离根上一级目录打包本轮 `logs` 与 `results`。示例（把 `<RunId>` 替换为实际值）：

```powershell
$runId = '<RunId>'
$root = Join-Path $env:TEMP ("ncm2-win-verify-{0}" -f $runId)
$out  = Join-Path $env:USERPROFILE ("ncm2-win-verify-{0}-result.zip" -f $runId)
Compress-Archive -Path (Join-Path $root 'logs'), (Join-Path $root 'results') -DestinationPath $out -Force
```

3. 记录打包文件路径、大小；解压后应能看到 `logs\<RunId>\` 与 `results\<RunId>\` 完整结构。

## 三、随包文字信息（在复核对话中写明）

- 操作系统版本、PowerShell 版本、Git 版本、Python 版本（与 `environment.txt` 一致）。
- 固定代码基线 SHA：`1be266b65994f04c499dcf83f216d40d58144ac5`；检出 HEAD 是否与基线一致。
- 本轮 `overall_passed` 取值；若为 false，列出所有 `failed`/`blocked` 分组及结果完整性错误。
- 哪些分组未执行（`not_run_groups`）及原因（中断/首个失败即停/未跑全量）。
- 处置状态 `cleanup.json` 的 action 与 reason。
- 本机遇到的任何异常、链接类型、报错原文与发生时间。

## 四、回传要求

- 同时提供打包 zip 与关键文本（`summary.txt`、`environment.txt`）；若复核无法读取压缩包内文件，另附可读取的 Markdown/纯文本版本。
- 不得只上传截图代替日志和结果 JSON。
- 不得上传未提交的临时脚本、本机正式书库文件或任何凭据。
- 回传前核对：附件与本轮隔离目录内文件一致；不要把不同轮次的文件混进同一个包。

## 五、结果判读口径（避免误解）

- `overall_passed=true` 仅表示本轮隔离脚本在本机未发现失败/阻断/完整性异常；**仍需独立复核**，不代表 G0 通过、不代表 NCM 2.0 可正式启用。
- 任一 `failed`/`blocked`、结果完整性错误、未执行关键分组，都应如实标注，不得描述为通过。
- 若本机有 SKIP 项（如 Junction 行为无法在本机构造），如实说明，不记为通过。
