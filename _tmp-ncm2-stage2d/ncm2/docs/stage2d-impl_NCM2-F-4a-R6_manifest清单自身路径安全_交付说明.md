# NCM2.0 F-4a R6 manifest.json 自身路径安全 — 交付说明

> 复核基线：R5 功能提交 `3cb0701ea6a30e74f2f67fc5c3487ff6b44bd286`、R5 Raw 留证 `6b20ac00366af93c5495a4fda0b86e114a8a4ded`（第六轮独立复核 FAIL：`_read_manifest_raw()` / `_parse_manifest_raw()` 仍直接拼接 `unit_dir / MANIFEST_NAME` 并先 `exists()` / `read_text()`，manifest.json 自身被替换为指向 paths.root 外部的 symlink 时仍可能读取外部清单）。
> 本轮性质：**只收口 manifest.json 自身的路径安全，清单读取复用统一安全入口**；不重写快照备份 / 恢复 / 回滚机制，不改变审计语义与 STARTED 时序，不放宽 PathGuard / fail-closed / ONCE·max_uses=1，不改生产 `app.py`，不开新写入口，不连真实云端、不用真实凭据。
> 本轮不自行宣布 4a 通过；修复提交等待 ChatGPT 第七轮独立复核。

## 1. 复核指出的缺陷与修复对照

### 1.1 清单文件自身未过逐级路径校验

**缺陷**：R5 已对清单条目正文与 DB 做逐级 symlink / 逃逸校验，但清单文件 `manifest.json` 本身仍由 `_parse_manifest_raw()` 与 `_read_manifest_raw()` 直接 `unit_dir / MANIFEST_NAME` 拼接，先 `exists()` 再 `read_text()`。若单元内 `manifest.json` 被替换为指向 `paths.root` 外部目录的符号链接（junction / 重解析点同理），读取会沿链接落到外部清单。

**修复**（`src/ncm2/core/snapshot_backup.py`）：
- 新增统一安全清单读取入口 `_read_manifest_safe(unit_dir)`（`L953`）：先复用 `_safe_entry_path(unit_dir, MANIFEST_NAME)` 逐级校验——manifest.json 本身及其逐级组件不是 symlink、resolve 后落在 unit_dir 解析目录之内；路径校验通过后才 `exists()` / `read_text()` / `json.loads()` / `from_legacy`。路径不安全按清单不可用处理（返回 `None`），不在读取后再补归属校验。
- `_parse_manifest_raw()`（`L971`）与 `_read_manifest_raw()`（`L976`）均委托 `_read_manifest_safe()`，删除各自直接拼接 `unit_dir / MANIFEST_NAME` 的读取路径；不存在绕过统一安全入口的直接清单读取。

### 1.2 调用链核对（不因某条链路未经 list_backups 而绕过）

逐一核对所有读取清单的入口及其目录来源：

| 入口 | 目录来源 | 清单读取链路 | 结论 |
|---|---|---|---|
| `list_backups` | `_resolve_within` → `_backup_root` | `_read_manifest_raw` → `_read_manifest_safe` | 本轮收口 |
| `restore` | `_backup_dir` → `_resolve_within` | `_parse_manifest_raw` → `_read_manifest_safe` | 本轮收口 |
| `restore_software` | `_backup_dir` → `_resolve_within` | `_parse_manifest_raw` → `_read_manifest_safe` | 本轮收口 |
| `register_release`（源备份清单） | `_backup_dir` | `_load_manifest` → `_read_manifest_raw` → `_read_manifest_safe` | 本轮收口 |
| `mark_release_failed` | `_release_dir` | `_load_manifest` → `_read_manifest_raw` → `_read_manifest_safe` | 本轮收口 |
| `rollback_release`（发布清单） | `_release_dir` | `_load_manifest` → `_read_manifest_raw` → `_read_manifest_safe` | 本轮收口 |
| `backup` 提交前复核 | `_resolve_within` | `_load_manifest` → 同上 | 已覆盖，保留 |

所有入口目录先经 `_backup_dir` / `_release_dir` 完成根归属复核与单组件校验；清单读取再经统一安全入口。全模块搜索 `MANIFEST_NAME` / `manifest.json` / `read_text` / `json.loads` / `open`，除写清单（`_write_manifest`）与目录 fsync（`_fsync_dir`）外，清单读取仅 `_read_manifest_safe` 一处。

## 2. 修改文件清单

| 文件 | 改动 | 修复后行数 |
|---|---|---|
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py` | 新增 `_read_manifest_safe` 统一安全清单读取入口；`_parse_manifest_raw` / `_read_manifest_raw` 委托该入口；未动备份 / 恢复 / 回滚编排、审计时序、软件回滚保留正文逻辑 | 1829 行（R5 1823） |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py` | 新增 5 例 manifest.json 自身 symlink 到外部用例；原 140 例保留不动 | 2581 行（R5 2444），145 例 |

未改动：其他 `src/ncm2/**` 文件、生产 `ui/app.py`、既有 E1–E4 / F-1 / F-2 / R1–R5 已通过实现。

## 3. 新增定向测试覆盖（5 例）

外部探针：在 `paths.root` 外部目录放置一份结构有效的清单副本与 `ext_secret.txt` 探针文件（模拟完整外部单元，非无效文件探针）；把单元内 `manifest.json` 替换为指向外部清单的真实符号链接。`_spy_read_text` 以可计数方式统计外部清单被 `read_text` 读取的次数。

- `test_list_backups_rejects_manifest_symlink_to_external`（`L2482`）：`list_backups()` 不读取外部清单、不把外部单元列入结果；外部探针未改，当前 DB、Library 不变。
- `test_restore_rejects_manifest_symlink_to_external`（`L2501`）：`restore()` 在读取清单前拒绝；外部清单未读、不开外部 DB；当前 DB、Library、探针不变，无 restore 成功审计。
- `test_restore_software_rejects_manifest_symlink_to_external`（`L2521`）：`restore_software()` 在读取清单前拒绝；外部清单未读；当前 DB、Library、探针不变，无 restore_software 成功审计。
- `test_register_release_rejects_source_manifest_symlink`（`L2541`）：`register_release()` 读取源备份清单前拒绝；不创建发布单元；外部清单未读，当前 DB、Library、探针不变，无 register_release 成功审计。
- `test_rollback_release_rejects_manifest_symlink_to_external`（`L2562`）：`rollback_release()` 读取发布清单前拒绝；不开外部 DB；当前 DB、Library、探针不变，无 release_rollback 成功审计。

### 3.1 既有防护与合法回归保留

- R1–R5 全部既有测试保留：五入口根逃逸 / 多段 ID / 根链接 / 子目录链接 / 别名目录 / 条目与 DB 父目录逐级 symlink / 中间层 symlink / 身份核对顺序等用例全部通过；
- 合法 UUID 备份正常列出、合法 UUID + `v1.0.0` 登记与回滚闭环回归保留；
- 所有拒绝用例均核对最终文件系统与数据库状态（返回列表、书目数量、Library 字节、外部 / 探针条目原位存在且未被改动、外部清单读取计数为 0、无成功审计），不只断言返回值或异常。

## 4. 测试结果

| 范围 | 结果 |
|---|---|
| 4a 定向 f5（145 例 = 原 140 + 新增 5） | **145 passed**（34.23s） |
| 相关回归（F 段 + D6 审计，9 文件） | **201 passed, 2 skipped**（44.24s） |
| 全量 | **2530 passed, 17 skipped, 0 failed**（461.60s） |

- 基线对照：R5 全量 2525 passed / 17 skipped；本轮 +5（新增定向用例），无回归、无失败；17 skipped 为平台分支用例，数量不变。

## 5. 环境区分（如实挂账）

- **Linux 隔离**：本轮实际执行，结果见 §4。符号链接用例在本 VM 真实创建符号链接（未 SKIP）。
- **Windows 实机**：未运行；junction / reparse point 识别依赖 OS 层，本 VM 为 Linux 未做实机验收，D-WIN 1C-R1 继续独立挂账；未运行环境不得标记通过。Linux 符号链接测试与 Windows junction/reparse 实机验证分别报告，不混报。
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
