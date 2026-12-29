# NCM2-P3-B-3-R2 · 快照来源大小缺失 / 无效值核验 · 交付说明

> 开工基线：NCM2 HEAD `1f4db25552a5f8628e4b17cd176db3bb2b600565`（= `origin/main`，R1 Raw 留证提交；其上功能提交 `cd475ac5043920fce9b34b181209c945cc767bdb`，已 `git fetch` 核对一致，工作区除 `__pycache__/`、`dev/`、`logs/` 外干净）。
> NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/modules/`）。
> 批次归属：P3-B-3-R1 双快照独立核验后的补充定点修复；只修 `source_size` 被默认值 0 伪装成有效值的缺口，不扩大施工范围。

## 一、结论（证据优先）

### 1. 已确认缺陷

`_normalize_snapshot_tag()` / `_normalize_snapshot_platform()` 对缺失 `source_size` 使用默认值 `0`；`_identity_matches()` 只把归一化后的 `source_size` 与实时大小比对，未确认原始快照确实提供了有效 size。当实时来源大小恰好为 `0` 时，缺失 `source_size` 会被误当成有效的 `0` 通过核验。

### 2. 本批修复（两处，最小改动）

- **归一化保留缺失状态**：标签 / 平台快照归一化时，缺失的 `source_size` 保留为 `None`，不再伪装成有效 `0`；旧字符串格式快照同样记 `None`。
- **身份闭包校验 size 有效性**：`_identity_matches()` 在比对前先判定 size——缺失 / `None` / 非整数 / 布尔值 / 负数均判为无效，拒绝回填；明确提供的整数 `0` 是合法 0 字节文件大小，仍允许通过。SHA256 与 size 仍分别与当前实时来源身份精确匹配。
- 标签或平台任一参与写回的快照缺少有效 size，整本拒绝本次合并写回，不产生部分写入。

### 3. 既有门禁与口径全部保留

- R1 的双快照独立核验、标签 / 平台候选双绑定、旧值复核、`updated_at` 乐观并发、同书单次 `apply_edit`、`METADATA_WRITE` / `ProtectedOperationEntry` / `PolicyGate` / Writer / 审计前置 fail-closed / PathGuard / read_policy 均未改动。
- 未删除指纹字段、未放宽 SHA256 / size 比对、未改成只校验候选内容；简介（summary）链路的快照归一化不在本批范围，未改动。

## 二、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/identify_service.py` | `_normalize_snapshot_tag` / `_normalize_snapshot_platform`：缺失 size → `None`；`_identity_matches`：size 有效性校验（缺失 / None / 非整数 / 布尔 / 负数拒绝，明确整数 0 允许）；其余复核 / 门禁 / 单次写回未改 |
| `tests/test_ncm2_p3_b3_tag_platform_wiring.py` | R2 用例：归一化缺失即 None、两侧快照缺 size（实时 size=0）拒绝、双快照明确 size=0 匹配正常写回、无效 size（布尔 / 字符串 / 负数 / None）拒绝；`_tamper` 改哨兵注入以支持 None 占位 |

> 本批未改识别逻辑、标签规则、平台规则、导入流程或 UI；未改 G4 / G5 / G6 / G8 / G9；未进入 C 阶段。

## 三、N1 → N2 功能映射（R2 定点修复）

| 项 | N1 / 既有口径 | N2 落点 | R2 状态 |
| --- | --- | --- | --- |
| 来源大小可信 | 快照须提供与实时文件一致的有效字节数 | `_identity_matches` 先判 size 类型 / 有效性，再比对 | R2 修复；此前缺失被默认 0 蒙混 |
| 0 字节合法值 | 明确提供的整数 0 是合法 size | 归一化保留 0；闭包放行明确整数 0 | R2 用例核验 |
| 缺失 ≠ 0 | 缺字段不得等价于有效值 | 归一化 `None`，闭包拒绝 | R2 用例核验 |
| 部分写入禁止 | 整本拒绝时不得只写一个字段 | 任一快照无效 `continue`，不组 draft、不 `apply_edit` | R2 拒绝用例重读两字段均不变 |

## 四、安全边界与 fail-closed 门禁

- 写回统一经 `METADATA_WRITE`、`ProtectedOperationEntry`、`PolicyGate`、审计、Writer 与乐观并发复核；审计不可用、授权不成立、来源指纹无法确认时 fail-closed。
- 预览与实际写回使用同一批用户明确确认的范围（白名单快照）；候选漂移、来源变化、旧值变化、并发变化一律拒绝或要求重新预览。
- 不绕过 PathGuard / read_policy；未扩大正式环境权限；未连 N1 正式库、正式资料目录或真实云端；缤纷 S3 继续暂停；RAR / 7z / EPUB / MOBI / PDF / AZW 等格式保持 unsupported。
- 未自动覆盖已有标签 / 来源平台；未新增批量回填、清洗、重抽任务；未解除任何生产安全门禁，不改变生产授权挂账状态。
- 新依赖：无新增第三方库；无网络 / 子进程 / 写文件调用。

## 五、测试要点（隔离夹具）

- 归一化契约：缺 `source_size` → `None`；明确 `source_size=0` → `0`。
- 标签快照缺 size、实时 size=0 → 整本拒绝，标签 / 平台均不变。
- 平台快照缺 size、实时 size=0 → 整本拒绝，两字段均不变。
- 双快照明确提供整数 0、实时身份 size=0 且 sha 匹配 → 正常合并写回，两字段落库重读保持。
- 无效 size（布尔 `True` / 字符串 `"1"` / 负数 `-3` / `None`）→ 整本拒绝，两字段不变。
- 所有拒绝用例重读数据库核对 `tags` 与 `source_platform` 最终值，确认无部分写入。
- 说明：隔离测试中通过替换 `_live_identity` 接缝把实时身份固定为 size=0，仅用于构造 0 字节身份场景；候选绑定、旧值、`updated_at`、Writer、审计等其余链路仍走真实实现。

## 六、Windows 未测项

- 本批在 vm Linux（Python 3.12.11，`QT_QPA_PLATFORM=offscreen`）执行；无 Windows 实机，未在 Windows 跑 pytest。2 skipped 为既有 Windows 专用用例，Linux 按设计跳过。服务层无平台相关 API，Windows 行为差异留待后续实机回归覆盖。
