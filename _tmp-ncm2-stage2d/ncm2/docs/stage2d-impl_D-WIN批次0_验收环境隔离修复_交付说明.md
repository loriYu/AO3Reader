# NCM2.0 D-WIN 批次 0 · 验收运行环境完整隔离修复 · 交付说明

> 本批**只修验收运行环境隔离（验收工具链脚本 + 静态检查），不改业务源码、不改测试、不处理 R1 定位的其余 27 failed / 6 errors**。固定业务基线仍为 `187313be4e2c7be64955b1cfcf20fa1ad0ad11e9`；本批改动只落在 `scripts/`，`src/`、`tests/` 未动。路径解析层探针在 Linux VM 验证；未运行完整业务 pytest，未连真实云端，未触碰 N1 正式库 / 既有隔离库 / 真实 trial 库。

## 1. 基线与环境

| 项 | 值 |
|---|---|
| 开工基线 HEAD | `e8944c8502a4defe58e27d793e0050851cf16d25`（本机 HEAD = origin/main，tracked 干净） |
| 固定业务基线 | `187313be4e2c7be64955b1cfcf20fa1ad0ad11e9`（对象存在，commit） |
| 本批功能提交 | `02089fad71776715ced3bc836faab5fffb102377`（main，已 push） |
| push 后 `origin/main` | `02089fad71776715ced3bc836faab5fffb102377`（本地 HEAD 与远端平齐，无未推送差异） |
| 远端仓库 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` |
| 工程内前缀 | `_tmp-ncm2-stage2d/ncm2/` |
| 验证环境 | Linux VM（Python 3.12.11）路径解析探针 + 文本/静态检查；无 pwsh，AST 解析与 PowerShell 行为回归在 VM 标注未完成，不冒充 Windows 实测 |

> 提交通道：本机 Windows 凭据对 fork 无写权限；经云主机 VM（gh 登录 `loriYu`，push=true）完成提交。blob 逐字节比对见 Raw 核验记录。

## 2. R1 复核确认的两个隔离缺口

| 缺口 | 触发链 | 后果（R1 观测） |
|---|---|---|
| 1. trial 根未隔离 | 验收脚本只设 `NCM2_DATA_DIR`，未设 `NCM2_TRIAL_DATA_DIR`；`test_ui_trial_import_loop.py:277` 装配链 `load_paths(RUNTIME_TRIAL)` 缺省回落 `~/data_ncm2_trial` | 真实 trial 库 `ncm2_trial.db` mtime 在验收窗口内被刷新（667648 B，11:17:09） |
| 2. DPAPI 密封块未隔离 | 脚本未设 `NCM2_SIGNING_DIR`；`WindowsCredentialStoreAdapter` 未注入目录时回落 `LOCALAPPDATA/NCM2`；直连构造 / 未传 `fallback_dir` 的装配读不到 `NCM2_SIGNING_DIR` | 真实用户目录 `%LOCALAPPDATA%\NCM2\ncm2_signing.bin` 被写（603 B，11:09:34） |

## 3. 写入路径 × 隔离机制清单

源码 / 测试盘点后，所有可能产生落盘的位置与本批隔离机制如下。

| # | 写入位置（隔离根内） | 触发来源 | 隔离机制（本批） |
|---|---|---|---|
| 1 | `<WorkRoot>/data/Database/ncm2.db` | 生产 `AppContext` / `attach_database` | 脚本注入 `NCM2_DATA_DIR=$DataDir`（既有，保留） |
| 2 | `<WorkRoot>/data/Library`、`Archive`、`Temp`、`logs` | 生产 paths 子目录 | 随生产根隔离 |
| 3 | `<WorkRoot>/data/ui_state.json`、`cloud_settings.json`、`UploadFailures/`、`ad_clean-backup/`、审计 journal（`paths.temp`） | `paths.root` / `paths.temp` 注入 | 随生产根隔离 |
| 4 | `<WorkRoot>/trial/Database/ncm2_trial.db` | trial `load_paths(RUNTIME_TRIAL)` → `attach_database` | 脚本注入 `NCM2_TRIAL_DATA_DIR=$TrialDir`；trial 根与生产根**同级平铺、不相交**（`_check_trial_disjoint` 拒绝父子嵌套） |
| 5 | `<WorkRoot>/trial/Library`、`Archive`、`Temp`、`logs` | trial paths 子目录 | 随 trial 根隔离 |
| 6 | `<WorkRoot>/signing/ncm2_signing.bin` | `app.py` 装配链经 `NCM2_SIGNING_DIR` 注入 `fallback_dir` | 脚本注入 `NCM2_SIGNING_DIR=$SigningDir` |
| 7 | `<WorkRoot>/appdata/NCM2/ncm2_signing.bin` | 后端未注入目录时回落 `LOCALAPPDATA/NCM2`（直连构造 / 无参 `attach_production_signing_store`） | 脚本把进程内 `LOCALAPPDATA` 重定向到 `$AppDataDir`，兜底回落路径仍在隔离根内 |
| 8 | 云端凭据 / 传输 | 不装配真实传输（`transports=None`）；凭据走库内 Vault | 脚本清除残留云端凭据环境变量；不连真实云端 |

**盘点后确认无其他用户目录写入入口**：源码未使用 `QSettings` / `APPDATA(Roaming)` / 桌面 / 文档位置；`lru_cache` 为进程内存态不落盘；`tempfile.mkstemp` 落守卫目录父目录；`QFileDialog` 为交互选择，offscreen 测试不产生默认落盘路径。源码唯一读取的用户目录环境变量是 `LOCALAPPDATA`（`signing.py`）。

## 4. 隔离目录布局（与生产根不相交）

```
<WorkRoot>/
├── repo/                 # 验收脚本 clone 的基线检出（既有）
├── .venv/                # 独立 venv（既有）
├── data/                 # 生产数据根（NCM2_DATA_DIR）
│   ├── Database/ncm2.db
│   ├── Library/ Archive/ Temp/ logs/
│   ├── ui_state.json  cloud_settings.json  UploadFailures/  ad_clean-backup/
├── trial/                # 试用根（NCM2_TRIAL_DATA_DIR，与 data 同级）
│   └── Database/ncm2_trial.db  Library/ Archive/ Temp/ logs/
├── signing/               # 签名状态目录（NCM2_SIGNING_DIR）
│   └── ncm2_signing.bin
├── appdata/              # 进程内 LOCALAPPDATA 重定向目标（兜底回落）
│   └── NCM2/ncm2_signing.bin
├── logs/<RunId>/
└── results/<RunId>/
```

- 试用根与生产根规范化后必须不相交；`config._check_trial_disjoint` 对相同 / 互为父子 / 软链解析重叠一律 `TrialPathConflictError` fail-closed。
- 三个隔离状态目录（trial / signing / appdata）在脚本内经 `Assert-PathUnderWorkRoot` 校验：规范化后必须位于 `$WorkRoot` 内，越界即退出码 6，不回退真实用户目录 / 生产根。

## 5. 探针验证结果（路径解析层，未开库、未触 DPAPI）

探针：`stage2d-impl_D-WIN批次0_隔离路径探针.py`（临时目录 `tempfile.mkdtemp`，系统临时区）。

| 断言 | 结果 |
|---|---|
| 生产根 / 生产库落在 `data/` 内 | PASS |
| 试用根 / 试用库落在 `trial/` 内 | PASS |
| 注入 `fallback_dir` 状态目录 = `signing/` | PASS |
| 无参后端回落状态目录 = `appdata/NCM2` | PASS |
| 试用根与生产根重叠 → `TrialPathConflictError` fail-closed | PASS |
| 解析路径不以真实 HOME / 真实 LOCALAPPDATA 为前缀 | PASS |
| 反证：不注入 `NCM2_TRIAL_DATA_DIR` 时缺省试用根回退 `~/data_ncm2_trial` | 记录在案（证明脚本必须显式注入，不能依赖缺省） |

## 6. 越界 fail-closed 与真实目录未触碰证据

- 越界校验：脚本新增 `Assert-PathUnderWorkRoot`，对 `$TrialDir` / `$SigningDir` / `$AppDataDir` 规范化后校验位于 `$WorkRoot` 下；任一为空、越界即 `exit 6`，不回退真实用户目录。
- 真实 trial 库 / 既有 `ncm2_signing.bin`：本批未打开、未复制、未覆盖、未删除；未执行任何 SQL / PRAGMA / checkpoint。两个外部文件仅沿用 R1 只读元信息记录（trial db 667648 B；密封块 603 B），未读取文件内容。
- N1 正式库 / 正式资料目录、既有隔离库 `F:\NCM\data_ncm2`、真实 trial 库、真实云端：均未访问、未修改；未使用真实凭据；未执行上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理。
- 业务安全策略未改；未跳过测试掩盖隔离问题；未清理之前失败现场。

## 7. 静态检查结果（VM 无 pwsh 口径）

- 文本 / 清单级检查：基线 SHA、分组覆盖、pytest 调用形式、危险动作、隔离变量、越界校验、结果隔离、工作区完整性、清理边界等新增断言全部 PASS。
- `py_compile` 通过；`scripts/` 两文件保持 LF 行尾，无行尾规范化 churn。
- AST 解析（三脚本）与 PowerShell 行为回归：VM 无 pwsh，标注未完成，**不冒充语法 / 实测通过**；需 Windows 本机复核。

## 8. 本批未处理项（边界）

- R1 定位的 27 failed + 6 errors（symlink 1314、NTFS 权限位、审计 journal、file URL、签名 Store DID NOT RAISE）不在本批范围，留待后续批次按独立复核结论处理。
- E3 / E4 未启动；生产写门禁未解除；DPAPI 后端 `IMPLEMENTED_LIVE_UNVERIFIED` 状态不变，未宣称实机验收通过。
