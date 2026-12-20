# NCM 2.0 · D4 执行入口接线 · 编码交付报告（待独立复核，不构成 D4 验收通过）

> 阶段：D3 已验收；D4 R-1/R-2/R-3 复核有条件通过后，按两项定义定稿进入编码。
> 边界：隔离临时库 + 隔离目录；未接真实云盘、未写正式库 / 正式资料；未启动 D5–D7；既有 D3 授权状态机与适配器物理隔离保持不变，未另造平行授权机制。
> 源码相对根：`src/ncm2/`。本报告不宣布 D4 通过、不关闭批次 D。

## 一、总体结论

| 项 | 结论 |
| --- | --- |
| 持久化授权服务接入执行入口 | 已接入（真实 `GrantService` + 隔离库，非 Mock） |
| 副作用前持久化记录核验 | 已落地：首次只读 `verify` + 目标锁内二次 `verify` + 原子 `consume` |
| Action↔OperationKind 单一映射 | 已落地，11 类全覆盖；原始 Action 保留并参与持久化核验 |
| 编排层内存直签收口 | **部分完成（遗留）**：入口闸门已闭环；writer/archive 旧 `issue_permit` 直签为过渡路径，待 D5 任务链 / 授权确认落地后移除（见 §七） |
| 定向测试 | 19 passed |
| 全量回归 | **425 passed, 1 skipped**（基线 406 passed / 1 skipped；新增 19，无新增失败；skipped 为既有 symlink 权限项） |
| 未完成 / 遗留 | 见 §七；任务恢复挂钩授权（D5）、审计落库（D6）、云端适配器（后续批次）不在本轮 |

## 二、改动文件与关键函数 / 行号

### 2.1 新增文件

| 文件 | 职责 | 关键位置 |
| --- | --- | --- |
| `src/ncm2/security/action_mapping.py` | Action ↔ OperationKind 单一映射表 | `ACTION_TO_KIND` L25–36；`map_action()` L48；`is_side_effect()` L55 |
| `src/ncm2/security/grant_binding.py` | 持久化授权绑定快照（入口↔授权服务传值载体） | `AuthorizationBinding` L20；`normalized_objects()` L33；`from_objects()` L38 |
| `tests/test_d4_grant_entry.py` | D4 定向测试（19 用例） | 见 §四 |

### 2.2 修改文件

| 文件 | 改动 | 关键函数 / 行号 |
| --- | --- | --- |
| `src/ncm2/security/entry_point.py` | 注入 `grant_service`；`execute` 增加 `binding`；首次持久化核验、锁内二次核验 + 原子占用 | 构造 `grant_service` 槽位 L48–64；`execute(..., binding=...)` L101–110；副作用判定 L116；首次核验分支 L128–129；锁内二次核验 + 占用 L167–168；`_authorize_grant()` L190–225；`_reverify_consume_grant()` L228–252 |
| `src/ncm2/context.py` | 装配链把已挂载的 `grant_service` 注入执行入口 | `attach_protected_entry` L73–78 |
| `src/ncm2/library/writer.py` | 构造接收可选 `grant_service` 槽位（过渡口径） | `__init__` L47–57 |
| `src/ncm2/library/archive_service.py` | 构造接收可选 `grant_service` 槽位（过渡口径） | `__init__` L73–84 |
| `src/ncm2/ui/app.py` | 装配链把 `grant_service` 槽位透传给 writer / archive | L57–60 |
| `src/ncm2/security/__init__.py` | 导出 `AuthorizationBinding` | L43、L96 |

### 2.3 未改动项（保持既有边界）

- 适配器 `LocalFileGateway / ArchiveStorage / MetadataGateway` 装配锚点、单次票据、未装配拒绝口径未改；
- `GrantService` 状态机、`verify / consume / recover_after_restart` 语义未改；
- `Permit` 字段未扩展（R-2：不把 `GrantRecord` 字段复制进当场凭证）；
- 既有 M5b 契约层核验链（签发器真伪 / 上下文 / 要素 / 路径守卫 / 目标锁）顺序未重排。

## 三、两项定义落地口径

### 3.1 事项 A：映射约束（R-1）

映射表只在 `action_mapping.py` 维护一份，准入层与执行侧共用。

| Action | Category | OperationKind | 本批处置 |
| --- | --- | --- | --- |
| `READ_LOCAL` | LOCAL | `READ_ONLY_QUERY` | 本地只读，可落地，不占写记录 |
| `METADATA_WRITE` | LOCAL | `METADATA_WRITE` | 本地元数据写，占记录 |
| `LOCAL_WRITE` | LOCAL | `WRITE` | 本地可逆写，占记录 |
| `LOCAL_DESTRUCTIVE` | LOCAL | `DESTRUCTIVE` | 本地不可逆副作用，占记录 |
| `CLOUD_READ` | CLOUD | `READ_ONLY_QUERY` | 远端只读；适配器未开放前拒绝 |
| `CLOUD_UPLOAD` | CLOUD | `None` | 未开放，拒绝 |
| `CLOUD_DOWNLOAD` | CLOUD | `REMOTE_DOWNLOAD` | 未开放，拒绝 |
| `DOWNLOAD_BAIDU` | CLOUD | `REMOTE_DOWNLOAD` | 独立通道，未开放，拒绝 |
| `CLOUD_SYNC` | CLOUD | `None` | 未开放，拒绝 |
| `CLOUD_MOVE` | CLOUD | `None` | 未开放，拒绝 |
| `CLOUD_DELETE` | CLOUD | `None` | 未开放，拒绝 |

- 多对一允许；持久化核验按**原始 Action** 比对 `GrantRecord.action`，分发层不替代授权语义。
- `READ_LOCAL` / `CLOUD_READ` 类别不同，核验按 category + action 区分；`CLOUD_DOWNLOAD` / `DOWNLOAD_BAIDU` 原始 Action 分别保留、分别核验。
- 未知 Action / 无法映射 / 未开放动作 → `DENIED`，不回退默认放行。

### 3.2 事项 B：授权引用与核验责任（R-3）

- `grant_id` 由 `GrantService.submit_request` 内部生成落库；入口 / 编排层不自行生成。
- 任务 `context_json` 承载授权引用（`grant_id`），`params_json` 承载动作参数；二者分工见定义定稿文档。本轮入口侧已能按绑定快照核验；任务提交入口写入 `context_json` 归 D5 任务链。
- 执行时按当前任务对象 / 参数重建同口径摘要，回比记录的 `object set / action / scope / target_drive / target_path / param_digest / preview_digest`；不采信调用方自拼的上下文。
- 仅凭 `context_json` 存在 `grant_id` 不认定授权有效；有效结论只来自回库 `verify`。

## 四、定向测试覆盖（`test_d4_grant_entry.py`，19 passed）

| 用例 | 对应矩阵 | 断言要点 |
| --- | --- | --- |
| `test_action_map_covers_all_eleven_actions` | T-D4-19 / 映射完整 | 11 类全覆盖；未知枚举返回 None |
| `test_read_local_and_cloud_read_distinct_by_category` | R-1 只读不混淆 | 同类分发层、原始 Action 与类别保留 |
| `test_cloud_download_channels_keep_distinct_action` | R-1 通道保留 | 两条下载通道原始 Action 不同 |
| `test_unopened_cloud_actions_map_to_none` | 云端未开放 | 4 类未开放动作映射 None |
| `test_legitimate_grant_allows_write_then_consumes` | T-D4-15 / 占用分离 | 首次成功；记录 `consumed`；二次拒绝；文件未被二次改写 |
| `test_side_effect_without_binding_denied` | T-D4-01 / T-D4-18 | 装配服务的入口写副作用无绑定 → DENIED；文件不落盘 |
| `test_unknown_grant_id_denied` | T-D4-02 | 伪造 / 不存在 grant_id → DENIED；无副作用 |
| `test_consumed_grant_denied` | T-D4-03 | 已消费记录再执行 → DENIED |
| `test_expired_grant_denied` | T-D4-04 | 过期记录 → DENIED |
| `test_object_set_drift_denied` | T-D4-05 | 对象集合不符 → DENIED |
| `test_action_mismatch_denied` | T-D4-07 | 授权动作与分发层不符 → DENIED |
| `test_target_drift_denied` | T-D4-10 | 目标云盘 / 路径漂移 → DENIED |
| `test_cross_task_rejected` | T-D4-11 | 跨任务 → DENIED，不跨任务复用 |
| `test_param_digest_drift_denied` | T-D4-12 | 参数摘要篡改 → DENIED |
| `test_unopened_cloud_action_denied` | T-D4-19 入口侧 | 未开放云端动作经入口拒绝 |
| `test_read_only_does_not_require_grant` | T-D4-20 | 本地只读不占写记录，注入服务仍放行 |
| `test_concurrent_side_effect_at_most_one_success` | T-D4-15 并发 | 并发至多一次成功，必有一次 DENIED |
| `test_revoked_grant_denied` | T-D4 撤销 | 已撤销记录 → DENIED |
| `test_failed_side_effect_keeps_grant_consumed_no_reuse` | T-D4-14 / T-D4-21 | 副作用不确定后记录保持 `consumed`，不回滚、不复用；二次 DENIED |

## 五、回归结果

- 定向：`tests/test_d4_grant_entry.py` → **19 passed**（`stage2d_D4_directed_result.txt`）。
- 全量：`pytest tests/ -q` → **425 passed, 1 skipped in 23.90s**（`stage2d_D4_pytest_result_full.txt`）。
- 基线：406 passed / 1 skipped；新增 19，既有 406 全部通过，无新增失败。
- 唯一 skipped：`test_path_guard.py:81` 环境不允许创建符号链接（WinError 1314），既有基线项，非本轮引入。

## 六、接线真实性与无副作用证据

- **真实接入非 Mock**：测试夹具构造隔离 `Database` + 真实 `GrantService`，入口以 `grant_service=` 注入；成功 / 拒绝均以库内记录状态（`issued / consumed`）与盘上文件存在性为准。
- **未授权无副作用**：所有负向用例断言目标文件不存在 / 内容未变；拒绝分支不进入适配器分发。
- **适配器物理隔离回归**：既有静态约束测试（tasks / 业务层不引用适配器类型、未装配适配器拒绝、自造票据拒绝）随全量回归继续通过。
- **占用与结果分离**：副作用失败 / 不确定时记录保持 `CONSUMED` 终态，不回滚为 `ISSUED`，不复用。

## 七、未完成项与遗留风险

| 编号 | 事项 | 现状 / 归属 |
| --- | --- | --- |
| R-10a | 编排层内存直签收口 | `writer.apply_edit / undo`、`archive_service` 仍经 `entry.issue_permit` 自签当场凭证（过渡路径）。入口侧持久化闸门已闭环；编排层改为"经授权记录签发 + 构造 `AuthorizationBinding` 传入入口"依赖任务提交入口与授权确认流程，归 **D5**。本轮未移除旧路径，避免在授权确认链未落地前打断既有本地整理 / 归档链路。 |
| R-3a | 任务 `context_json` 写入 grant_id | 入口核验口径已定；任务提交入口把 `grant_id` 写入 `context_json`、handler 回读重建快照归 **D5** 任务链。 |
| R-4a | 云端只读 / 远端适配器 | `CLOUD_READ` 与下载 / 上传 / 同步 / 移动 / 删除适配器未落地，分发按"本批未开放"拒绝；归后续批次。 |
| R-5a | 任务恢复挂钩授权 | 已消费 / 撤销 / 过期 / 漂移授权关联任务的恢复不自动重放，归 **D5**（T-D4-22 观察项）。 |
| R-6a | 审计事件落库 | 拒绝 / 占用 / 执行结果的审计事件写入归 **D6**；本轮仅预留 `grant_id / task_id` 关联。 |
| OI-4 | 跨进程 / 跨端不可抵赖 | HMAC secret 进程内随机值；多实例 / 跨端授权核验未实现，不在本轮范围。 |
| 兼容口径 | 未注入服务的入口形态 | 未注入 `grant_service` 的入口为 M5b 契约层隔离测试形态，保留既有当场凭证核验链；生产装配链（`context.attach_protected_entry`）必然注入服务。该形态不代表生产放行。 |

## 八、停等声明

- 本轮完成 D4 入口侧编码接线、定向与全量回归；**不代表 D4 已验收通过**，须经独立复核确认接线结构、映射语义与测试覆盖后再行验收。
- 未接真实云盘、未写正式库 / 正式资料、未触发批量上传 / 重扫、未触碰缤纷云；未启动 D5–D7。
