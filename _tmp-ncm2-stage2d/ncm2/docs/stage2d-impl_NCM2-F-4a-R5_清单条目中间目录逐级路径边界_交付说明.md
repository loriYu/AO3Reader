# NCM2.0 F-4a R5 清单条目中间目录逐级路径边界 — 交付说明

> 复核基线：R4 功能提交 `8e9fee341e9928ddd334a550d11e3790032fc2d9`、R4 Raw 留证 `bd2e505c44bc6fd179280d0496c24cf48c93569d`（第五轮独立复核 FAIL：`_verify_manifest()` / `_expand_and_verify()` 只检查最终文件 `is_symlink()`，未逐级检查父目录组件；DB 父目录链接被忽略；list_backups 身份核对顺序偏后）。
> 本轮性质：**只补齐清单条目中间目录组件的符号链接 / 路径逃逸逐级校验与身份核对顺序**；不重写快照备份 / 恢复 / 回滚机制，不改变审计语义与 STARTED 时序，不放宽 PathGuard / fail-closed / ONCE·max_uses=1，不改生产 `app.py`，不开新写入口，不连真实云端、不用真实凭据。
> 本轮不自行宣布 4a 通过；修复提交等待 ChatGPT 第六轮独立复核。

## 1. 复核指出的缺陷与修复对照

### 1.1 父目录 / 中间层符号链接可沿链接读取外部文件

**缺陷**：R4 的 `_verify_manifest()` 对条目路径只判最终 `path.is_symlink()`；`_expand_and_verify()` 源 / 副本同理。当单元内父目录组件被替换为指向 `paths.root` 外部的符号链接（如 `Backup/<id>/library -> 外部目录`，清单条目为 `library/book.txt`），最终 `book.txt` 本身不是符号链接，`is_symlink()` 拦不住沿父目录链接读取外部正文；DB 父目录 `db/` 链接同理被忽略。

**修复**（`src/ncm2/core/snapshot_backup.py`）：
- 新增统一条目安全路径函数 `_safe_entry_path(unit_dir, rel, *, unit_label="备份")`（`L1576`）：先经 `_safe_rel()` 做相对路径 / 穿越段校验；再从 `unit_dir` 起按路径分段逐级拼接，**每个中间组件与最终文件**都判 `is_symlink()`，命中即拒；`resolve` 后最终路径必须位于 `unit_dir.resolve()` 之内，否则判路径逃逸拒绝。
- `_verify_manifest()`（`L988`）：条目路径与 DB 路径（`DB_REL = db/ncm2.db`）均改走 `_safe_entry_path`；后续 `exists / stat / hash_file / 打开 DB` 全部使用安全解析后的路径，不先读文件再做归属校验。
- `_expand_and_verify()`（`L1024`）：源条目、展开副本、DB 打开路径复用同一 `_safe_entry_path`，不再只检查最终文件 `is_symlink()`。

### 1.2 list_backups 身份核对顺序偏后，别名目录先被读完正文

**缺陷**：R4 `list_backups()` 先 `_load_manifest()`（内部已跑条目大小 / 哈希 / 打开 DB）再核对目录身份；别名目录会先读取其全部正文文件与 DB 才被拒绝。

**修复**（`list_backups`，`L656`）：
- 清单解析拆分为 `_read_manifest_raw()`（`L963`，只 json 解析 + `BackupManifest.from_legacy`，不跑完整性校验）与 `_load_manifest()`（`L978`，raw 后再跑 `_verify_manifest`）。
- 列举顺序收紧为：`_resolve_within` 拿安全目录 → `_read_manifest_raw` 读清单原始结构 → `_verify_unit_identity(manifest, child.name)` 核对目录身份 → 最后才 `_verify_manifest` 做条目大小 / 哈希 / DB 打开。身份不符的别名目录不在校验正文文件与打开 DB 之前被读取。

### 1.3 全模块读取 manifest.entries 入口核对

逐一检查所有读取 `manifest.entries` 的入口，确认文件读取复用同一条逐级安全路径逻辑：

| 入口 | 目录来源 | 条目读取路径 | 结论 |
|---|---|---|---|
| `_verify_manifest` | 调用方安全目录 | `_safe_entry_path` 逐级校验（条目 + DB） | 本轮收口 |
| `_expand_and_verify` | 源 / 暂存目录 | `_safe_entry_path` 逐级校验（源 + 副本 + DB） | 本轮收口 |
| `restore` / `restore_software` | `_backup_dir` → `_resolve_within` | 经 `_verify_manifest` / `_expand_and_verify` | 已覆盖，保留 |
| `register_release` | `_backup_dir` / `_release_dir` | 源 `_load_manifest`；副本 `_verify_manifest` | 已覆盖，保留 |
| `mark_release_failed` | `_release_dir` | 仅读目录元信息，不读条目正文 | 已覆盖，保留 |
| `rollback_release` | `_release_dir` | `_load_manifest` → `_restore_snapshot` | 已覆盖，保留 |
| `list_backups` | `_resolve_within` | 身份核对在前，`_verify_manifest` 在后 | 本轮收口 |
| Library `rglob` 正文采集 / 恢复后本地 Library 核对 | 受 PathGuard 约束 | 非 Backup/Releases 单元 manifest 入口 | 不在本轮范围 |

未发现其他绕过 `_backup_dir` / `_release_dir` 与逐级安全路径校验的 manifest 读取路径；本轮未做无关重构。

## 2. 修改文件清单

| 文件 | 改动 | 修复后行数 |
|---|---|---|
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py` | 新增 `_safe_entry_path` 逐级校验；`_verify_manifest` / `_expand_and_verify` 条目与 DB 复用安全路径；清单解析拆 raw；list_backups 身份核对顺序收紧；未动备份 / 恢复 / 回滚编排、审计时序、软件回滚保留正文逻辑 | 1823 行（R4 1779） |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py` | 新增 4 例 R5 逐级边界 / 顺序用例；原 136 例保留不动 | 2444 行（R4 2317），140 例 |

未改动：其他 `src/ncm2/**` 文件、生产 `ui/app.py`、既有 E1–E4 / F-1 / F-2 已通过实现。

## 3. 新增定向测试覆盖（4 例）

- `test_list_and_restore_reject_library_parent_symlink`（`L2336`）：Backup 根保持正常且位于 paths.root 内；把单元 `library/` 父目录替换为指向 `paths.root` 外部目录的真实符号链接（外部含完整正文文件，非无效探针）。`list_backups()` 不读取外部正文、不把外部目录列为备份；`restore()` 拒绝；外部正文未读未改，当前 DB、Library 正文不变，不产生成功审计；非法单元只读保留、不自动删除。
- `test_list_and_restore_reject_db_parent_symlink`（`L2368`）：把单元 `db/` 父目录替换为指向外部的符号链接；`list_backups()` 与 `restore()` 必须拒绝，不打开外部 DB；当前 DB、Library、外部探针不变，不误报成功审计。
- `test_safe_entry_path_rejects_middle_dir_symlink`（`L2396`）：多级层级中中间层目录（`library/sub/`）被替换为符号链接；逐级遍历在该中间组件即拒绝；外部文件未读未改，当前 DB 不变。
- `test_alias_rejected_before_verify_files`（`L2418`）：以 `_verify_manifest` 调用计数作为可观察替身，证明别名目录在身份核对前即被跳过、不进入正文文件 / DB 完整性校验；合法单元仍进入完整性校验。

### 3.1 既有防护与合法回归保留

- R2/R3/R4 五入口（`restore` / `restore_software` / `register_release` / `mark_release_failed` / `rollback_release`）根逃逸、多段 ID、根 symlink、子目录 symlink、别名目录阻断用例全部保留并通过；
- 合法 UUID 备份正常列出（`test_backup_creates_manifest_and_hashes` `L173`）、合法 UUID + `v1.0.0` 登记与回滚闭环回归保留；
- 所有拒绝用例均核对最终文件系统与数据库状态（返回列表 backup_id、书目数量、Library 字节、外部 / 别名条目原位存在且未被改动、无成功审计），不只断言返回值或异常。

## 4. 测试结果

| 范围 | 结果 |
|---|---|
| 4a 定向 f5（140 例 = 原 136 + 新增 4） | **140 passed**（35.85s） |
| 相关回归（F 段 + D6 审计，9 文件） | **196 passed, 2 skipped**（47.46s） |
| 全量 | **2525 passed, 17 skipped, 0 failed**（703.48s） |

- 基线对照：R4 全量 2521 passed / 17 skipped；本轮 +4（新增定向用例），无回归、无失败；17 skipped 为平台分支用例，数量不变。

## 5. 环境区分（如实挂账）

- **Linux 隔离**：本轮实际执行，结果见 §4。符号链接用例在本 VM 真实创建符号链接（未 SKIP）。
- **Windows 实机**：未运行；junction / reparse point 识别依赖 OS 层，本 VM 为 Linux 未做实机验收，D-WIN 1C-R1 继续独立挂账；未运行环境不得标记通过。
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
