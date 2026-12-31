# NCM2.0 F-4a R4 list_backups 子目录边界与身份校验 — 交付说明

> 复核基线：R3 功能提交 `9825071ac7f046be16858a2615109b0e20660a8a`、R3 Raw 留证 `40b32e0b61650a9316c76bfa906b49fe892b258d`（第四轮独立复核 FAIL：list_backups 子目录符号链接逃逸与目录/清单身份缺口）。
> 本轮性质：**只补齐 list_backups() 遍历子目录的路径边界与身份校验**；不重写快照备份/恢复/回滚机制，不改变审计语义与 STARTED 时序，不放宽 PathGuard / fail-closed / ONCE·max_uses=1，不改生产 `app.py`，不开新写入口，不连真实云端、不用真实凭据。
> 本轮不自行宣布 4a 通过；修复提交等待 ChatGPT 第五轮独立复核。

## 1. 复核指出的缺陷与修复对照

### 1.1 list_backups 未拒绝子目录符号链接、未做路径归属复核

**缺陷**：R3 的 `list_backups()` 只复核了 Backup 根目录本身；遍历子目录时直接信任 `child.is_dir()`（跟随符号链接），随即 `_load_manifest(child)` 读取内容。Backup 根内若存在指向 `paths.root` 外部目录的子目录符号链接，会被枚举并读取外部 manifest 与备份文件。

**修复**（`src/ncm2/core/snapshot_backup.py`，`list_backups`，`L656`）：
- 先判 `child.is_symlink()`，命中即跳过（拒绝符号链接，不跟随到外部）；
- 非目录普通文件跳过；
- 对 `child.name` 走 `_safe_id()` 单组件校验，再经 `_resolve_within` 统一安全路径解析，复核 resolve 后目录位于 Backup 根解析结果与 `paths.root` 解析根之内；
- 路径校验全部通过后，才用安全目录 `safe_dir` 读取 manifest；不存在"先读 manifest 再查路径"。

### 1.2 目录名与清单身份未核对

**缺陷**：list_backups 未核对 `manifest.backup_id` 与子目录名；目录别名（manifest 仍为原备份 id、目录名是另一标识）即使自哈希与文件哈希正确，也会被列入有效备份。

**修复**：读取 manifest 后调用 `_verify_unit_identity(manifest, child.name)`；目录标识与清单 `backup_id` 不一致时抛 `RestoreVerificationError`，该条目不进入结果。

### 1.3 只读列举语义

- 遍历保持只读：发现非法 / 逃逸 / 身份不符条目时安全跳过（`continue`），**不删除、不移动、不修复**，也不把非法条目静默标成有效备份；
- 边界异常（`SnapshotError` 族）在条目级别兜底跳过，不中断对其余合法条目列举。

### 1.4 全模块遍历 / 读 manifest 入口核对

逐一检查所有遍历目录并读取 manifest 的入口：

| 入口 | 路径约束 | 身份核对 | 结论 |
|---|---|---|---|
| `restore` / `restore_software` | `_backup_dir` → `_resolve_within` | `_verify_unit_identity` | 已覆盖，保留 |
| `register_release` | `_backup_dir` / `_release_dir` | 源备份身份核对 | 已覆盖，保留 |
| `mark_release_failed` | `_release_dir` | `_verify_unit_identity` | 已覆盖，保留 |
| `rollback_release` | `_release_dir` | `_verify_unit_identity` | 已覆盖，保留 |
| `list_backups` | R4 修复：symlink 拒绝 + `_resolve_within` | R4 新增身份核对 | 本轮收口 |
| Library `rglob` 正文采集 | 属正文采集路径，受 PathGuard 约束，非 Backup/Releases 单元 manifest 入口 | — | 不在本轮范围 |

未发现其他绕过 `_backup_dir` / `_release_dir` 与 `_verify_unit_identity` 的 manifest 读取路径；本轮未做无关重构。

## 2. 修改文件清单

| 文件 | 改动 | 修复后行数 |
|---|---|---|
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py` | list_backups 子目录 symlink 拒绝 + 安全路径解析 + 身份核对 + 只读跳过；未动备份/恢复/回滚编排、审计时序、软件回滚保留正文逻辑 | 1779 行（R3 1764） |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py` | 新增 2 例 list_backups 子边界用例；原 134 例保留不动 | 2317 行（R3 2255），136 例 |

未改动：其他 `src/ncm2/**` 文件、生产 `ui/app.py`、既有 E1–E4 / F-1 / F-2 已通过实现。

## 3. 新增定向测试覆盖（2 例）

- `test_list_backups_rejects_symlink_child_to_outside`（`L2262`）：Backup 根保持正常且位于 paths.root 内；在根内建合法 uuid.hex 名子目录符号链接，指向 `paths.root` 外部一份**完整真实备份副本**（manifest + DB 快照 + 正文文件齐全，非无效探针）。`list_backups()` 不读取外部 manifest/文件、不把外部备份列入结果；外部单元与链接在原位不变；当前 DB、Library 正文不变；只读，链接未被删除/移动。
- `test_list_backups_rejects_directory_alias`（`L2299`）：复制真实备份到另一 uuid.hex 名别名目录，清单自哈希与文件哈希仍正确；`list_backups()` 不返回别名备份；别名目录在原位未被删除/修复；DB 不变。

### 3.1 既有防护与合法回归保留

- R2/R3 五入口（`restore` / `restore_software` / `register_release` / `mark_release_failed` / `rollback_release`）根逃逸、多段 ID、根 symlink 阻断用例全部保留并通过；
- 合法 UUID 备份正常列出（`test_backup_creates_manifest_and_hashes` L195–196）、合法 UUID + `v1.0.0` 登记与回滚闭环回归保留；
- 所有非法 / 逃逸 / 别名用例均断言最终文件系统与数据库状态（返回列表 backup_id、书目数量、Library 字节、外部/别名条目原位存在、未被改动），不只断言返回值或异常。

## 4. 测试结果

| 范围 | 结果 |
|---|---|
| 4a 定向 f5（136 例 = 原 134 + 新增 2） | **136 passed**（36.32s） |
| 相关回归（F 段 + D6 审计，9 文件） | **192 passed, 2 skipped**（46.74s） |
| 全量 | **2521 passed, 17 skipped, 0 failed**（686.44s） |

- 基线对照：R3 全量 2519 passed / 17 skipped；本轮 +2（新增定向用例），无回归、无失败；17 skipped 为平台分支用例，数量不变。

## 5. 环境区分（如实挂账）

- **Linux 隔离**：本轮实际执行，结果见 §4。子目录符号链接用例在本 VM 真实创建符号链接（未 SKIP）。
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
