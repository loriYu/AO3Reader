# 第一版隔离试用 · 交付说明（R-merge1 Windows 实机验收与可分发构建）

> 基线 HEAD：`a77d0d1243e06ba01d3a081be19b55afcbecccf7`（R-merge1 发布准备链，独立复核已通过）。
> 本说明整理当前已通过复核的隔离试用主线，供用户实际启动与操作；不重开已通过的 D8、S-1、S-2、C2-C5、B1 档 2，不改变总体实施蓝图 V1.0 顺序。
> 本版本是**隔离试用版**，不是生产正式版，不构成对 NCM1 的替代。

## 1. 交付物与启动入口

### 1.1 产物形态

| 产物 | 位置 / 入口 | 说明 |
|---|---|---|
| Windows 绿色版（onedir 分发包） | `dist/NCM2-Trial/NCM2-Trial.exe`（PyInstaller 6.22.3 打包） | 解压后双击 exe 即进入隔离试用形态；无需预装 Python / Qt |
| 源码入口（Windows / Linux / macOS） | `main.py --trial` | `--trial` 路由到隔离试用装配；`create_application`/`main` 与事件循环分离 |
| 试用装配 | `src/ncm2/ui/trial_app.py:build_trial_application()` | 独立 SQLite + 独立试用根目录，装配导入 / 列表 / 详情 / 编辑 / 待整理 / 预览 / 归档历史 / 广告清洗 / 本地打开 |
| Linux/macOS 启动脚本 | `scripts/run_trial.sh` | 首次运行建 `.venv-trial` 虚拟环境、装依赖、`python main.py --trial` |
| Windows 启动脚本 | `scripts/run_trial.ps1` | 同口径 PowerShell 脚本；已在 Win11 实机实测（见 §5） |
| 打包入口与规格 | `packaging/trial_launcher.py`、`packaging/ncm2_trial.spec` | 固定装配隔离试用链；排除未使用的 Qt WebEngine 与非运行期第三方包 |

### 1.2 产物形态声明

- Windows 绿色版为 **PyInstaller onedir 目录包**（非 onefile、非安装程序 / MSI / DMG）；`NCM2-Trial.exe` 与 `_internal/` 必须同目录整体解压，不可单独挪动 exe。
- 仓库源码目录**不是**安装包；`scripts/run_trial.*` 是源码启动引导。
- 打包入口固定走 `run_trial([])`，不经过生产形态路由，不读取 `NCM2_RUNTIME_MODE`；产物默认进入隔离试用模式，不会自动进入生产模式。
- 分发包内不携带任何正式数据库、正式资料、凭据或云端配置（实测扫描见 §5.4）。

## 2. 干净环境安装与启动

### 2.1 环境要求

**绿色版（推荐）**

- Windows 10 / 11 64 位桌面会话；无需预装 Python 或 Qt 运行时（运行时随包内 `_internal/` 分发）。

**源码启动**

- Python 3.12–3.13（Linux 基线实测 3.12.11；Windows 实测 3.13.18）；依赖见 `requirements.txt`：SQLAlchemy ≥ 2.0、PySide6 ≥ 6.7、cryptography ≥ 42。
- 桌面图形环境（PySide6/Qt）；Linux 需可加载 Qt 平台插件，Windows 需桌面会话。

### 2.2 Windows 绿色版启动

1. 解压分发包到任意可写目录（路径建议不含非法字符；解压后保留 `NCM2-Trial/` 顶层目录）。
2. 双击 `NCM2-Trial.exe`。
3. 首次启动自动创建试用根目录 `%USERPROFILE%\data_ncm2_trial\` 及 `Library/ Archive/ Temp/ Database/ logs/`；库文件 `Database/ncm2_trial.db`。
4. 可选覆盖试用根目录：先在系统环境变量或启动终端中设置 `NCM2_TRIAL_DATA_DIR=D:\ncm2_trial`，再启动。

### 2.3 Linux / macOS 源码启动

```bash
cd ncm2/
./scripts/run_trial.sh
# 可选：PYTHON=/usr/bin/python3 NCM2_TRIAL_DATA_DIR=/path/to/trial ./scripts/run_trial.sh
```

### 2.4 Windows 源码启动（脚本）

```powershell
cd ncm2\
.\scripts\run_trial.ps1
# 可选：$env:NCM2_TRIAL_DATA_DIR = "D:\ncm2_trial"
# 可选：$env:NCM2_TRIAL_PYTHON = "C:\path\to\python.exe"
```

### 2.5 首次启动、目录初始化与重启

- 首次启动自动创建试用根目录及 `Library/ Archive/ Temp/ Database/ logs/`；库文件为 `Database/ncm2_trial.db`（试用库名固定，不指向生产库 `ncm2.db`）。
- 试用根目录默认 `~/data_ncm2_trial`，可用 `NCM2_TRIAL_DATA_DIR` 覆盖；**试用形态只读该变量，不读 `NCM2_DATA_DIR`**，且与生产根目录规范化后必须不相交，重叠 / 越界 / 软链解析后相交即 fail-closed 拒绝。
- 正常退出：关闭窗口，脚本 `finally` 停调度器、关上下文；再次启动按同一隔离目录重建上下文，库记录与资料状态保留。
- 试用形态**默认不播种样例数据**；本版本未提供试用内一键播种入口（`--seed` 仅生产装配链使用，不进入试用形态）。

### 2.6 导入源文件位置约束

- 试用导入的源文件 / 文件夹必须位于试用 `Library` 目录内（路径守卫收窄来源根）；软链一律拒绝；越界、忽略项（`__MACOSX`、`.git`、`.DS_Store` 等）不受理。
- 支持格式：TXT、ZIP、文件夹递归枚举；RAR / 7z / tar / gz / bz2 / xz 仍标 unsupported。

### 2.7 重新打包（可复现，构建期）

在源码工程根目录的 `.venv-trial` 内：

```powershell
.venv-trial\Scripts\python.exe -m pip install pyinstaller
.venv-trial\Scripts\pyinstaller.exe --noconfirm --clean --distpath ..\dist --workpath ..\build packaging\ncm2_trial.spec
```

## 3. 已通过功能清单（试用实际可见）

| # | 能力 | 试用入口 / 实现 | 证据测试（隔离 tmp_path，offscreen） |
|---|---|---|---|
| 1 | 首次启动 / 隔离目录初始化 / 正常退出 / 重启重读 | `trial_app.py`、`config.py:load_paths(RUNTIME_TRIAL)`、`validate_trial_paths` | `test_config_trial_isolation.py`、`test_ui_trial_import_loop.py`（隔离守卫 / 隐私脱敏 / 生产 fail-closed） |
| 2 | TXT / ZIP / 文件夹导入 | `library/ingest/service.py`、`handler.py`；任务中心导入任务 | `test_ui_trial_import_loop.py::test_trial_txt_import_edit_restart_loop`、`::test_trial_zip_and_folder_import`、`test_ingest_pipeline.py`、`test_ingest_archive.py` |
| 3 | 资料列表搜索 / 完结 / 来源 / 区间筛选、排序、统计条、列宽列序持久化 | `ui/pages/library_page.py`、`reader.py:LibraryReader` | `test_ui_library_d82.py`、`test_library_reader_d82.py` |
| 4 | 资料详情只读汇总 | `ui/pages/detail_page.py`、`PreviewService` | `test_detail_preview_ui.py` |
| 5 | 元数据编辑保存（标题 / 作者 / 完结 / 标签 / 简介 / 分级）+ 重启持久化 | `library/writer.py`、编辑对话框、`M5b` 执行入口 | `test_ui_meta_edit_loop.py`、`test_writer_metadata_edit_loop.py`、`test_ui_trial_import_loop.py::test_trial_txt_import_edit_restart_loop`、`test_ui_import_meta_edit_loop.py` |
| 6 | 待整理确认、完结状态回写、候选 same/different 决议、免查重对 | `library/pending_service.py`、`ui/pages/pending_page.py` | `test_pending_service.py`、`test_ui_pending.py`、`test_pending_completion_grouping_b1.py`、`test_ui_pending_completion_e2e_b1.py`（真实 `build_trial_application` 导入→确认贯通） |
| 7 | 正文当前版本只读预览（TXT 首尾样例，不落库不动文件） | `library/preview_service.py` | `test_preview_service.py`、`test_ui_preview_consistency.py`、`test_detail_preview_ui.py` |
| 8 | 详情页版本历史 / 归档副本只读 | `reader.py:HistoryReader`、`archive_probe.py`；详情页历史 / 归档区块 | `test_ui_c2_history.py`、`test_history_reader_c2.py`、`test_ui_archive_d85.py` |
| 9 | 广告诊断留痕、差异预览、drop/keep/edit 裁决、受控清洗、备份恢复 | `library/ad_clean_service.py`、`ui/pages/ad_clean_page.py` | `test_c2c5_ad_clean_service.py`、`test_c2c5_r3_ui_loop.py`（含 `test_trial_real_clean_and_restore_via_build_trial`：真实导入→清洗→恢复，断言磁盘字节、库行 SHA256/size 一致） |
| 10 | 本地当前版本文件 / 所在目录定位打开 | 详情页「打开原文档 / 打开所在目录」，`QDesktopServices.openUrl` 返回值校验，失败脱敏 | `test_detail_preview_ui.py`（S-1 三例：正常 / 返回 False / 抛异常） |
| 11 | 隐私模式脱敏、审计 / 准入拒绝 fail-closed | `presentation.py`、`PolicyGate`、`ProtectedOperationEntry` | `test_d6_d_privacy_leak_closure.py`、`test_ui_c2_r2_privacy.py`、`test_policy_gate.py`、`test_d6_entry_audit_gate.py`、`test_c2c5_r3_ui_loop.py::test_unavailable_admission_blocks_write` |

试用导航实际可见页签：资料、导入、待整理、规则诊断、内置规则、广告清洗、任务中心、操作记录。

## 4. 已知限制与安全边界

### 4.1 未迁移 / 后置（不在本版打通）

- **生产写入放行（挂账① / UV-10）**：生产统一上下文提供者与新入库对象授权快照模型未定型；生产写路径继续 fail-closed，试用内存豁免不外泄到生产。
- **真实云端链路**：E1–E4 为隔离 Mock 演练；真实远端连通、凭据、上传-回读-核验-补缺未验证；缤纷 S3 继续暂停。
- **独立归档页 / 归档写回**：试用形态只装配详情页内版本历史与归档副本只读；独立「归档」页与归档批量任务属生产装配链，试用未接入。
- **标签恢复**：R1–R4 服务层 / 预览 UI / 受控回填撤销就位，真实归档 ZIP / 备份库 / 台账 CSV 尚未注入；试用未挂标签恢复页。
- **规则词库运营界面、规则导入导出、误判反馈回流**：不在本版闭环。
- **检索性能 / 百万级 FTS**、设置与外观配置页、定时后台任务、跨进程 / 跨机器并发、旧版遗留名云端改名（A24）均后置。
- 未支持格式：RAR、7z、tar、gz、bz2、xz；归档包内条目解包打开、云端副本下载打开分支后置。

### 4.2 隔离与安全口径（本版必须保持）

- 试用独立 SQLite、独立 Library / Archive / Temp 根；不连接 NCM1 正式数据库，不接触正式资料目录，不连接真实云端。
- 不解除生产授权挂账①；生产默认 fail-closed 行为不变；试用闸门仅作用于本形态独立库 / 独立目录，不替代执行层当场核验。
- 所有受控写回经 M5b 执行入口与审计留痕；不确定 / 拒绝 / 不可用状态保守拒绝，不自动重放副作用。

### 4.3 平台状态

- **Linux 隔离试用**：offscreen 全量回归通过（§5.1）。
- **Windows / NTFS**：本基线已在 Win11 实机完成启动脚本验收、打包产物冒烟与全量回归（§5.2）；14 项既有遗留如实记录于 §5.3，均为平台缺口或 fail-closed 设计，**未判通过**。
- **未覆盖分支（如实标注）**：
  - pip 安装失败注入分支：脚本内有 `$LASTEXITCODE` 显式检查，但本轮未在 Windows 实测失败注入；
  - GUI 窗口人工点击式正常退出：本轮以 offscreen 探针 + 后台进程停止代替；优雅关闭生命周期由既有 Linux E2E 覆盖，Windows 桌面会话内人工点击退出尚未逐环节截图验收。

## 5. 测试结果与 Windows 实测

### 5.1 Linux 基线（offscreen，tmp_path 隔离）

- 环境：Python 3.12.11 / pytest 9.2.0 / SQLAlchemy 2.1.9 / PySide6 6.12.1 / cryptography 51.0.1。
- 发布级冒烟：首次装配 → 关闭 → 同目录重建重启，8 页签就位，`ncm2_trial.db` 落地，目录齐全，重启后库可重读。
- 发布功能子集：**247 passed**（85.33s）；全量：**1822 passed, 2 skipped, 0 failed**（464.89s）。

### 5.2 Windows 实机实测环境与结果

实测环境（Win11 实机）：

| 项 | 值 |
|---|---|
| 操作系统 | Windows 11 专业版 build 22000（NT 10.0.22000.0 SP0） |
| PowerShell | 7.6.4 |
| venv Python | 3.13.18（独立基础解释器；未使用 PATH 内置沙箱 Python） |
| PySide6 | 6.12.1 |
| SQLAlchemy | 2.1.10 |
| cryptography | 51.0.1 |
| pytest | 9.2.0 |
| PyInstaller | 6.22.3（hooks-contrib 2026.11） |

启动脚本验收（`run_trial.ps1`）：venv 创建 → 依赖安装 → 导入校验 → 试用进程启动 → 退出 → 再次启动，全流程跑通；错误解释器路径退出码 2、消息正确；试用库与目录独立；生产库 `F:\NCM\data_ncm2\Database\ncm2.db` 最后修改时间保持 2026-12-19 13:15:32，本轮未被触碰。

打包产物冒烟：

- onedir 目录包：**238 个文件，134.0 MB**；`NCM2-Trial.exe` 6,721,104 字节，SHA-256 `84bc08f1babf59ae12ca2bfe677f41b723089b89b588db5a02e0daf86549f676`。
- 首次启动：试用根目录创建 `Library/ Archive/ Temp/ Database/logs/` 与 `Database/ncm2_trial.db`，库内 29 张表；二次启动重读同一库（667,648 字节），进程存活正常，停止后无残留进程。
- 产物扫描：无 WebEngine 组件；无 `.db / .sqlite / .ini / .env / 凭据 / 云端配置` 随包（仅 cryptography 第三方 SBOM 元数据）。

Windows 回归（offscreen，tmp_path 隔离）：

| 套件 | 结果 | 耗时 |
|---|---|---|
| 待整理 confirm_books 定向 | 23 passed | — |
| 发布功能子集 | **245 passed, 2 failed** | 64.78s |
| 全量 | **14 failed, 1807 passed, 3 skipped, 107 warnings** | 376.16s |

### 5.3 Windows 14 项遗留逐项记录（不得虚报通过）

**A. 软链非提权 WinError 1314（8 项）**：普通用户态 `os.symlink` 被拒（`OSError: [WinError 1314] 客户端没有所需的特权`），属环境权限缺口，非本轮代码回归。

| # | 用例 |
|---|---|
| 1 | `tests/test_config_trial_isolation.py::test_symlink_overlap_rejected` |
| 2 | `tests/test_config_trial_isolation.py::test_validate_symlink_escape_rejected` |
| 3 | `tests/test_config_trial_isolation.py::test_injected_symlink_to_config_root_allowed` |
| 4 | `tests/test_config_trial_isolation.py::test_injected_symlink_to_other_root_rejected` |
| 5 | `tests/test_d7_f5_backup_restore_rollback.py::test_restore_rejects_symlink_escape` |
| 6 | `tests/test_ingest_pipeline.py::test_symlink_file_to_outside_root_rejected` |
| 7 | `tests/test_ingest_pipeline.py::test_symlink_dir_to_outside_not_recursed` |
| 8 | `tests/test_ui_trial_import_loop.py::test_trial_isolation_guards` |

**B. 审计 journal 目录项同步 fail-closed（5 项）**：`audit_service.py:_fsync_dir_windows` 按设计在普通用户态 Windows 抛 `OSError`（无可证明的目录项持久化机制），journal 媒介判 `unavailable`，`persisted=False`；这是 fail-closed 口径，不是代码回归。

| # | 用例 |
|---|---|
| 9 | `tests/test_d6_audit_service.py::test_db_failure_journal_ok_is_equivalent_pre_audit` |
| 10 | `tests/test_d6_audit_service.py::test_two_dimensions_separated_success_not_downgraded_on_audit_failure` |
| 11 | `tests/test_d6_audit_service.py::test_journal_append_only_keeps_prior_snapshot_after_update` |
| 12 | `tests/test_d6_audit_service.py::test_journal_recovers_prior_intent_after_corrupted_tail` |
| 13 | `tests/test_d6_audit_service.py::test_mark_started_falls_back_to_journal_when_db_unavailable` |

**C. QUrl 归一化（1 项）**：Windows 下 `file:///C:/...` 与测试期望的 `file://C:\...\` 表示不一致。

| # | 用例 |
|---|---|
| 14 | `tests/test_detail_preview_ui.py::test_open_source_file_and_dir_opens_local` |

3 skipped：POSIX 目录 fd 用例（win32 跳过）、软链环境不可用跳过、NCM1 固定 SHA 快照未随包分发。

### 5.4 分发包隔离性核验

- 产物内无正式库 / 正式资料 / 凭据 / 云端配置文件；试用根目录由应用层在首次运行时于用户可写目录创建。
- 打包入口固定 `run_trial([])`，不读 `NCM2_RUNTIME_MODE`；不存在从环境变量或包内配置自动进入生产形态的分支。

## 6. 固定 SHA / 提交链 / 产物校验

- 基线：`a77d0d1243e06ba01d3a081be19b55afcbecccf7`（父 `cd9fea9452a40d12610e0d67624d37c24837f7f1`）。
- 本轮打包入口 / 规格 / 文档回填提交：`ccd3a354b0be04bed1c2bcdcd3d68a395943d430`（父 `a77d0d1`）；指纹回填 / 核验记录链最终 HEAD `638281ee24c995ec9b16e6cd65ae33255279f4d1`；HEAD 与 origin/main 一致。
- 分发包：`NCM2-Trial-win64-ccd3a35.zip`（onedir 目录包，239 文件 / 压缩包 243 条目），**59,327,081 字节**，SHA-256 `11fb8f786cbf828b81cda5f8069999725ce498f4d42c48e279365bd240fbda07`。
- 包内 `NCM2-Trial.exe`：**6,721,104 字节**，SHA-256 `84bc08f1babf59ae12ca2bfe677f41b723089b89b588db5a02e0daf86549f676`；解压后独立启动冒烟通过（§5.2）。
- 提交链：`26fab4e3` → `4e0c06c`（confirm_books 分流）→ `5f1608d`（R-merge1 盘点）→ `3a4c162` → `47beaef` → `5e79d3b` → `cd9fea9` → `a77d0d1`（ps1 加固）→ `ccd3a35`（打包入口 / 规格）→ `be60fe6` → `1b15cc0` → `638281e`（指纹回填 / 核验记录链）。

## 7. 边界与停手

- 本任务不做正式生产合并放行，不执行真实云端或正式资料操作；不把隔离试用版宣布为正式替代 NCM1。
- 不连接正式数据库 / 正式资料目录 / 真实云端；缤纷 S3 继续暂停；不解除生产授权挂账①；生产默认 fail-closed 行为不变。
- 完成后停手，等待 ChatGPT 独立复核；不自行启动下一轮功能施工，不启用广告 C2/C3/C4/D11。
