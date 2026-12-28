#!/usr/bin/env bash
# NCM 2.0 隔离试用启动脚本（Linux / macOS）。
#
# 口径：
# - 仅装配隔离试用形态：独立 SQLite（ncm2_trial.db）+ 独立试用根目录；
# - 不连接 NCM1 正式数据库、不接触正式资料目录、不连接真实云端；
# - 生产默认 fail-closed 行为不变，本脚本不解除生产授权挂账①，不启用缤纷 S3。
#
# 用法（工程根目录 ncm2/ 下）：
#   ./scripts/run_trial.sh
# 可选：用环境变量覆盖 Python 解释器 / 试用根目录：
#   PYTHON=/usr/bin/python3 NCM2_TRIAL_DATA_DIR=/path/to/trial ./scripts/run_trial.sh
#
# 首次运行会在工程目录内创建 .venv-trial 虚拟环境并安装 requirements.txt。
# 本脚本是源码启动入口，不是已打包安装包。

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$HERE"

PY="${PYTHON:-python3}"
VENV_DIR=".venv-trial"

if [ ! -d "$VENV_DIR" ]; then
    echo "[trial] 创建隔离虚拟环境 $VENV_DIR ..."
    "$PY" -m venv "$VENV_DIR"
fi

# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"

echo "[trial] 安装 / 校验依赖 ..."
python -m pip install --upgrade pip >/dev/null
python -m pip install -r requirements.txt

echo "[trial] 启动隔离试用形态（--trial）..."
exec python main.py --trial
