# D4 编码前定义定稿 · 事项 A（Action↔OperationKind 映射）与事项 B（context_json 可信构造 / 核验责任）

> 阶段：D3 已验收；D4 复核（R-1/R-2/R-3）有条件通过。本文在编码前把两项待补定义落定，作为入口接线与测试矩阵的口径依据。
> 边界：只读定义与口径固化；不接真实云盘、不写正式库 / 正式资料、不扩大既有 A–E 验收范围。
> 源码相对根：`src/ncm2/`（归档脱敏时以 `<ncm2_root>` 指代）。

## 一、事项 A：Action ↔ OperationKind 映射约束（复核 R-1）

### 1.1 单一映射表

映射表只在 `security/action_mapping.py` 维护一份；准入层（`policy` / `policy_gate`）与执行侧（`entry_point`）共用同一引用，不得各自维护可漂移的副本。

| Action（`policy.Action`） | Category | 映射 OperationKind | 本批执行处置 | 原始 Action 保留 |
| --- | --- | --- | --- | --- |
| `READ_LOCAL` | LOCAL | `READ_ONLY_QUERY` | 本地只读，可落地；不占写授权记录 | 是 |
| `METADATA_WRITE` | LOCAL | `METADATA_WRITE` | 本地可逆元数据写；占持久化授权 | 是 |
| `LOCAL_WRITE` | LOCAL | `WRITE` | 本地可逆写入；占持久化授权 | 是 |
| `LOCAL_DESTRUCTIVE` | LOCAL | `DESTRUCTIVE` | 本地不可逆副作用；占持久化授权 | 是 |
| `CLOUD_READ` | CLOUD | `READ_ONLY_QUERY` | 远端只读；适配器未开放前入口拒绝 | 是 |
| `CLOUD_UPLOAD` | CLOUD | `None`（未开放） | 远端写；本批拒绝"未开放" | 是 |
| `CLOUD_DOWNLOAD` | CLOUD | `REMOTE_DOWNLOAD` | 远端落地；适配器未开放前拒绝 | 是 |
| `DOWNLOAD_BAIDU` | CLOUD | `REMOTE_DOWNLOAD` | 独立通道远端落地；未开放前拒绝 | 是 |
| `CLOUD_SYNC` | CLOUD | `None`（未开放） | 远端写；本批拒绝"未开放" | 是 |
| `CLOUD_MOVE` | CLOUD | `None`（未开放） | 远端副作用；本批拒绝"未开放" | 是 |
| `CLOUD_DELETE` | CLOUD | `None`（未开放） | 远端不可逆；本批拒绝"未开放" | 是 |

### 1.2 硬约束

1. **多对一允许，原始 Action 必须保留**：映射只用于入口分发层定位；持久化授权核验始终按**原始 `Action`** 与 `GrantRecord.action` 逐项比对，`OperationKind` 不替代授权语义。
2. **同类只读不混淆**：`READ_LOCAL` 与 `CLOUD_READ` 虽都映射 `READ_ONLY_QUERY`，但类别分别为 `LOCAL` / `CLOUD`；核验按 `category + action` 区分，不得把本地只读授权当成云端只读授权。
3. **独立通道分别核验**：`CLOUD_DOWNLOAD` 与 `DOWNLOAD_BAIDU` 虽都映射 `REMOTE_DOWNLOAD`，原始 Action 分别保留、分别绑定、分别核验；不得合并为同一动作语义。
4. **云端动作本批仍拒绝**：所有 CLOUD 类别动作在远端适配器落地前，分发一律返回"该操作类型本批未开放"；映射成功不等于开放云端执行。
5. **未知一律拒绝**：未知 Action、未知 OperationKind、无法映射到已开放分发层的动作，返回 `DENIED`，不回退宽松默认、不默认放行只读。
6. **映射一致性**：绑定记录的 `action` 映射出的分发层必须等于本次 `operation`；不一致即 `DENIED`。

## 二、事项 B：context_json 可信构造与核验责任（复核 R-3）

### 2.1 职责划分

| 项 | 承载位置 | 生成 / 写入责任 | 执行时核验 |
| --- | --- | --- | --- |
| 授权句柄 `grant_id` | 任务 `context_json`（`tasks.models.TaskRecord.context_json`，键 `grant_id`） | 唯一任务提交入口在授权记录 `confirm` 成功后写入；仅作为定位句柄 | 入口凭 `grant_id` 回库读取 `GrantRecord`，不采信句柄本身 |
| 任务绑定 `task_id` | 授权记录 `GrantRecord.task_id`；任务 `params/context` | 提交入口把当前 `task_id` 与授权记录绑定 | 核验记录 `task_id` 与当前执行任务一致，授权不跨任务复用 |
| 对象集合 | 授权记录 `auth_grant_objects`（book_id / file_id / object_hash / size / version_snapshot） | 提交入口在预览固化时按当前对象快照绑定 | 执行时按当前任务对象集合重建快照，与记录明细逐一对齐 |
| 参数摘要 `param_digest` | 授权记录 | 由 `params` 规范化序列化（`sort_keys`、紧凑分隔）后 SHA256 | 执行时按当前 `params` 重算摘要比对 |
| 预览摘要 `preview_digest` | 授权记录 | 由 mode / action / scope / target_drive / target_path / 对象集合摘要派生 | 执行时按当前绑定项重算比对 |
| 执行参数 `params_json` | 任务 `params_json` | 任务提交入口写入动作参数（ids、变更草稿、源路径映射等） | 核验时从当前 `params_json` 重建对象 / 参数摘要 |
| 执行上下文 `context_json` | 任务 `context_json` | 仅承载授权引用（`grant_id`）与不可由 `params` 派生的上下文标记；不写凭据 / Token | 不把 `context_json` 中存在 `grant_id` 当作授权有效结论 |

### 2.2 可信构造口径

1. **唯一写入入口**：授权引用只能由任务提交入口在 `submit_request → finalize_preview → confirm` 成功后，把 `grant_id` 写入 `context_json`；业务调用方不得自行拼装授权上下文、不得在 `context_json` 里伪造授权结论。
2. **grant_id 来源**：由 `GrantService.submit_request` 内部 `uuid4().hex` 生成并落库（`grant_service.py` 签发流程）；入口 / 编排层不自行生成、不沿用业务传入的 grant_id。
3. **task_id ↔ grant_id 绑定**：授权记录签发时绑定 `task_id`；执行核验时若记录 `task_id` 非空且与当前任务不符，判 `MISMATCH` 拒绝。
4. **对象集合与摘要生成责任**：对象快照（book_id / file_id / hash / size / version）与 `param_digest` / `preview_digest` 由授权服务按规范化口径派生；执行侧只负责用当前任务的实际对象 / 参数**重建同口径摘要**并回比，不自行信任记录以外的传入摘要。
5. **params_json 与 context_json 分工**：`params_json` 承载动作执行参数；`context_json` 承载授权引用与上下文标记；二者不得互相顶替，敏感凭据不得进入任一 JSON。

### 2.3 执行时重新核验快照（入口链路）

1. 从当前任务读取 `params_json`（对象集合、动作参数）与 `context_json.grant_id`；`grant_id` 缺失即拒绝。
2. 按当前对象重建 `GrantObject` 集合，按规范化口径重算 `param_digest` / `preview_digest`。
3. `GrantService.verify(grant_id, ...)` 只读核验：记录存在、`ISSUED`、完整性标签通过、未过期 / 未消费 / 未撤销；逐项比对 task_id、对象集合、action、scope、target_drive、target_path、param_digest、preview_digest。
4. 目标锁内二次核验：重读当前上下文、重查记录状态未被撤销 / 过期 / 漂移、当前对象哈希 / 版本仍与快照一致。
5. 二次核验通过后 `GrantService.consume(...)` 数据库条件更新原子占用；占用失败（并发竞争 / 已占用）拒绝，不产生副作用。

### 2.4 不可信任的输入

- `context_json` 中存在 `grant_id` ≠ 授权有效；有效结论只来自回库 `verify` 结果。
- 业务调用方自行拼装的对象集合 / 摘要 / 目标路径不被直接采信，一律按当前任务实际数据重建后回比。
- 伪造、替换、跨任务的 grant_id；被篡改的对象 / 参数 / 预览摘要；已消费、过期、撤销、绑定漂移的记录，一律 `DENIED` 且不产生副作用。

## 三、与既有口径的衔接

- R-2 结论保留：**不扩展 `Permit` 字段**，不把 `GrantRecord` 持久化字段整体复制进当场凭证；入口核验直接对 `GrantRecord` 逐项比对。`Permit` 仍是入口内单次执行凭证，要素不镜像持久化绑定项。
- 只读动作（`READ_ONLY_QUERY`）不占写授权记录；写 / 副作用（`METADATA_WRITE` / `WRITE` / `DESTRUCTIVE` / `REMOTE_DOWNLOAD`）在生产装配链上必须携带经核验的持久化授权绑定。
- 授权服务未装配、记录缺失、过期、撤销、已消费、绑定不一致、摘要漂移、上下文不可用：一律 fail-closed，拒绝执行，不降级为"无记录即放行"。
