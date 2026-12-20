# 批次 D · D4 执行入口复核审计报告（R-1 / R-2 / R-3 定向复核）

- 版本：D4 第一步·只读复核稿（待独立复核通过后再进入接线编码）
- 日期：2026-12-20
- 范围：NCM 2.0 本地代码 `<ncm2_root>`；隔离临时库 / `tmp_path` 测试；不连接真实云盘，不写正式库与正式资料目录
- 本轮边界：**未修改任何生产源码、未修改测试、未改动装配顺序、未触发云端操作**；本报告所有结论均来自当前源码实测与现有测试运行结果
- 与旧稿关系：`stage2d-impl_D4_执行入口接线审计报告.md`（2026-12-19）为方案初版；本稿按任务书 R-1 / R-2 / R-3 三个聚焦问题重做只读核对，行号、字段、测试名以当前源码为准

---

## 1. 复核目标与口径

任务书要求在接线前回答三个聚焦问题：

- **R-1**：动作类型（`Action`，11 类）与入口操作类型（`OperationKind`，5 类）的映射是否完整；是否存在遗漏、重复、默认映射错误。
- **R-2**：当前执行许可（`Permit`）是否具备持久化授权核验所需的全部字段；能否只靠 `Permit` 完成核验；重启恢复与执行许可之间是否已打通。
- **R-3**：`grant_id` 的真实来源；执行入口 / 任务记录如何持有授权引用；`context_json` / `params_json` 如何构造；是否存在调用方绕过持久化授权记录直接进入副作用的路径。

复核口径：

1. 只引用当前源码中真实存在的类、方法、字段、行号与测试名称；设计稿设想但尚未落地的内容明确标注「未实现」，不写成已具备。
2. 现有测试结果以本轮全量运行日志为准（见 §7），不以历史记录代替。
3. 不做安全结论扩张：某条链路缺少核验，只陈述「当前未接线」，不推断已被攻破；适配器物理隔离与入口内存核验的既有防护仍有效。

---

## 2. 当前授权 / 许可 / 入口对象清单（实测）

### 2.1 持久化授权记录（D3，已落地并装配）

| 项 | 位置 | 说明 |
| --- | --- | --- |
| `GrantService` | `src/ncm2/security/grant_service.py` | 授权状态机、绑定核验、一次性原子占用、重启失效 |
| `GrantRecord`（只读视图） | `grant_service.py` L135–161 | 绑定要素视图 |
| `GrantObject` | `grant_service.py` L123–131 | book_id / file_id / object_hash / size / version_snapshot |
| `auth_grants` 表 | `src/ncm2/library/orm.py` L160–192 | 授权主表 |
| `auth_grant_objects` 表 | `orm.py` L195–211 | 绑定对象明细（一对多） |
| 启动恢复装配 | `src/ncm2/context.py` L44–53 `attach_grant_service`；`src/ncm2/ui/app.py` L47 | 数据库装配后先实例化授权服务并 `recover_after_restart()`，恢复成功后再挂受控槽位 |

`GrantService` 已暴露的核验 / 占用方法（真实签名）：

- `verify(grant_id, *, task_id, objects, action, scope, target_drive, target_path, param_digest, preview_digest, now=None)` — `grant_service.py` L392 起
- `consume(grant_id, *, task_id, objects, action, scope, target_drive, target_path, param_digest, preview_digest, now=None)` — `grant_service.py` L424 起
- 绑定逐项核验：`_check_bindings` — `grant_service.py` L633–666
- 重启恢复：`recover_after_restart` — `grant_service.py` L496 起

### 2.2 当场执行许可（M5b 内存，已落地）

| 项 | 位置 | 说明 |
| --- | --- | --- |
| `Permit` | `src/ncm2/security/permit.py` L74–101 | 进程内单次许可；核验状态只在内存 |
| `OperationKind` | `permit.py` L36–43 | 5 类入口操作类型 |
| `PermitIssuer` | `src/ncm2/security/issuer.py` | 签发 / 复核 / 撤销；进程内随机 HMAC 秘密 |
| `SecurityContext` | `src/ncm2/security/sec_context.py` | 当前模式 / 授权等级上下文；`current()` L77–89，`snapshot()` L102–122 |
| `ProtectedOperationEntry` | `src/ncm2/security/entry_point.py` | 执行入口；`issue_permit` L156–175，`execute` L117–150 |

### 2.3 准入闸门（D2 骨架，已编码，未接装配链）

| 项 | 位置 | 说明 |
| --- | --- | --- |
| `PolicyGate` / `PolicyDecision` | `src/ncm2/security/policy_gate.py` L91–413 | 模式 × 类别 × 动作 × 范围默认判定；不产生副作用 |
| `Action` / `Category` / `Scope` / `Source` / `Mode` | `src/ncm2/security/policy.py` L42–81 | 准入侧枚举与默认矩阵 |
| `ContextProvider` / `ContextSnapshot` / `LocalModeProvider` | `src/ncm2/security/context_provider.py` L51–135 | 上下文提供者契约与内存实现 |

> 实测：`PolicyGate`、`ContextProvider` 未被 `context.py` / `app.py` 装配调用；入口当前仍由 `SecurityContext(mode="local", authorization="rw")` 固定上下文（`context.py` L71）。

---

## 3. R-1 复核：Action（11 类）↔ OperationKind（5 类）映射完整性

### 3.1 两侧枚举实测

**入口操作类型 `OperationKind`（`permit.py` L36–43），5 类：**

| 成员 | value | 入口分发位置（`entry_point.py`） |
| --- | --- | --- |
| `READ_ONLY_QUERY` | `read_only_query` | L229 只读查询 |
| `METADATA_WRITE` | `metadata_write` | L233 元数据写 |
| `WRITE` | `write` | L253 本地写 |
| `DESTRUCTIVE` | `destructive` | L265 本地删除/替换 |
| `REMOTE_DOWNLOAD` | `remote_download` | L279 **本批未开放，拒绝** |

**准入动作 `Action`（`policy.py` L42–58），11 类：**

| 成员 | value | 归属类别（`action_category` L103–111） |
| --- | --- | --- |
| `READ_LOCAL` | `read_local` | LOCAL |
| `METADATA_WRITE` | `metadata_write` | LOCAL |
| `LOCAL_WRITE` | `local_write` | LOCAL |
| `LOCAL_DESTRUCTIVE` | `local_destructive` | LOCAL |
| `CLOUD_READ` | `cloud_read` | CLOUD |
| `CLOUD_UPLOAD` | `cloud_upload` | CLOUD |
| `CLOUD_DOWNLOAD` | `cloud_download` | CLOUD |
| `DOWNLOAD_BAIDU` | `download_baidu` | CLOUD |
| `CLOUD_SYNC` | `cloud_sync` | CLOUD |
| `CLOUD_MOVE` | `cloud_move` | CLOUD |
| `CLOUD_DELETE` | `cloud_delete` | CLOUD |

### 3.2 映射代码现状

**结论：当前不存在 Action → OperationKind 的显式映射表。**

- `policy.py` L16 注释明确：「动作与既有 `OperationKind` 的映射在 D4 入口要素扩展阶段接入」。
- 业务调用点（`writer.py` L171、L300；`archive_service.py` L248、L266）直接向 `issue_permit` 传 `OperationKind` 成员，不经过 `Action`；准入侧 `PolicyGate.decide` 只在 `Action` 层判定，两侧目前不互通。

### 3.3 遗漏 / 重复 / 默认映射核对

| 核对项 | 实测结论 |
| --- | --- |
| 未知 `Action` 准入 | 拒绝：`policy_gate.py` L166–173，枚举解析失败返回 `CODE_UNKNOWN_ACTION`，不回退宽松默认 |
| 未知 `OperationKind` 执行 | 拒绝：`entry_point.py` L278–281，未匹配到的远端操作归入「本批未开放」拒绝 |
| 重复映射 | 无映射表，不存在重复映射；但也不存在显式去重约束 |
| 未知操作默认放行 | 未观察到放行路径：准入未知枚举拒绝；执行未开放操作拒绝 |
| 云端动作落地 | 5 类云端 `Action` 在入口侧无已开放适配器；`REMOTE_DOWNLOAD` 及其余远端写/删/同步/移动本批拒绝 |

### 3.4 建议映射（方案建议，待独立复核拍板，非已实现）

本地 4 类与既有 4 类本地 `OperationKind` 一一对应；云端 6 类本批仅做类型定位，执行侧维持拒绝：

| Action | 建议 OperationKind | 执行侧处置（本批） |
| --- | --- | --- |
| `READ_LOCAL` | `READ_ONLY_QUERY` | 本地只读，可落地 |
| `METADATA_WRITE` | `METADATA_WRITE` | 本地元数据写，可落地 |
| `LOCAL_WRITE` | `WRITE` | 本地写，可落地 |
| `LOCAL_DESTRUCTIVE` | `DESTRUCTIVE` | 本地删除/替换，可落地 |
| `CLOUD_READ` | `READ_ONLY_QUERY`（定位） | 远端只读，适配器未开放，拒绝 |
| `CLOUD_UPLOAD` | 远端写（无对应已开放 `OperationKind`） | 拒绝 |
| `CLOUD_DOWNLOAD` / `DOWNLOAD_BAIDU` | `REMOTE_DOWNLOAD`（定位） | 拒绝 |
| `CLOUD_SYNC` / `CLOUD_MOVE` / `CLOUD_DELETE` | 远端副作用（无对应已开放 `OperationKind`） | 拒绝 |

> R-1 待拍板：云端动作是否在本批预留独立 `OperationKind`，还是统一归入「未开放远端」拒绝类；映射表归属模块（准入闸门 or 入口）。

---

## 4. R-2 复核：Permit 字段完整性与重启恢复打通情况

### 4.1 Permit 现有字段（`permit.py` L84–100）

| 字段 | 类型 / 取值 | 说明 |
| --- | --- | --- |
| `permit_id` | str | 许可实例 ID |
| `subject` | str | 操作对象 |
| `operation` | `OperationKind` | 入口操作类型（5 类） |
| `mode` / `authorization` | str | 签发时固化的模式 / 授权等级 |
| `target` | str | 单个目标 |
| `scope` | str | 范围 |
| `task_id` | str \| None | 绑定任务 |
| `object_hash` | str \| None | 对象哈希 |
| `issued_at` / `expires_at` | datetime | 签发 / 过期 |
| `max_uses` / 运行态 `uses_remaining` | int | 次数与剩余 |
| `issuer_ref` | str | 签发器身份 |
| `integrity_tag` | str | 进程内 HMAC 完整性凭证 |
| `status` | `PermitStatus` | **仅内存运行态**（`permit.py` L55–60） |

### 4.2 相对持久化授权记录缺失的绑定项

对照 `GrantRecord`（`grant_service.py` L135–161）与 `_check_bindings`（L633–666）实际核验项，`Permit` **缺失**以下持久化授权绑定要素：

| 缺失绑定项 | 持久化记录位置 | 核验用途 |
| --- | --- | --- |
| `grant_id` | `GrantRecord.grant_id` L138 | 定位持久化授权记录；`Permit` 无此字段 |
| `category`（LOCAL/CLOUD） | L140 | 类别归属核对 |
| `source`（DEFAULT/EXCEPTION/CONFIRMED） | L142 | 授权通道核对 |
| `lifecycle`（ONCE/TASK/TTL） | L143 | 生命周期核对 |
| `target_drive` / `target_path` | L145–146 | 目标云盘 / 路径核对；`Permit` 仅单个 `target` |
| 对象 `size` / `version_snapshot` | `GrantObject` L130–131；明细行 `orm.py` L209–210 | 对象快照漂移核对 |
| `preview_digest` | L155 | 预览快照摘要核对 |
| `param_digest` | L156 | 执行参数规范化摘要核对 |
| `action`（11 类） | L141 | 准入动作核对；`Permit.operation` 仅 5 类 |

### 4.3 能否只靠 Permit 完成核验

**不能。** 实测：

1. `Permit` 的完整性凭证只覆盖其自身字段（`permit.py` `integrity_payload()`），不包含上表持久化绑定项；缺失项无法在 `Permit` 内自证。
2. `Permit` 核验状态只存内存 `_state`，不落库；进程重启后内存 `Permit` 不存在，无法从记录恢复一张许可。
3. 持久化授权的重启恢复由 `GrantService.recover_after_restart()` 承担：未消费的 `ISSUED` 一次性授权重启后转 `EXPIRED`，不复用、不自动重放（`grant_service.py` L496 起；装配见 `context.py` L44–53）。**该恢复链路与 `Permit` 尚未打通**：入口侧不引用持久化记录，重启后既不会回填 `Permit`，也不会在执行前回查记录状态。

### 4.4 R-2 建议口径（待复核拍板）

核验直接对 `GrantRecord` 逐项比对（沿用 D3 `_check_bindings` 已落地的口径与负向测试），`Permit` 只保留入口内单次要素，**不把持久化绑定项整体镜像进 `Permit`**；持久化状态机、摘要、对象明细以 `GrantService` / 授权表为准。

---

## 5. R-3 复核：grant_id 来源、授权引用持有与绕过路径

### 5.1 grant_id 真实来源

- 授权记录 `grant_id` 由 `GrantService.submit_request()` 内部 `uuid.uuid4().hex` 生成（`grant_service.py` L265），落 `auth_grants.grant_id`（`orm.py` L169）。
- 当前**没有任何业务路径把 `grant_id` 传入执行入口**：
  - `PermitIssuer.issue_permit` 入参（`issuer.py` L48–59）不含 `grant_id`；
  - `Permit` 结构体不含 `grant_id`（见 §4.1）；
  - `ProtectedOperationEntry.issue_permit`（`entry_point.py` L156–175）透传上述入参，亦不接收 `grant_id`。

### 5.2 任务记录中的授权引用构造

- `TaskRecord` 预留 `params_json`（`models.py` L44）与 `context_json`（`models.py` L45）两个 JSON 文本字段。
- 实测当前**无代码向 `context_json` 写入 `grant_id` 或任何授权引用**；任务执行侧从 `params_json` 读执行参数（`archive_service.py` L546）。
- `GrantService` 记录可带 `task_id`（`orm.py` L179），用于「授权不跨任务复用」核验（`grant_service.py` L653–654）；但任务记录侧目前不回存这个绑定。

### 5.3 绕过持久化授权记录进入副作用的现存路径

实测存在逻辑直连路径（适配器物理隔离仍在，见 §6）：

| 调用点 | 签发 | 执行 | 路径 |
| --- | --- | --- | --- |
| 元数据写 | `writer.py` L171–177 | `writer.py` L187–190 | 直接 `issue_permit(OperationKind.METADATA_WRITE, …)` → `execute`，全程不经 `GrantService` |
| 本地写/整理 | `writer.py` L300 | `writer.py` L314 | 同上 |
| 归档读 | `archive_service.py` L248 | `archive_service.py` L252 | 同上 |
| 归档写/替换 | `archive_service.py` L266 | `archive_service.py` L270 | 同上 |

即：当前执行入口只核验内存 `Permit`（签发器复核 + 上下文 + `permit.check`，`entry_point.py` L181–194），**未在执行前核验持久化授权记录，也未在副作用前做持久化占用**。调用方可不经授权请求 → 预览固化 → 确认签发流程，直接进入本地副作用。

### 5.4 R-3 建议口径（待复核拍板）

- `grant_id` 仅作为定位持久化记录的句柄传入入口；核验仍以 `GrantRecord` 绑定项为准，不把 `grant_id` 本身当作授权结论。
- `context_json` 由可信执行上下文规范化构造（任务 ID、对象集合、摘要等），与记录逐项比对；参数载荷不携带「已授权」结论；摘要 / 对象集合被篡改即判 `DENIED`。
- 任务恢复时按 `task_id` / `grant_id` 回查记录状态，不重新生成预览或快照（沿用 `archive_service.py` L539 注释口径）。

---

## 6. 适配器物理隔离现状（既有防护，未退化）

- 适配器仅在 `ProtectedOperationEntry` 内部实例化（`entry_point.py` L71、L72、L79），业务层不直接持有适配器实例。
- 任务中心不依赖适配器：`tests/test_task_entry_integration.py::test_task_center_does_not_depend_on_adapters` 静态约束。
- 入口对外不暴露装配能力 / 组装令牌；既有攻击链负向用例见 §7 测试盘点。
- 本轮未发现适配器被业务层直接 import 或实例化的新路径。

> 注意区分：§5.3 是「内存许可直签进入副作用」的**逻辑接线缺口**，不等于适配器可被物理绕过；物理隔离仍由既有 M5b 防护承担。

---

## 7. 现有测试盘点与基线结果

### 7.1 基线运行结果（本轮全量）

- 命令：`pytest tests/ -q`（隔离临时库 / `tmp_path`，`QT_QPA_PLATFORM=offscreen`）
- 结果：**406 passed, 1 skipped**（22.98s），无失败
- 日志：`docs/stage2d_D4_pytest_result_baseline.txt`

### 7.2 覆盖盘点（按测试文件）

| 测试文件 | 覆盖范围 | D4 缺口相关性 |
| --- | --- | --- |
| `test_grant_service.py` | 授权状态机、`verify`/`consume` 全绑定项负向（action/scope/task_id/drive/path/param/preview/对象集合/hash/version）、并发占用、重启失效、完整性篡改 | 服务层核验已覆盖；**入口层未接该服务** |
| `test_zzz_grant_startup_wiring.py` | 完整装配路径重启失效、槽位受控注册、恢复失败失败关闭、二次装配幂等 | 启动恢复已覆盖；**执行层挂钩未覆盖** |
| `test_entry_point.py`（40+ 用例） | 内存 `Permit` 链：无许可/伪造/篡改/跨签发器/复用/对象变化/并发/上下文不可用/模式切换失效 | 内存许可安全已覆盖；**无持久化授权记录核验** |
| `test_policy_gate.py`（39 用例） | 准入矩阵、未知枚举拒绝、例外通道硬约束、上下文不可用、ro 门槛 | 准入侧 `Action` 判定已覆盖；**Action→OperationKind 映射未覆盖** |
| `test_task_entry_integration.py` | 任务→入口集成、适配器不直连约束 | 集成仍走内存许可；**无 `grant_id`/`context_json` 接线断言** |
| `test_permit.py` | 许可字段、完整性凭证、状态机 | `Permit` 自身；持久化绑定项缺失见 §4.2 |
| 其余（archive/writer/hash/pathguard/task/recovery/ui 等） | 既有 M5b/M6 行为回归 | 与 D4 接线无直接关系 |

### 7.3 D4 待实施测试（本批不编码，仅登记矩阵，见配套测试矩阵文档）

- Action / OperationKind 全量映射正向 + 未知枚举负向；
- 执行入口经 `GrantService` 核验的真实应用接线（非 Mock 单元）；
- `grant_id` 来源 / `context_json` 一致性 / 跨任务拒绝；
- 副作用前二次核验、重复与并发占用、重启恢复在入口层的集成断言；
- 未授权时底层适配器无实际副作用的接线断言。

---

## 8. 未覆盖项与诚实边界

1. 本报告未连接真实云盘；云端适配器行为不在本轮复核范围。
2. `PolicyGate` / `ContextProvider` 的装配接入属 D2 收尾，与 D4 接线相互独立，本报告只记录现状，不在本轮实施。
3. 待拍板参数（沿用 D3 Open Issues）：例外对象上限（默认 20）、审计事件留存（建议 180 天）、字段脱敏清单、模式配置落点、长期密钥方案——本批不擅自定值。
4. 审计事件落表写入、脱敏与受控审计视图归 D6；本批 `security_audit_events` 仅建表（`orm.py` L214–234），无写入路径。
5. 本稿为只读复核材料；在独立复核通过、R-1/R-2/R-3 口径拍板前，不进入生产源码 / 测试修改。
