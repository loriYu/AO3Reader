<#
.SYNOPSIS
    NCM 2.0 隔离试用启动脚本（Windows）。

.DESCRIPTION
    仅装配隔离试用形态：独立 SQLite（ncm2_trial.db）+ 独立试用根目录；
    不连接 NCM1 正式数据库、不接触正式资料目录、不连接真实云端；
    生产默认 fail-closed 行为不变，不解除生产授权挂账①，不启用缤纷 S3。

    用法（在工程根目录 ncm2\ 下，PowerShell）：
        .\scripts\run_trial.ps1
    可选环境变量：
        NCM2_TRIAL_PYTHON  用于创建隔离 venv 的基础 Python 解释器路径（默认 PATH 上的 python）
        NCM2_TRIAL_DATA_DIR 试用根目录（应用层只读该变量，不读 NCM2_DATA_DIR）
        NCM2_TRIAL_SKIP_PIP 1 = 跳过 pip 安装（仅限已具备依赖的离线场景）；
                              跳过安装后仍强制做依赖导入校验，不代表已执行安装
        PIP_INDEX_URL       透传给 pip 的镜像源（pip 原生读取，本脚本不内置固定镜像）

    首次运行会创建 .venv-trial 虚拟环境并安装 requirements.txt。
    本脚本是源码启动入口，不是已打包安装包。

.NOTES
    退出码口径：
      0  试用进程正常退出；
      2  基础 Python 解释器不可用；
      3  venv 创建残缺；
      1  venv 创建 / pip 安装 / 依赖导入校验 / 试用进程任一阶段失败。
    任一原生命令非零退出码即 fail-closed 退出：不回退全局 Python 环境，
    不装配生产形态，不静默继续。原生命令退出码在 $LASTEXITCODE 上显式检查，
    不依赖 $ErrorActionPreference 代替退出码判定。
#>

$ErrorActionPreference = "Stop"

$Here = Split-Path $PSScriptRoot -Parent
Set-Location $Here

$VenvDir = ".venv-trial"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
$BasePython = if ($env:NCM2_TRIAL_PYTHON) { $env:NCM2_TRIAL_PYTHON } else { "python" }

function Stop-Trial {
    param([int]$ExitCode, [string]$Message)
    Write-Host "[trial] 失败: $Message" -ForegroundColor Red
    exit $ExitCode
}

function Check-NativeExit {
    param([string]$Step)
    if ($LASTEXITCODE -ne 0) {
        Stop-Trial -ExitCode 1 -Message ("原生命令『{0}』退出码 {1}；不回退全局 Python、不装配生产形态。" -f $Step, $LASTEXITCODE)
    }
}

# 1. 基础解释器可用性（路径形式按存在性判定，命令形式按 PATH 解析）。
if (Test-Path $BasePython) {
    $BasePython = (Resolve-Path $BasePython).Path
} elseif (-not (Get-Command $BasePython -ErrorAction SilentlyContinue)) {
    Stop-Trial -ExitCode 2 -Message ("未找到基础 Python: {0}；可设置 NCM2_TRIAL_PYTHON 指定解释器。" -f $BasePython)
}

# 2. 创建隔离 venv。目录存在但解释器缺失视为残缺，仅清理本工程内的 .venv-trial 后重建。
if (-not (Test-Path $VenvPy)) {
    if (Test-Path $VenvDir) {
        Remove-Item -Recurse -Force $VenvDir
    }
    Write-Host "[trial] 创建隔离虚拟环境 $VenvDir ..."
    & $BasePython -m venv $VenvDir
    Check-NativeExit -Step "python -m venv"
}

if (-not (Test-Path $VenvPy)) {
    Stop-Trial -ExitCode 3 -Message ("venv 解释器缺失: {0}" -f $VenvPy)
}

# 3. 依赖安装。直接使用 venv 内 python 绝对路径，不依赖 Activate.ps1 改写 PATH，避免泄漏到全局环境。
if ($env:NCM2_TRIAL_SKIP_PIP -eq "1") {
    Write-Warning "[trial] NCM2_TRIAL_SKIP_PIP=1：跳过 pip 安装（离线场景）；不代表已执行依赖安装。"
} else {
    Write-Host "[trial] 升级 pip ..."
    & $VenvPy -m pip install --upgrade pip
    Check-NativeExit -Step "pip install --upgrade pip"

    Write-Host "[trial] 安装 requirements.txt ..."
    & $VenvPy -m pip install -r requirements.txt
    Check-NativeExit -Step "pip install -r requirements.txt"
}

# 4. 依赖导入校验：在 venv 解释器内执行，失败即 fail-closed，不进入启动。
Write-Host "[trial] 校验依赖导入 ..."
& $VenvPy -c "import sqlalchemy, PySide6, cryptography; print('deps: sqlalchemy', sqlalchemy.__version__, '/ PySide6', PySide6.__version__, '/ cryptography', cryptography.__version__)"
Check-NativeExit -Step "依赖导入校验"

# 5. 隔离形态信号：--trial 是唯一入口；清除可能残留的运行模式变量，避免双重信号。
#    试用根只读 NCM2_TRIAL_DATA_DIR；本脚本不读取、不设置 NCM2_DATA_DIR。
Remove-Item Env:NCM2_RUNTIME_MODE -ErrorAction SilentlyContinue

# 6. 启动隔离试用形态。
Write-Host "[trial] 启动隔离试用形态（--trial）..."
& $VenvPy main.py --trial
Check-NativeExit -Step "main.py --trial"
