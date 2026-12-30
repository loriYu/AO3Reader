# NCM2.0 F-4a R2 根目录归属与单组件 ID 边界收口 — 交付说明

> 复核基线：`52f7cb272b5bf527ccdd0a1d29c8041b49f0cb54`（R1 修复提交；第二轮独立复核 FAIL：两类路径根边界缺口）。
> 本轮性质：**只修复第二轮复核指出的根目录自身归属缺口与外部 ID 单组件校验缺口**；不重写快照备份/恢复/回滚机制，不改变审计语义与 STARTED 时序，不改变软件回滚保留用户正文的行为，不改生产 `app.py`，不开新写入口，不连真实云端、不用真实凭据。
> 本轮不自行宣布 4a 通过；修复提交等待 ChatGPT 第三轮独立复核。

## 1. 复核指出的缺陷与修复对照

### 1.1 Backup / Releases 根目录自身归属未校验

**缺陷**：R1 的 `_resolve_within` 只校验子目录候选相对 `root.resolve()` 的归属；`_backup_root` / `_release_root` 本身若被符号链接 / junction / reparse point / 路径重定向带出 `paths.root`，构造时直接 `mkdir` 即有副作用，且未复核根目录解析后是否仍在 `paths.root` 解析根内。

**修复**（`src/ncm2/core/snapshot_backup.py`）：
- 构造函数先把 `paths.root` 规范化解析为 `self._paths_root`（`L281`），作为根目录归属基准；
- 新增 `_ensure_root_within_paths_root()`（`L1535–1547`）：对 Backup、Releases 根目录分别 `resolve(strict=False)`，再 `is_relative_to(self._paths_root)` 复核；根目录解析结果落在 `paths.root` 解析根之外时抛 `RestoreVerificationError` fail-closed；
- 根目录归属校验在任何目录创建 / 读取 / 复制 / 删除 / 审计副作用之前完成：构造函数 `L285` 先于 `mkdir`（`L286–287`）；`_resolve_within`（`L1556`）在每个入口拼接外部标识前再次复核根归属；
- 归属基准是规范化解析后的 `paths.root`，而非未解析的 `Path(paths.root)`；除子目录候选外，额外校验根目录解析结果与 `paths.root` 解析根的归属关系，不只比较 candidate 与 `root.resolve()`。

### 1.2 外部 ID 复用允许层级的通用名称校验

**缺陷**：R1 的 `_safe_rel_name` 是允许 `library/` 层级的清单条目相对路径校验；五个入口的外部 ID（`backup_id` / `source_backup_id` / `version_id` / `previous_version_id`）复用了它，未强制"单文件名组件"语义。

**修复**：
- 新增专用单组件校验 `_safe_id(cls, name)`（`L1512–1529`）：拒绝空串、NUL；拒绝任意 `/` 或 `\` 分隔符；拒绝盘符前缀（`^[A-Za-z]:`）；拒绝 `.` / `..`；不做路径规范化后再放行；
- `_resolve_within`（`L1557`）改用 `_safe_id` 校验外部标识；`_safe_rel_name` / `_safe_rel` 保留给清单条目 `rel` 层级相对路径，行为不变；
- 合法 UUID（32 位 hex）与合法版本标识（如 `v1.0.0`）不受影响。

### 1.3 失败清理根内兜底（沿用 R1，未改语义）

`_safe_release_cleanup_dir`（`L1570–1575`）仍仅在标识可约束在 Releases 根内时返回安全目录；非法标识返回 `None`，不执行删除；清理前再次复核根内归属。

## 2. 修改文件清单

| 文件 | 改动 | 修复后行数 |
|---|---|---|
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py` | 根目录归属复核（构造期 + 入口复核）+ 外部 ID 单组件专用校验；未动备份/恢复/回滚编排、审计时序、软件回滚保留正文逻辑 | 1757 行（R1 1717） |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py` | 新增 38 例 R2 边界收口定向用例；原 94 例保留不动 | 2201 行（R1 2056），132 例 |

未改动：其他 `src/ncm2/**` 文件、生产 `ui/app.py`、既有 E1–E4 / F-1 / F-2 已通过实现。

## 3. 新增定向测试覆盖（38 例）

### 3.1 根目录符号链接逃逸（2 例，Linux 符号链接真实创建；Windows junction/reparse 实机挂账）

- `test_backup_root_symlink_outside_fails_closed`（`L2101`）：Backup 根替换为指向 `paths.root` 外部目录的符号链接 → 构造期复核拒绝；运行时 `restore`、`register_release` 均 fail-closed；外部探针文件/目录未被读/写/改/删；当前 DB 书目与 Library 正文不变；`restore` / `register_release` 无误报成功审计。
- `test_release_root_symlink_outside_fails_closed`（`L2134`）：Releases 根替换为指向外部目录的符号链接 → 构造期复核拒绝；运行时 `register_release`、`mark_release_failed`、`rollback_release` 均 fail-closed；外部探针完好；DB / Library 不变；三个发布侧入口无误报成功审计。

辅助：`_baseline_service`（`L2064`）、`_outside_ext_store`（`L2078`，外部探针目录建在 `paths.root` 之外）、`_ext_store_intact`（`L2086`，核对外部目录仅存探针、未被写入实体）、`_replace_root_with_symlink`（`L2094`，经 `symlink_seam` 接缝；权限不足如实 SKIP，不伪造 PASS）。

### 3.2 多段 ID 五入口拒绝（36 例，参数化）

`test_rejects_multisegment_id`（`L2178`）：`_BAD_MULTI_SEG_IDS`（`L2168`）含 `a/b`、`a\b`、`a/../b`、`a\..\b`、`a/..\b`、`a\../b` 共 6 个多段 / 穿越段 / 混合分隔标识；六个入口（`restore`、`restore_software`、`register_release` version_id、`register_release` source_backup_id、`mark_release_failed`、`rollback_release`）逐一参数化拒绝；探针完好、DB 书目不变。

### 3.3 合法回归保留

`test_valid_uuid_backup_and_semver_register_rollback` 保留：合法 UUID 备份 + 合法语义版本号 `v1.0.0` 登记与回滚仍正常闭环。

所有非法标识 / 根逃逸用例均断言最终文件系统与数据库状态（备份/发布目录清单、书目数量、Library 字节、外部探针完好、成功审计计数为 0），不只断言抛异常。

## 4. 测试结果

| 范围 | 结果 |
|---|---|
| 4a 定向 f5（132 例 = 原 94 + 新增 38） | **132 passed**（31.13s） |
| 相关回归（F 段 + D6 审计，9 文件） | **188 passed, 2 skipped**（41.01s） |
| 全量 | **2517 passed, 17 skipped, 0 failed**（695.70s） |

- 基线对照：R1 全量 2479 passed / 17 skipped；本轮 +38（新增定向用例），无回归、无失败；17 skipped 为平台分支用例，数量不变。

## 5. 环境区分（如实挂账）

- **Linux 隔离**：本轮实际执行，结果见 §4。根目录符号链接用例在本 VM 真实创建符号链接（未 SKIP）。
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
