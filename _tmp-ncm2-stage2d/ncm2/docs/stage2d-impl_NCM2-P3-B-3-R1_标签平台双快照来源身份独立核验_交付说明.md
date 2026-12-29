# NCM2-P3-B-3-R1 · 标签 / 平台合并写回双快照来源身份独立核验 · 交付说明

> 开工基线：NCM2 Raw 留证提交 `6b7aaffe7d25f08f9951fe7ed82eb65355f827c1`（= `origin/main`，开工前 `git fetch` 核对 local HEAD = origin/main，工作区除 `__pycache__/`、`dev/`、`logs/` 外干净）；B-3 功能提交 `9d07450539f9c9daf2182f40e99ec4d5ef317691`。
> NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/modules/`）。
> 批次归属：P3-B-3（识别 / 导入层标签与来源平台线索接线）复核后定点修复；只修合并写回时两份快照来源身份只验一份的缺口，不扩大施工范围。

## 一、结论（证据优先）

### 1. 已确认缺陷

`IdentifyService._apply_meta()` 中标签、平台分别复核了各自候选、旧值与 `updated_at`，但共享来源身份复核段只选择一份快照：`tag_draft` 存在则取标签快照，否则取平台快照（原 `used_snap` 单选逻辑）。标签与平台同时写回时，另一份快照自身的 `source_sha256` / `source_size` 没有与当前实时来源身份独立比对，存在身份核验缺口。

### 2. 本批修复（单点，最小改动）

- **双快照独立核验（核心缺口）**：`src/ncm2/library/identify_service.py` 的 `_apply_meta()` 删除原 `used_snap` 单选块，改为局部闭包 `_identity_matches(snap)`：
  - 快照缺少可靠 `source_sha256` → 拒绝；
  - `source_sha256` 或 `source_size` 与当前实时来源身份（`self._live_identity(book_id)`）不一致 → 拒绝。
  - 标签字段参与写回（`tag_draft is not None`）时先验标签快照；平台字段参与写回（`plat_draft is not None`）时再验平台快照。任一快照不可信，`continue` 整本拒绝本次合并写回，**不产生部分写入**，不允许一份快照代表另一份通过核验。
- **未删除平台指纹字段、未放宽校验、未改成只校验候选内容**：`source_sha256` / `source_size` 字段保留；SHA256 + size 双比对口径不变；仍按来源身份（而非候选文本内容）核验。

### 3. 既有门禁与口径全部保留

- 标签候选双绑定、平台候选双绑定；旧标签 / 旧平台复核；`updated_at` 乐观并发复核；同书标签 + 平台单次 `apply_edit`；`METADATA_WRITE`、`ProtectedOperationEntry`、`PolicyGate`、Writer、审计前置与 fail-closed、PathGuard / read_policy 均未改动。
- 标签结构化 JSON、分组、顺序与自由文本兼容；平台仅接受 16 个标准名或空串；已有非空标签 / 平台默认保护，覆盖须明确授权并绑定已展示、已确认的预览候选。
- 来源指纹从当前实际来源对象读取，不采信数据库或调用方缓存；审计不可用、授权不成立、来源指纹无法确认时 fail-closed。

## 二、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/identify_service.py` | `_apply_meta()` 来源身份复核段：`used_snap` 单选 → `_identity_matches` 闭包，标签快照、平台快照分别独立比对实时身份；任一失败整本拒绝；其余复核 / 门禁 / 单次写回逻辑未改 |
| `tests/test_ncm2_p3_b3_tag_platform_wiring.py` | R1 定向用例 A–G + 辅助 `_combined()` / `_tamper()`；全部拒绝用例核对数据库标签、平台两个字段最终值，确认无部分写入 |

> 本批未改识别逻辑、标签规则、平台规则、导入流程或 UI；未改 G4 / G5 / G6 / G8 / G9；未进入 C 阶段。

## 三、N1 → N2 功能映射（R1 定点修复）

| 项 | N1 / 既有口径 | N2 落点 | R1 状态 |
| --- | --- | --- | --- |
| 来源身份准入 | 预览快照指纹须与实时来源一致，身份不可信不得回填 | `_apply_meta()` 逐快照比对 SHA256 / size | R1 修复；此前合并写回只验一份 |
| 标签快照核验 | 标签候选双绑定 + 旧值 + 并发 + 指纹 | `tag_draft` 参与写回时独立验标签快照 | 既有保留；R1 用例 C / D / E / F 核验 |
| 平台快照核验 | 平台候选双绑定 + 旧值 + 并发 + 指纹 | `plat_draft` 参与写回时独立验平台快照 | R1 修复；此前可能被标签快照代表通过 |
| 部分写入禁止 | 整本拒绝时不得只写一个字段 | 任一快照失败 `continue`，不组 draft、不 `apply_edit` | R1 用例 B / C / D / E 核验两字段均不变 |

## 四、安全边界与 fail-closed 门禁

- 写回统一经 `METADATA_WRITE`、`ProtectedOperationEntry`、`PolicyGate`、审计、Writer 与乐观并发复核；审计不可用、授权不成立、来源指纹无法确认时 fail-closed。
- 预览与实际写回使用同一批用户明确确认的范围（白名单快照）；候选漂移、来源变化、旧值变化、并发变化一律拒绝或要求重新预览。
- 不绕过 PathGuard / read_policy；未扩大正式环境权限；未连 N1 正式库、正式资料目录或真实云端；缤纷 S3 继续暂停；RAR / 7z / EPUB / MOBI / PDF / AZW 等格式保持 unsupported。
- 未自动覆盖已有标签 / 来源平台；未新增批量回填、清洗、重抽任务；未解除任何生产安全门禁，不改变生产授权挂账状态。
- 新依赖：无新增第三方库；闭包复用既有 `_live_identity` / 快照归一；无网络 / 子进程 / 写文件调用。

## 五、测试要点（隔离夹具）

R1 定向用例（wiring 文件末尾，7 例）：

- **A** 标签 / 平台两份快照指纹都与当前文件一致 → 合并写回成功，两字段落库。
- **B** 标签快照指纹一致、平台快照指纹不一致 → 整本拒绝，标签、平台两字段均不变。
- **C** 平台快照指纹一致、标签快照指纹不一致 → 整本拒绝，两字段均不变。
- **D** 任一快照缺少 SHA256 → 拒绝，两字段均不变（标签、平台两侧各一例）。
- **E** 任一快照 size 不一致 → 拒绝，两字段均不变（标签、平台两侧各一例）。
- **F** 只写标签 → 仍按标签快照独立核验，平台字段保持为空。
- **G** 只写平台 → 仍按平台快照独立核验，标签字段保持为空。

既有回归：标签 / 平台候选漂移、旧值变化、`updated_at` 变化、scope 外拒绝、未授权 / 审计不可用 fail-closed 等用例继续通过；真实服务调用链与 UI 操作链，不只测私有函数。

## 六、Windows 未测项

- 本批在 vm Linux（Python 3.12.11，`QT_QPA_PLATFORM=offscreen`）执行；无 Windows 实机，未在 Windows 跑 pytest。2 skipped 为既有 Windows 专用用例，Linux 按设计跳过。服务层无平台相关 API，Windows 行为差异留待后续实机回归覆盖。
