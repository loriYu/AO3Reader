# 试用来源读取根放宽 + 导入错误四分类 · 交付说明（隔离试用形态）

> 基线 HEAD：`e64090debd1ba78e808a1adcedc1cb2cd89e764d`（= `origin/main`，独立复核已通过）。
> 施工口径：ChatGPT 复核拍板**方案 A（原位引用，只读访问用户明确选择的本机普通文件 / 文件夹）**；不采用方案 B（入库前归位复制进 Library）。
> 本说明只覆盖本批变更；不重开 D8、S-1、S-2、C2-C5、B1 档 2 等已通过批次，不改变总体实施蓝图 V1.0 顺序。本版本仍是**隔离试用版**，不是生产正式版。

## 1. 本批变更结论

### 1.1 来源读取放宽（方案 A）

- 隔离试用形态（`--trial`）下，用户可从 Downloads、桌面等本机**普通目录**直接选择 TXT、ZIP、文件夹作为**只读来源**，无需先复制进试用 Library。
- 来源路径**原位引用**：入库记录 `source_path` 仍存原始绝对路径；正文只读入内存算指纹，不把源文件复制 / 移动 / 删除 / 覆盖到试用根。
- 生产形态装配链、生产 ingest 守卫口径**保持现状**（默认 `strict`），本批未改生产 `app.py`。

### 1.2 读写守卫彻底分离

- **来源读取**（`wide`）：独立 `SourcePolicy` 复核；排除正式 / 生产目录、重解析点、UNC / 设备路径 / DOS 保留名、非法字符 / NUL。
- **写入 / 副作用目标**：解压产物、临时文件、SQLite、归档副本、日志等仍全部落在试用根内；既有 `PathGuard` 三试用根守卫、解压临时目录作用域、ZIP 条目安全、归档副本复制与回读哈希核验**未放宽**。
- 不允许来源路径成为写入目标；不允许把解压 / 归档 / 临时产物写到试用根外。

### 1.3 导入错误四分类（增量字段，兼容旧调用方）

`IngestItemResult` 增量新增 `reject_kind: str = ""`（成功条目留空）；`handler.py` 的 `asdict(it)` 自动透传到任务明细，**未改任务表结构**；既有状态常量、任务终态（ingested / duplicate / candidate / skipped / unsupported / unreliable / failed / archive）、总计数与历史统计口径**不变**。

| `reject_kind` | 含义 | 落点 |
|---|---|---|
| `path_blocked` | 路径边界 / 安全策略拒绝：越界、软链 / junction、目录穿越、UNC、设备路径、排除根（正式 / 生产目录）、条目级路径安全策略拒绝 | 守卫 / 来源策略 / 条目安全关键词 |
| `format_unsupported` | 不支持格式 / 后缀、RAR 等后端不可用、条目类型策略拒绝、不支持压缩算法 | 分类器后缀表、条目级策略拒绝 |
| `corrupt` | 文件截断、ZIP CRC 错误、实际数据损坏、不可恢复文本数据、整包不可读 / 截断中止 | ArchiveError / 条目 failed / EncodingError |
| `access_denied` | 权限不足、文件占用、读取失败、目录枚举失败、文件消失、临时目录清理失败 | OSError / 枚举失败 / 清理失败 |

> 安全路径策略拒绝**不**归入格式不支持；普通格式不支持**不**归入路径拒绝。编码低可信（`unreliable`）仍为独立待复核桶，不并入 `corrupt`。

## 2. 源码位置（基线 `e64090de`，相对 `_tmp-ncm2-stage2d/ncm2/`）

| 文件 | 改动 |
|---|---|
| `src/ncm2/config.py` | 新增公开常量 `PROD_DATA_ROOT`；`_DEFAULT_DATA_ROOT` 改为其别名；`LEGACY_DATA_ROOT` 既有不变 |
| `src/ncm2/core/path_guard.py` | 新增公开 `is_reparse_point(p)`，包装既有私有 `_is_reparse_point`（symlink + Win32 reparse 属性 0x400） |
| `src/ncm2/library/ingest/models.py` | 四个 `REJECT_*` 常量 + `REJECT_KINDS`；`IngestItemResult` 增量字段 `reject_kind` |
| `src/ncm2/library/ingest/source_policy.py`（新增） | `SourcePolicyError`、`SourceSnapshot`、`SourcePolicy`：`strict`（默认，行为同改造前）/ `wide`（排除根、重解析点、UNC / 设备名 / 保留名）；`resolve_source` / `resolve_read` / `snapshot` / `verify`（inode / mtime_ns / size / 重解析标记 TOCTOU 复核） |
| `src/ncm2/library/ingest/service.py` | 构造新增 `source_read_mode="strict"`、`excluded_roots`；`_safe_resolve` 返回三元组 `(resolved, reason, kind)`；快照在分类时捕获、读取前复核；四分类落点；目录枚举失败 / 读取 OSError / 损坏 / 条目 skipped 分流 |
| `src/ncm2/library/preview_service.py` | 可选 `read_policy`；`_resolve_path` 走 `resolve_read`，`SourcePolicyError` 归一化为 `PathGuardError`，下游只读失败不崩 |
| `src/ncm2/library/completion_scan_service.py` | 同上口径 |
| `src/ncm2/ui/trial_app.py` | 试用装配 `SourcePolicy("wide", excluded_roots=(LEGACY, PROD))`；`PreviewService` 注入 `read_policy`；`IngestService` 传 `source_read_mode="wide"` |
| `src/ncm2/ui/pages/import_page.py` | 结果对话框在既有 `state` 分组之上按 `reject_kind` 二级分组；未标注分类条目排末位、不插二级标题；不改状态机与计数 |

### 2.1 未改动的装配与门禁（保持原状）

- 生产装配 `src/ncm2/ui/app.py:134-139`：`IngestService` 未传 `source_read_mode`，走默认 `strict`；`CompletionScanService` 未传 `read_policy`。
- `PolicyGate`、`ProtectedOperationEntry`、审计服务、`validate_trial_paths` 根目录身份绑定、试用 / 生产不相交判定、handler 生产闸门（`grant_tasks` 非 None 即 `GrantTaskError`）、归档副本复制与回读哈希核验、ZIP 条目安全、幂等 / 查重 / 编码可信度门槛，均未削弱。

## 3. 来源安全复核口径（wide）

- **重解析点**：原始路径即软链 / junction 先拒绝不跟随；归一化后逐级分量扫描，任一为重解析点即拒绝；目录递归遇软链目录不递归。
- **UNC / 设备命名空间**：`\\server\share`、`//server/share`、`\\?\`、`\\.\` 拒绝。
- **DOS 保留设备名**：`CON / PRN / AUX / NUL / COM1-9 / LPT1-9`（去扩展名、大小写不敏感）逐分量拒绝。
- **排除根**：解析后落在 `LEGACY_DATA_ROOT`（`F:\NCM\data`）或 `PROD_DATA_ROOT`（`F:\NCM\data_ncm2`）内即 fail-closed，不读不写。
- **目录穿越**：`resolve(strict=False)` 归一化后比较；`../` 逃逸到排除目录即拒绝。
- **TOCTOU**：分类时记录 `inode / mtime_ns / size / nlink / 重解析标记` 快照；读取前 `verify`，inode / mtime_ns / size 不符或变重解析点即拒绝；导入期间来源被替换 / 修改不被无检查接受。
- **硬链接**：不构成写侧逃逸；记录 inode 即可，不允许经来源路径写回。
- **来源只读**：不移动、不删除、不覆盖、不修改源文件；源目录不作为解压目录或临时目录。
- **外部目录递归**：子项逐条过来源复核；忽略目录整棵剪枝；枚举失败单条留痕（`access_denied`）不中断整批。

## 4. 测试结果（Linux offscreen，tmp_path 隔离）

环境：Python 3.12.11 / pytest 9.2.0 / SQLAlchemy 2.1.9 / PySide6 6.12.1 / cryptography 51.0.1。

- 定向套件（`test_source_policy_wide.py` + `test_ingest_pipeline.py` + `test_preview_service.py` + `test_completion_scan_b1.py` + `test_ui_trial_import_loop.py`）：**64 passed**。
- 全量回归：**1833 passed, 2 skipped, 0 failed**（详见 `stage2d-impl_来源放宽与四分类_测试记录.txt`）。

### 4.1 本批新增 / 调整覆盖

- wide 外部 TXT / 文件夹 / ZIP 正常读取；UTF-8 / GBK(gb18030) / UTF-16 外部来源。
- 格式不支持：EPUB / RAR / 7z 归 `format_unsupported`。
- 路径拒绝：外部软链、排除根（生产目录内文件）、UNC 前缀、DOS 保留设备名（`CON.txt`）归 `path_blocked`。
- 损坏：坏 ZIP 字节、空文件归 `corrupt`；缺失路径归 `access_denied`。
- TOCTOU：快照后替换内容 / 快照后变重解析点，`verify` 拒绝。
- 写侧边界：导入后来源目录不产生新写入；临时产物全部落在试用 `Temp` 内。
- 既有 strict 口径断言全部保留：根外拒绝、软链逃逸拒绝、archive / temp 不作来源、编码三态、幂等等。

### 4.2 未覆盖 / 待 Windows 实机补做（如实标注）

- **Windows 真实打包版端到端验收**：当前环境仅 Linux vm 在线，Windows 实机设备本轮未挂载；本批未用 Linux offscreen 冒充 Windows 验收。待 Windows 设备在线后按 §5 验收标准补做：外部 Downloads / 桌面 TXT / ZIP / 文件夹实机导入、四分类界面分组、中文文件名 / 长路径、junction / UNC / 设备名拒绝、重启持久化。
- 权限拒绝（EACCES/EPERM）、文件占用（WinError 32/33）、文件消失、目录枚举失败在 Linux 以 `OSError` / 缺失路径路径覆盖；占用 / 锁定分支的 Windows 实机表现待复测。
- 不支持压缩算法、加密条目、嵌套归档、重复目标路径等条目级分流沿用既有归档提取器口径，本批未新增注入样本。

## 5. Windows 实机验收标准（待设备在线后执行，不得虚报）

1. `scripts/run_trial.ps1`：干净 venv 创建 → 依赖安装 → 启动 → 正常退出 → 再次启动；原生退出码显式检查，不依赖 `ErrorActionPreference`；失败不回退全局 Python、不触发生产装配。
2. `ncm2_trial.db`、Library / Archive / Temp 独立；生产库 `ncm2.db` mtime 不变；无正式资料目录读写；无真实云端连接。
3. 外部 Downloads / 桌面普通 TXT / ZIP / 文件夹可导入；中文文件名、中文目录名、长路径通过。
4. 拒绝项：junction / 软链目录、UNC、`\\?\` 前缀、DOS 设备名、正式根 / 生产根路径——明细落在「路径 / 访问被拒」，不混入格式类。
5. 四分类界面分组：非支持后缀 → 格式不支持；损坏 ZIP（CRC / 截断 / 中央目录不可读）→ 文件损坏；占用 / 缺失 → 权限不足；路径被拒 → 路径 / 访问被拒；reason 原文保留。
6. 回归贯通：资料列表、搜索筛选、详情、元数据编辑保存、待整理确认、正文预览、广告诊断清洗与恢复、本地文件打开、重启持久化。
7. 既有 Windows 14 项历史遗留（软链 WinError 1314 ×8、审计 journal 目录项 fail-closed ×5、QUrl 归一化 ×1；3 skipped）逐项照实记录，未判通过的不标通过；本轮不新增虚报。

## 6. 已知限制与安全边界

- **未迁移 / 后置**（不在本版打通）：生产写入放行（挂账① / UV-10）、真实云端链路（缤纷 S3 继续暂停）、独立归档页 / 归档写回、标签恢复真实来源装配、规则词库运营界面 / 导入导出 / 误判回流、百万级 FTS 性能、设置与外观配置页、定时后台任务、跨进程 / 跨机器并发。
- 未支持格式：RAR、7z、tar、gz、bz2、xz；归档包内条目解包打开、云端副本下载打开分支后置。
- 试用独立 SQLite、独立 Library / Archive / Temp；不连 NCM1 正式数据库、不接触正式资料目录、不连真实云端。
- 不解除生产授权挂账①；生产默认 fail-closed 行为不变；试用闸门仅作用于本形态独立库 / 独立目录，不替代执行层当场核验。
- 所有受控写回经既有执行入口与审计留痕；不确定 / 拒绝 / 不可用状态保守拒绝，不自动重放副作用。

## 7. 固定 SHA / 提交链 / 校验

- 基线：`e64090debd1ba78e808a1adcedc1cb2cd89e764d`（= `origin/main`）。
- 本批提交与指纹回填 / Raw HTTP 200 核验记录见 `stage2d-impl_来源放宽与四分类_Raw指纹核验记录.md`；提交链以该记录为准。

## 8. 边界与停手

- 本任务不做正式生产合并放行，不执行真实云端或正式资料操作；不把隔离试用版宣布为 NCM1 替代。
- 只使用隔离试用数据与测试文件；不清理、不覆盖用户现有试用数据；未连正式库 / 正式资料目录 / 真实云端。
- 完成后停手，等待 ChatGPT 独立复核；不自行启动下一轮功能施工，不启用广告 C2 / C3 / C4 / D11。
