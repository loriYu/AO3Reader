# 第一版隔离试用 · 交付说明（R-merge1 发布准备）

> 基线 HEAD：`5f1608d65f6cc28df94a3c84598a26ad9ce0f960`（独立复核已通过）。
> 本说明整理当前已通过复核的隔离试用主线，供用户实际启动与操作；不重开已通过的 D8、S-1、S-2、C2-C5、B1 档 2，不改变总体实施蓝图 V1.0 顺序。
> 本版本是**隔离试用版**，不是生产正式版，不构成对 NCM1 的替代。

## 1. 交付物与启动入口

### 1.1 当前可启动产物

| 产物 | 位置 | 说明 |
|---|---|---|
| 源码入口 | `main.py` | `--trial` 路由到隔离试用装配；`create_application`/`main` 与事件循环分离 |
| 试用装配 | `src/ncm2/ui/trial_app.py:build_trial_application()` | 独立 SQLite + 独立试用根目录，装配导入 / 列表 / 详情 / 编辑 / 待整理 / 预览 / 归档历史 / 广告清洗 / 本地打开 |
| Linux/macOS 启动脚本 | `scripts/run_trial.sh` | 首次运行建 `.venv-trial` 虚拟环境、装依赖、`python main.py --trial` |
| Windows 启动脚本 | `scripts/run_trial.ps1` | 同口径 PowerShell 脚本；**本轮未在 Windows 实测**（见 §4） |

### 1.2 产物形态声明

- 当前交付为**源码启动形态**，仓库内**尚无打包安装包 / 可执行二进制 / 安装程序**；`scripts/run_trial.*` 是源码启动引导，不是已完成的安装包。
- 未提供 DMG / MSI / exe / 绿色版压缩包；打包与版本发布属后续发布专题，本轮不虚构安装产物。

## 2. 干净环境安装与启动

### 2.1 环境要求

- Python 3.12（开发机实测 3.12.11）；依赖见 `requirements.txt`：SQLAlchemy ≥ 2.0、PySide6 ≥ 6.7、cryptography ≥ 42。
- 桌面图形环境（PySide6/Qt）；Linux 需可加载 Qt 平台插件，Windows 需桌面会话。

### 2.2 Linux / macOS

```bash
cd ncm2/
./scripts/run_trial.sh
```

可选覆盖：

```bash
PYTHON=/usr/bin/python3 NCM2_TRIAL_DATA_DIR=/path/to/trial ./scripts/run_trial.sh
```

### 2.3 Windows（脚本未实测）

```powershell
cd ncm2\
.\scripts\run_trial.ps1
# 可选：$env:NCM2_TRIAL_DATA_DIR = "D:\ncm2_trial"
```

### 2.4 首次启动、目录初始化与重启

- 首次启动自动创建试用根目录及 `Library/ Archive/ Temp/ Database/ logs/`；库文件为 `Database/ncm2_trial.db`（试用库名固定，不指向生产库 `ncm2.db`）。
- 试用根目录默认 `~/data_ncm2_trial`，可用 `NCM2_TRIAL_DATA_DIR` 覆盖；**试用形态只读该变量，不读 `NCM2_DATA_DIR`**，且与生产根目录规范化后必须不相交，重叠 / 越界 / 软链解析后相交即 fail-closed 拒绝。
- 正常退出：关闭窗口，脚本 `finally` 停调度器、关上下文；再次启动按同一隔离目录重建上下文，库记录与资料状态保留。
- 试用形态**默认不播种样例数据**；本版本未提供试用内一键播种入口（`--seed` 仅生产装配链使用，不进入试用形态）。

### 2.5 导入源文件位置约束

- 试用导入的源文件 / 文件夹必须位于试用 `Library` 目录内（路径守卫收窄来源根）；软链一律拒绝；越界、忽略项（`__MACOSX`、`.git`、`.DS_Store` 等）不受理。
- 支持格式：TXT、ZIP、文件夹递归枚举；RAR / 7z / tar / gz / bz2 / xz 仍标 unsupported。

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

- Linux 隔离试用：本基线 offscreen 全量回归通过（§5）。
- **Windows / NTFS：本轮未运行**；既有 14 项历史遗留（软链非提权 8、审计 journal 5、QUrl 归一化 1）未复测；Windows 脚本仅为引导草稿，不得视为 Windows 平台验收通过。

## 5. 测试结果

- 环境：Python 3.12.11 / pytest 9.2.0 / SQLAlchemy 2.1.9 / PySide6 6.12.1 / cryptography 51.0.1，offscreen，tmp_path 隔离。
- 发布级冒烟（干净临时试用目录，首次装配 → 关闭 → 同目录重建重启）：导航 8 页签（资料 / 导入 / 待整理 / 规则诊断 / 内置规则 / 广告清洗 / 任务中心 / 操作记录）就位，`ncm2_trial.db` 落地，目录初始化齐全，重启后库可重读。
- 发布功能子集：**247 passed**（85.33s）；全量：**1822 passed, 2 skipped, 0 failed**（464.89s）。明细见 `stage2d-impl_R-merge1_测试记录.txt`。

## 6. 固定 SHA / 提交链 / 产物校验

- 基线：`5f1608d65f6cc28df94a3c84598a26ad9ce0f960`（父 `4e0c06c05204864e540e662aba81778f8ade3363`）。
- 本轮交付提交：`3a4c162ed3ff0f14da9233251061638933398bf4`（父 `5f1608d`）；文档回填提交 `47beaef9531f6304e549b3451ddef4dbd6e27ea0`（父 `3a4c162`）。HEAD 与 origin/main 一致。
- 本轮改动文件字节数 / SHA256 / Raw HTTP 200 逐字节一致核验：见 `stage2d-impl_R-merge1_Raw指纹核验记录.md`。
- 提交链：`26fab4e` → `4e0c06c`（confirm_books 分流）→ `5f1608d`（R-merge1 盘点）→ `3a4c162`（本轮启动脚本与交付说明）→ `47beaef`（文档回填）。

## 7. 边界与停手

- 本任务不做正式生产合并放行，不执行真实云端或正式资料操作；不把隔离试用版宣布为正式替代 NCM1。
- 完成后停手，等待 ChatGPT 独立复核；不自行启动下一轮功能施工。
