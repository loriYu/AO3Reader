# 批次 D · D4 GrantService 接线方案（R-1 / R-2 / R-3 复核落地稿）

- 版本：D4 第一步·方案复核稿（待独立复核通过后再进入编码）
- 日期：2026-12-20
- 配套：`stage2d-impl_D4_R1R2R3_执行入口复核审计报告.md`（现状证据）、`stage2d-impl_D4_R1R2R3_测试矩阵与基线结果.md`（测试与基线）
- 与旧稿关系：原则与核验链沿用 `stage2d-impl_D4_GrantService接线方案与测试矩阵.md`（2026-12-19）；本稿只按当前源码实测行号更新注入点、最小 diff 与 R-1/R-2/R-3 决策建议，不重复旧稿已成立的原则
- 边界：本稿不修改生产源码、不修改测试、不连真实云盘；方案未复核通过前不进入编码

---

## 1. 接线目标（沿用旧稿九条原则）

执行入口不得仅凭 `Source.EXCEPTION` 或准入 `ALLOWED` 判断授权有效；准入结论不替代执行层当场核验。执行前必须重新核验真实持久化授权记录（`GrantService`），不采信业务层传入的「已授权」结论；绑定要素逐项比对；副作用发生前再次核验；占用与执行结果分离；终态授权不可复用；缺失 / 过期 / 篡改 / 漂移 / 绑定不一致一律拒绝。

---

## 2. 实测装配现状（接线前基线，行号以当前源码为准）

| 环节 | 现状位置 | 现状 |
| --- | --- | --- |
| 数据库装配 | `context.py` `attach_database` | 既有 |
| 授权服务装配 | `context.py` L44–53 `attach_grant_service`；`app.py` L47 | 已先 `recover_after_restart()` 再挂受控槽位 |
| 入口装配 | `context.py` L55–67 `attach_protected_entry`；`app.py` L48 | 入口构造**未接收** `GrantService` |
| 入口构造签名 | `entry_point.py` L45–53 | 入参为 adapters / issuer / context / guard / hash / target_lock，无授权服务槽位 |
| 入口核验链 | `entry_point.py` L181–194 | 仅 `issuer.verify` + 上下文 + `permit.check`，无持久化记录核验 |
| 编排直签路径 | `writer.py` L171/L187、L300/L314；`archive_service.py` L248/L252、L266/L270 | 不经 `GrantService` 直接签内存许可进副作用 |
| 任务参数 | `models.py` L44 `params_json`、L45 `context_json` | `context_json` 预留，当前未写授权引用 |

---

## 3. R-1 落地决策建议：Action ↔ OperationKind 映射

### 3.1 落点建议

- 映射归属：在准入闸门 `policy.py` 侧新增纯函数（如 `action_to_operation_kind(action) -> OperationKind | None`），准入判定与入口分发共用同一映射，避免两侧各写一份产生漂移。
- 不可映射的 `Action` / 未知枚举：返回 `None` → 入口 `DENIED`，不回退宽松默认（对齐旧稿 §四）。
- 本地 4 类映射到既有 4 类本地 `OperationKind`；云端 6 类本批仅做类型定位，分发维持「本批未开放」拒绝。

### 3.2 建议映射表（待复核拍板）

| Action（`policy.py` L42–58） | 建议 OperationKind（`permit.py` L36–43） | 本批分发处置 |
| --- | --- | --- |
| `READ_LOCAL` | `READ_ONLY_QUERY` | 本地只读，可落地 |
| `METADATA_WRITE` | `METADATA_WRITE` | 本地元数据写，可落地 |
| `LOCAL_WRITE` | `WRITE` | 本地写，可落地 |
| `LOCAL_DESTRUCTIVE` | `DESTRUCTIVE` | 本地删除/替换，可落地 |
| `CLOUD_READ` | `READ_ONLY_QUERY`（定位） | 远端只读，适配器未开放，拒绝 |
| `CLOUD_UPLOAD` | 远端写（无已开放 OperationKind） | 拒绝 |
| `CLOUD_DOWNLOAD` / `DOWNLOAD_BAIDU` | `REMOTE_DOWNLOAD`（定位） | 拒绝 |
| `CLOUD_SYNC` / `CLOUD_MOVE` / `CLOUD_DELETE` | 远端副作用（无已开放 OperationKind） | 拒绝 |

### 3.3 待拍板

- 云端动作是否为本批预留独立 `OperationKind` 成员，还是统一归入「未开放远端」拒绝类；
- 映射函数与 `PolicyGate`  decide 结果的衔接方式（准入结论仍不替代执行核验）。

---

## 4. R-2 落地决策建议：核验对 GrantRecord，不扩展 Permit

### 4.1 结论建议

- **不把持久化绑定项整体镜像进 `Permit`**。入口核验直接对 `GrantRecord` 逐项比对，沿用 D3 `_check_bindings`（`grant_service.py` L633–666）已落地的口径与负向测试。
- `Permit` 只保留入口内单次要素（操作 / 目标 / 对象 / 入口身份 / 一次性次数），作为入口内部当场凭证；持久化状态机、摘要、对象明细以 `GrantService` / 授权表为准。

### 4.2 重启恢复与执行许可的打通口径

- 持久化授权的重启失效继续由 `GrantService.recover_after_restart()`（`grant_service.py` L496 起）承担：未消费 `ISSUED` 重启后转 `EXPIRED`，不复用、不自动重放。
- D4 接线后，入口执行前回查记录状态；重启后内存 `Permit` 不存在时，以持久化记录状态为准，不在入口侧回填一张「恢复出来的许可」。
- 占用成功（`CONSUMED`）后副作用失败：授权保持 `CONSUMED`，不回滚、不复用；执行结果记 `task_results`，经 `grant_id` / `task_id` 关联，不回写授权成功态。

### 4.3 待拍板

- 若复核认为当场凭证仍需携带 `task_id` 以外的少量持久化要素（如对象集合摘要），需明确字段清单与双写一致性校验方式；本稿默认不扩展。

---

## 5. R-3 落地决策建议：grant_id 来源与 context_json 构造

### 5.1 grant_id 持有

- `grant_id` 真实来源：`GrantService.submit_request()` 内部 `uuid4().hex`（`grant_service.py` L265），落 `auth_grants.grant_id`（`orm.py` L169）。
- D4 接线后：业务编排 / handler 把 `grant_id` 作为句柄传入入口；`grant_id` **仅用于定位持久化记录**，不构成授权结论。核验仍以记录绑定项与当前快照比对为准。
- 入口侧在 `verify` 阶段以 `grant_id` 取记录；记录缺失 / 状态不符 / 完整性失败即 `DENIED`。

### 5.2 context_json 构造口径

- `params_json`（`models.py` L44）：承载执行对象与参数（book_id/file_id、操作参数、规范化前原值）。
- `context_json`（`models.py` L45）：承载授权引用与执行上下文——`grant_id`、`task_id`、对象集合摘要、参数 / 预览摘要引用；由可信执行上下文规范化构造，不由调用方自由拼装。
- 篡改口径：`context_json` 中 `grant_id`、对象集合或摘要被改动，核验按记录与当前快照比对失败即 `DENIED`；参数载荷不携带「已授权」结论。
- 任务恢复：按 `task_id` / `grant_id` 回查记录状态，不重新生成预览或快照（对齐 `archive_service.py` L539 口径）。

### 5.3 待拍板

- 授权请求 → 预览固化 → 确认签发的 UI 与任务提交流程在 D4 / D5 的分工（D4 先打通入口与任务链持有引用；提交流程可视化归后续）；
- `context_json` 字段命名与摘要口径（与 `param_digest` / `preview_digest` 对齐）。

---

## 6. 最小 diff 清单（编码阶段执行，本稿不落地）

| 模块 | 方法 / 位置 | 改动类型 | 说明 |
| --- | --- | --- | --- |
| `security/entry_point.py` | 构造 `__init__` L45–53 | 增量注入 | 新增 `grant_service` 可选槽位；未注入且受保护写 / 副作用触发时 fail-closed |
| `security/entry_point.py` | `execute` L117–150 / 核验段 L181–194 | 增量插入 | 持久化记录 `verify` → 绑定逐项比对 → 既有内存许可核验；顺序不重排既有步骤 |
| `security/entry_point.py` | 副作用前（目标锁内、适配器调用前） | 增量插入 | 二次核验：重读上下文、重查记录状态、对象快照一致性；失败不分发副作用 |
| `security/entry_point.py` | 占用段 | 增量接入 | 副作用前 `GrantService.consume(...)` 原子占用；`rowcount != 1` 判并发 / 已占用 |
| `security/policy.py` | 新增映射函数 | 新增 | `Action → OperationKind | None`；不可映射拒绝 |
| `context.py` | `attach_protected_entry` L55–67 | 增量传参 | 把已装配的 `grant_service` 传入入口；装配顺序保持 DB → grant_service → entry |
| `library/writer.py` | L171/L187、L300/L314 | 收紧 | 直签路径改为仅经授权记录核验通过后由入口内部签发；不在业务层自造可信许可 |
| `library/archive_service.py` | L248/L252、L266/L270、L546 | 收紧 + 接线 | 同上；任务侧从 `context_json` 取 `grant_id`，`params_json` 取对象 / 参数 |
| `tasks/models.py` | L45 `context_json` | 字段口径明确 | 预留结构写入授权引用与上下文；不新增表结构迁移（D4 不扩 schema） |

> 不改动：D3 授权状态机、`GrantService` 既有核验 / 占用逻辑、适配器物理隔离、既有 M5b/M6 行为；不引入对真实云盘的访问。

---

## 7. 核验链顺序（目标态，在既有链内增量插入）

1. 调用要素非空校验：`grant_id`、任务 / 对象 / 动作 / 目标快照齐备；缺失即 `DENIED`。
2. **持久化记录只读核验（新增）**：`GrantService.verify(...)` —— 记录存在、状态 `ISSUED`、未消费 / 撤销 / 过期 / 漂移；完整性通过；逐项绑定 task_id、对象集合、action、scope、target_drive、target_path、param_digest、preview_digest。
3. 上下文快照核对（既有）：独立读取当前模式 / 授权等级，与记录绑定快照比对；不可用保守拒绝。
4. 动作映射（新增）：`Action → OperationKind`；无法映射即 `DENIED`。
5. 对象预检查（既有）：路径守卫解析 + 当前对象哈希 / 大小复核。
6. 目标锁（既有）：同一目标串行。
7. **副作用前二次核验（新增）**：重读上下文；重查记录未被撤销 / 过期 / 漂移；对象哈希 / 版本仍与快照一致。
8. **持久化记录原子占用（新增，副作用前）**：`GrantService.consume(...)` 条件更新；仅 `ISSUED` 且 `uses_remaining > 0` 可占用。
9. 当场单次凭证（既有）：入口内部签发；业务层不自行构造可信许可 / 票据。
10. 分发内部适配器（既有）；结果按 `SUCCESS / DENIED / FAILED / UNCERTAIN` 分级返回。

> 步骤 2 为只读核验；步骤 8 为副作用前原子占用。占用成功仅表示授权已被本次占用，不代表副作用已落定。

---

## 8. 失败关闭（fail-closed）清单

- 授权服务未装配 / 记录不可读：受保护写与副作用拒绝，不降级为「无记录即放行」；只读路径按 §9 界定，不被未装配阻塞。
- 上下文不可用 / 提供者异常：拒绝（既有口径）。
- 完整性校验失败 / 签发身份不符 / 跨签发器复用：拒绝。
- Action↔OperationKind 无法映射：拒绝。
- 记录已消费 / 已撤销 / 已过期 / 已漂移 / 已拒绝：拒绝。
- 适配器未装配 / 票据非法：拒绝（既有）。

异常分类：授权侧终态转换（`REJECTED / REVOKED / EXPIRED / MISMATCH`）经 `GrantService` 受控方法写入；入口层只记录拒绝原因，不直接改写授权表状态。

---

## 9. 只读动作分层（沿用旧稿 §五）

- 不占写授权：本地浏览 / 搜索 / 筛选 / 详情 / 校验查看（`READ_LOCAL`）、无状态纯只读哈希计算（`HashService`，路径先经 `PathGuard`）、台账只读查询（`LibraryReader`）。
- 占授权记录：本地元数据写、本地可逆写入、本地不可逆副作用，以及后续开放的远端写 / 删 / 同步 / MOVE / 下载落地。
- 云端只读（`CLOUD_READ`）：与本地只读分开归类；适配器与上下文提供者落地前按矩阵保守处理。

---

## 10. 不越界边界与待拍板汇总

### 10.1 本轮不做

- 不接真实云盘、不上传 / 下载 / MOVE / DELETE / 覆盖；
- 不改 D3 状态机与既有 `GrantService` 核验逻辑；
- 不扩 schema、不做跨进程 / 跨端授权（OI-4 未验证，归后续并发 / 凭据专题）；
- 不落审计事件写入（归 D6）；
- 不清理旧 WebDAV 兼容代码（1.0 边界，与 2.0 无关）。

### 10.2 待复核拍板

| 编号 | 事项 | 默认建议 |
| --- | --- | --- |
| R-1 | Action→OperationKind 映射语义与云端动作归类 | 本地 4 类映射既有 4 类；云端本批定位拒绝 |
| R-2 | `Permit` 字段是否扩展 | 不扩展，核验对 `GrantRecord` |
| R-3 | `grant_id` 来源与 `context_json` 构造 / 任务链分工 | grant_id 仅作句柄；context_json 规范化承载授权引用 |
| R-4 | 只读动作授权边界 | 本地只读不占写授权；云端只读单列保守处理 |
| R-9 | 授权服务未装配时只读路径不受阻塞 | fail-closed 仅约束写 / 副作用 |
| R-10 | 既有内存许可直签路径收紧 | D4 编码阶段改为入口内部签发 |

### 10.3 停等声明

本稿为方案复核材料；独立复核通过、R-1/R-2/R-3 口径拍板前，不进入生产源码 / 测试修改，不宣布 D4 通过，不关闭批次 D，不启动 D5–D7。
