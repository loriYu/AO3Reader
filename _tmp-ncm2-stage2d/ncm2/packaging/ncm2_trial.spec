# -*- mode: python ; coding: utf-8 -*-
"""NCM2.0 隔离试用版 Windows 打包规格（PyInstaller 6.x）。

- 入口固定 packaging/trial_launcher.py，装配隔离试用链，不进生产形态；
- SPECPATH 为规格文件所在目录（packaging/），ROOT 为其上一级仓库根；
- collect_submodules 兜底纳入 ncm2 全部模块；
- 排除未使用的 Qt WebEngine 与非运行期第三方包；
- 不携带任何正式数据库、正式资料、凭据或云端配置。
"""
import os

from PyInstaller.utils.hooks import collect_submodules

PKG_DIR = os.path.abspath(SPECPATH)
ROOT = os.path.dirname(PKG_DIR)
SRC = os.path.join(ROOT, "src")

hidden = collect_submodules("ncm2")

a = Analysis(
    [os.path.join(PKG_DIR, "trial_launcher.py")],
    pathex=[SRC],
    binaries=[],
    datas=[],
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineQuick",
        "rarfile",
        "zhconv",
        "pypinyin",
        "openpyxl",
        "pdfminer",
    ],
)

pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="NCM2-Trial",
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    name="NCM2-Trial",
)
