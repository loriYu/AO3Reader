<#
.SYNOPSIS
    NCM 2.0 隔离试用启动脚本（Windows）。

.DESCRIPTION
    仅装配隔离试用形态：独立 SQLite（ncm2_trial.db）+ 独立试用根目录；
    不连接 NCM1 正式数据库、不接触正式资料目录、不连接真实云端；
    生产默认 fail-closed 行为不变，不解除生产授权挂账①，不启用缤纷 S3。

    用法（在工程根目录 ncm2\ 下，PowerShell）：
        .\scripts\run_trial.ps1
    可选：覆盖试用根目录：
        $env:NCM2_TRIAL_DATA_DIR = "D:\ncm2_trial"; .\scripts\run_trial.ps1

    首次运行会创建 .venv-trial 虚拟环境并安装 requirements.txt。
    本脚本是源码启动入口，不是已打包安装包。

.NOTES
    本脚本本轮未在 Windows 环境实测；Windows / NTFS 既有 14 项历史遗留未复测，
    不得把 Linux 隔离试用结果视为 Windows 平台验收通过。
#>

$ErrorActionPreference = "Stop"

$Here = Split-Path $PSScriptRoot -Parent
Set-Location $Here

$VenvDir = ".venv-trial"
if (-not (Test-Path $VenvDir)) {
    Write-Host "[trial] 创建隔离虚拟环境 $VenvDir ..."
    python -m venv $VenvDir
}

$Activate = Join-Path $VenvDir "Scripts\Activate.ps1"
. $Activate

Write-Host "[trial] 安装 / 校验依赖 ..."
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

Write-Host "[trial] 启动隔离试用形态（--trial）..."
python main.py --trial
