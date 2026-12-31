# NCM2.0 F-4a R3 Backup 根目录运行时边界收口 — 交付说明

> 复核基线：R2 功能提交 `e738a3df1770dbc3247bd31dc00b1d8a92866711`、R2 Raw 留证 `1bf81fef67dc9f152c99080b5acad80e74ece7e4`（第三轮独立复核 FAIL：Backup 根目录运行时边界缺口）。
> 本轮性质：**只补齐 Backup 根目录在备份写入与备份列表枚举路径上的运行时归属复核**；不重写快照备份/恢复/回滚机制，不改变审计语义与 STARTED 时序，不放宽 PathGuard / fail-closed / ONCE·max_uses=1，不改生产 `app.py`，不开新写入口，不连真实云端、不用真实凭据。
> 本轮不自行宣布 4a 通过；修复提交等待 ChatGPT 第四轮独立复核。

## 1. 复核指出的缺陷与修复对照

### 1.1 `_backup()` 缺少运行时根目录归属复核

**缺陷**：R2 的根归属复核只在构造期与 `_resolve_within`（恢复/登记/回滚等入口）执行；`_backup()` 在审计副作用、暂存提交、最终目录读取/删除/替换之前未重新复核根目录。服务对象存活期间，Backup 根目录若被替换为指向 `paths.root` 外部的符号链接，`backup()` 仍可能向外部落点提交备份。

**修复**（`src/ncm2/core/snapshot_backup.py`）：
- `_backup`（`L307`）在生成 `backup_id` 之后、`_begin_audit` 之前，先调用 `_ensure_root_within_paths_root()`（`L311`）；根被重定向出 `paths.root` 时在任何审计副作用、暂存目录创建、最终目录读取/删除/替换之前 fail-closed，不留半成品。
- 最终备份目录不再直接使用 `self._backup_root / backup_id`；改走统一安全路径解析函数 `_resolve_within`（`L356`），完成根归属复核 + 单组件校验 + `resolve` 归属复核。`backup_id` 为内部 `uuid.hex`，单组件校验通过。

### 1.2 `list_backups()` 缺少根目录归属复核

**缺陷**：`list_backups()` 在 `exists()`、`iterdir()`、读取 manifest 之前未复核根目录；根被重定向到外部时会把外部目录内容枚举为备份列表，且可能静默返回空列表。

**修复**（`list_backups`，`L656`）：方法开头先调用 `_ensure_root_within_paths_root()`（`L660`）；根目录异常时直接抛 `RestoreVerificationError` fail-closed，不走到 `exists/iterdir/manifest`，不得把外部目录内容当作备份返回。

### 1.3 全模块根目录引用逐一核对

逐一检查 `self._backup_root` / `self._release_root` 的全部直接使用位置：

| 位置 | 是否绕过运行时根校验 | 处置 |
|---|---|---|
| 构造函数赋值（`L282–283`） | 仅存路径，无访问 | 保留 |
| 构造期 `mkdir`（`L286–287`） | 位于构造期根复核（`L285`）之后 | 保留 |
| `_backup` 最终目录（`L356`） | R3 前直接拼接 | 改走 `_resolve_within` |
| `list_backups` 枚举（`L662/L664`） | R3 前未复核 | 方法开头加根复核 |
| `_ensure_root_within_paths_root` 遍历（`L1550`） | 复核本体 | 保留 |
| `_backup_dir` / `_release_dir` / 失败清理兜底（`L1572/1575/1580`） | 走 `_resolve_within`，已含根复核 | 保留 |

发布侧无独立 `iterdir` / 目录扫描直接读取 Releases 根；发布单元全部经 `_release_dir` / `_resolve_within` 访问，无危险遗漏。本轮未做无关重构。

## 2. 修改文件清单

| 文件 | 改动 | 修复后行数 |
|---|---|---|
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py` | `_backup` 运行时根复核 + 最终目录安全解析；`list_backups` 读取前根复核；未动备份/恢复/回滚编排、审计时序、软件回滚保留正文逻辑 | 1764 行（R2 1757） |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py` | 新增 2 例 Backup 根运行时阻断用例；原 132 例保留不动 | 2255 行（R2 2201），134 例 |

未改动：其他 `src/ncm2/**` 文件、生产 `ui/app.py`、既有 E1–E4 / F-1 / F-2 已通过实现。

## 3. 新增定向测试覆盖（2 例）

- `test_backup_root_symlink_outside_blocks_backup_runtime`（`L2209`）：服务正常初始化后，存活期把 Backup 根替换为指向 `paths.root` 外部的真实符号链接；调用 `backup()` 抛 `RestoreVerificationError`。断言：外部目录仅存探针、无任何备份文件/目录；当前 DB 书目 1、Library 正文字节不变；`backup` 成功审计计数为 0。
- `test_backup_root_symlink_outside_blocks_list_backups`（`L2231`）：同法替换 Backup 根，外部目录放置伪造备份目录（`fake_backup_dir/manifest.json`）；调用 `list_backups()` 抛 `RestoreVerificationError`，未把伪造目录枚举为备份；伪造目录仍在外部原位，未被读取/移动/删除；DB 与 Library 不变。

辅助复用 R2 的 `_baseline_service` / `_outside_ext_store` / `_ext_store_intact` / `_replace_root_with_symlink`；符号链接经 `symlink_seam` 接缝创建，权限不足如实 SKIP，不伪造 PASS。

### 3.1 既有防护与合法回归保留

- R2 五入口（`restore` / `restore_software` / `register_release` / `mark_release_failed` / `rollback_release`）根逃逸与多段 ID 防护用例全部保留并通过；
- 合法 UUID 备份 + 合法语义版本号 `v1.0.0` 登记与回滚闭环回归保留；
- 所有非法 / 根逃逸用例均断言最终文件系统与数据库状态（备份/发布目录清单、书目数量、Library 字节、外部探针完好、成功审计计数为 0），不只断言抛异常。

## 4. 测试结果

| 范围 | 结果 |
|---|---|
| 4a 定向 f5（134 例 = 原 132 + 新增 2） | **134 passed**（32.94s） |
| 相关回归（F 段 + D6 审计，9 文件） | **190 passed, 2 skipped**（41.90s） |
| 全量 | **2519 passed, 17 skipped, 0 failed**（690.96s） |

- 基线对照：R2 全量 2517 passed / 17 skipped；本轮 +2（新增定向用例），无回归、无失败；17 skipped 为平台分支用例，数量不变。

## 5. 环境区分（如实挂账）

- **Linux 隔离**：本轮实际执行，结果见 §4。根符号链接用例在本 VM 真实创建符号链接（未 SKIP）。
- **Windows 实机**：未运行；junction / 重解析点、D-WIN 1C-R1 装配门禁时序与 Linux SS 兜底一致性继续独立挂账；未运行环境不得标记通过。
- **真实后端 / 真实磁盘事故**：未执行；未连真实 Cloudreve/WebDAV/S3，未用真实凭据，未做真实上传/下载/删除/覆盖/迁移/对账修复/清理；缤纷 S3 既有对象未触碰，小蓝维持隔离。
- 现有结果均为隔离 Mock / tmp_path + 符号链接探测接缝，不构成真实磁盘事故恢复、Windows 实机或生产回滚验收。

## 6. 未改变的边界

- 不重写快照备份、恢复、回滚机制；不改变审计语义、意图持久化与 STARTED 时序；
- 不改变软件回滚保留用户 Library 正文的行为；
- 未修改生产 `app.py`，未开放新的 UI 写入口，未建立平行执行通道；
- 不放宽 PathGuard、ONCE / max_uses=1、执行前复核、锁定与审计失败阻断；
- 不扩展为多用户 / 企业级安全工程；RAR/7z/EPUB/MOBI/PDF/AZW 仍 unsupported；
- 4b 收尾验收报告不提前生成；4c 程序版本标记 / 程序文件回滚仍被挂账①/UV-10 与部署专题阻断。

## 7. Raw 留证

- 功能提交 SHA、Raw 留证提交 SHA、固定 SHA Raw 源码与测试链接、指纹核验结果：见同批 `..._Raw指纹核验记录.md`（提交回填）。
