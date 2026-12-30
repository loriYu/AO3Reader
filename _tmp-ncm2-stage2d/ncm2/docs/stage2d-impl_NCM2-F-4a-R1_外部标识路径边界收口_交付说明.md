# NCM2.0 F-4a R1 外部标识路径边界收口 — 交付说明

> 复核基线：`f870cd59151384684330e70fe6412212809d4b5b`（首轮独立复核 FAIL：真实路径边界缺陷）。
> 本轮性质：**只修复复核指出的路径边界缺陷并补定向测试**；不重写快照备份/恢复/回滚机制，不改变审计语义与 STARTED 时序，不改变软件回滚保留用户正文的行为，不改生产 `app.py`，不开新写入口，不连真实云端、不用真实凭据。
> 本轮不自行宣布 4a 通过；修复提交等待 ChatGPT 第二轮独立复核。

## 1. 复核指出的缺陷与修复对照

### 1.1 `_safe_rel_name()` 强度不足

**缺陷**：原实现仅 strip、查 NUL、查 `/` 开头绝对路径；未拒绝 `.`/`..` 路径段；仅按 POSIX `Path.parts` 分段，未识别 Windows 反斜杠分隔符；未拒绝盘符路径（`C:`）与 UNC；未做规范化后的根目录归属复核。

**修复**（`src/ncm2/core/snapshot_backup.py`，`_safe_rel_name`）：
- 拒绝 `.`、`..` 路径段；
- 同时按 POSIX `/` 与 Windows `\` 两类分隔符分段（`_SEG_SPLIT = re.compile(r"[/\\]")`）；
- 拒绝 `/`、`\` 开头的绝对路径 / UNC / Windows 根；
- 拒绝盘符前缀 `^[A-Za-z]:`（`C:/x`、`C:\x`、`C:x` 均拒绝）；
- 拒绝空段、空路径；保留 NUL 拒绝。
- 合法 UUID（32 位 hex）与合法版本标识（如 `v1.0.0`、`release-1`）不受影响。

### 1.2 外部标识拼接目录前未统一校验

**缺陷**：`restore(backup_id)`、`restore_software(backup_id)`、`register_release(version_id, source_backup_id)`、`mark_release_failed(version_id)`、`rollback_release(previous_version_id)` 直接用外部标识与 `_backup_root` / `_release_root` 拼接；仅 `register_release` 的 version_id 做过弱校验。

**修复**：
- 新增 `_backup_dir(backup_id)`、`_release_dir(version_id)`：先 `_safe_rel_name` 校验，再 `resolve` 后做根目录归属复核；
- 五个公开入口的目录拼接全部改走上述两个 helper，非法标识在任何文件系统副作用前拒绝：
  - `restore` → `_backup_dir(backup_id)`
  - `restore_software` → `_backup_dir(backup_id)`
  - `register_release` → `_release_dir(version_id)` + `_backup_dir(source_backup_id)`
  - `mark_release_failed` → `_release_dir(version_id)`
  - `rollback_release` → `_release_dir(previous_version_id)`

### 1.3 最终解析目录根内约束（防符号链接 / 规范化逃逸）

**修复**：新增 `_resolve_within(root, name, root_label)`：除字符串分段校验外，对 `(root / name).resolve(strict=False)` 与 `root.resolve(strict=False)` 做 `is_relative_to` 归属复核；符号链接或路径规范化导致最终目录落在根外时抛 `RestoreVerificationError`。

### 1.4 register_release 失败清理不得删根外目录

**缺陷**：失败清理直接 `shutil.rmtree(dst_dir)`，未复核目标是否仍在 Releases 根内。

**修复**：新增 `_safe_release_cleanup_dir(version_id)`：仅当标识可约束在 Releases 根内时返回安全目录；非法标识返回 `None`，清理分支不执行删除。清理前再次复核根内归属。

### 1.5 清单身份一致性（目录别名加载拒绝）

**缺陷**：备份目录标识与 `manifest.backup_id`、发布目录标识与发布清单 `backup_id` 未核对，可借目录别名加载其他单元。

**修复**：新增 `_verify_unit_identity(manifest, expected_id)`；目录标识与清单 `backup_id` 不一致时抛 `RestoreVerificationError`。接入：
- `restore` / `restore_software`：目录名 = 清单 backup_id；
- `register_release`：源备份目录名 = 源清单 backup_id；
- `mark_release_failed` / `rollback_release`：发布目录名 = 清单 backup_id。

## 2. 修改文件清单

| 文件 | 改动 | 修复后行数 |
|---|---|---|
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py` | 路径安全加固 + 五个入口根约束 + 身份核对 + 清理兜底（仅路径边界，未动备份/恢复/回滚编排、审计时序、软件回滚保留正文逻辑） | 1717 行（修复前 1664） |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py` | 新增 37 例路径边界收口定向用例；原 57 例保留不动 | 2056 行（修复前 1877），94 例 |

未改动：其他 `src/ncm2/**` 文件、生产 `ui/app.py`、既有 E1–E4 / F-1 / F-2 已通过实现。

## 3. 新增定向测试覆盖（37 例）

覆盖任务书要求的全部情形：
- backup_id `../`、`../../` 逃逸（restore 参数化 10 例，含反斜杠 `..\..\x`、混合段 `a/../../b`）；
- backup_id 反斜杠路径逃逸（restore_software 1 例）；
- version_id `../../` 逃逸（register_release 参数化 6 例）；
- source_backup_id 路径逃逸（register_release 参数化 5 例）；
- previous_version_id 路径逃逸（rollback_release 参数化 6 例）；
- mark_release_failed 路径逃逸（参数化 5 例）；
- 绝对路径、盘符路径（`C:/x`、`C:\x`）、UNC（`\\server\share\x`）；
- 目录别名加载拒绝（restore 别名 1 例、register 源别名 1 例）；
- 非法输入不能读/改根外文件：探针文件 + 探针目录最终状态断言（存在性、字节、标记文件未变）；
- 非法输入不能删根外目录：register 非法 version_id 失败清理不删 Releases 根外目录（1 例）；
- 合法 UUID 备份 + 合法语义版本号 `v1.0.0` 登记与回滚仍正常闭环（1 例，合法路径回归）。

所有非法标识用例均断言最终文件系统与数据库状态（备份/发布目录清单、书目数量、探针完好），不只断言抛异常。

## 4. 测试结果

| 范围 | 结果 |
|---|---|
| 4a 定向 f5（94 例 = 原 57 + 新增 37） | **94 passed**（21.75s） |
| 相关回归（F 段 + D6 审计，10 文件） | **68 passed, 2 skipped**（12.85s） |
| 全量 | **2479 passed, 17 skipped, 0 failed**（420.36s） |

- 基线对照：上一轮全量 2442 passed / 17 skipped；本轮 +37，无回归、无失败；17 skipped 为平台分支用例，数量不变。

## 5. 环境区分（如实挂账）

- **Linux 隔离**：本轮实际执行，结果见 §4。
- **Windows 实机**：未运行；junction/重解析点、D-WIN 1C-R1 装配门禁时序与 Linux SS 兜底一致性继续独立挂账。
- **真实后端 / 真实磁盘事故**：未执行；未连真实 Cloudreve/WebDAV/S3，未用真实凭据，未做真实上传/下载/删除/覆盖/迁移/对账修复/清理；缤纷 S3 既有对象未触碰，小蓝维持隔离。
- 现有结果均为隔离 Mock / tmp_path，不构成真实磁盘事故恢复、Windows 实机或生产回滚验收。

## 6. 未改变的边界

- 不重写快照备份、恢复、回滚机制；不改变审计语义、意图持久化与 STARTED 时序；
- 不改变软件回滚保留用户 Library 正文的行为；
- 未修改生产 `app.py`，未开放新的 UI 写入口，未建立平行执行通道；
- 不扩展为多用户 / 企业级安全工程；RAR/7z/EPUB/MOBI/PDF/AZW 仍 unsupported；
- 4b 收尾验收报告不提前生成；4c 程序版本标记 / 程序文件回滚仍被挂账①/UV-10 与部署专题阻断。

## 7. Raw 留证

- 功能提交 SHA、Raw 留证提交 SHA、固定 SHA Raw 源码与测试链接、指纹核验结果：见同批 `..._Raw指纹核验记录.md`（提交回填）。
