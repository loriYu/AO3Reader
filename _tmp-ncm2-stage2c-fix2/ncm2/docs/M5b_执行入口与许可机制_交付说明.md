# M5b 统一副作用执行入口及许可机制 · 交付说明

基线：r5b 第一批架构方案
模块：M5b（统一执行入口 + 许可签发/验证/消费/撤销/失效 + 适配器侧二次验证）
阶段：第一批基础层 · 隔离工程 `F:\NCM\ncm2\`，分支 `feat/ncm2-base`
状态：编码与专项测试完成，待技术督导代码审查与安全边界验收

> 本说明只覆盖 M5b 实现与交付物；不重新展开已通过的架构原则。许可持久化表结构、
> 字段、授权模型细化归 04 专题；正式库迁移归 02 专题；任务并发上限归 03 专题。

---

## 1. 修改文件清单及职责说明

### 1.1 新增文件

| 文件 | 职责 |
| --- | --- |
| `src/ncm2/security/issuer.py` | 受控许可签发器 `PermitIssuer`：唯一合法许可来源；固化运行模式与授权范围（调用方不可扩大）；打可信签发标记；支持撤销与撤销查询；内存最小实现，持久化空间预留给 04 专题。 |
| `src/ncm2/security/result.py` | 执行结果分级 `Outcome`（SUCCESS / DENIED / FAILED / UNCERTAIN）与 `ExecutionResult` 数据类及四类工厂方法、`ok` 属性。 |
| `src/ncm2/security/entry_point.py` | 统一执行入口 `ProtectedOperationEntry`：内部持有守卫/哈希/本地网关/归档/签发器；统一完成许可存在性与真伪校验 → 要素校验 → 执行前路径与对象复核（TOCTOU）→ 原子消费 → 分发内部适配器 → 结果分级返回。 |
| `tests/test_entry_point.py` | M5b 专项测试（16 个用例，覆盖无许可/伪造/对象不符/操作不符/过期/撤销/复用/并发/适配器不可获取/直实例化/绕过/对象变化/未装配/异常中断）。 |

### 1.2 修改文件

| 文件 | 职责调整 |
| --- | --- |
| `src/ncm2/security/permit.py` | 新增可信签发常量 `TRUSTED_ISSUER`、`issued_by` 字段与 `is_trusted()`；许可实例级 `RLock`，消费的校验与扣减在同一把锁内完成（原子消费、防并发竞态）。 |
| `src/ncm2/security/errors.py` | 新增 `AdapterNotAssembledError`：适配器未经入口合法装配时拒绝执行受保护操作。 |
| `src/ncm2/security/__init__.py` | 补充错误类导出；执行入口/签发器因层间依赖方向不在包初始化期导入，使用方从子模块直接导入（见 §3 依赖关系）。 |
| `src/ncm2/core/local_gateway.py` | 构造增加 `assembled` 装配标记；受保护方法（删除/覆盖替换）先做装配校验，再做适配器侧二次验证；二次验证口径为「装配合法 + 许可可信 + 操作类型一致」，不重复要素校验（避免与已消费许可状态冲突）。 |
| `src/ncm2/core/archive_storage.py` | 同上：装配标记 + 适配器侧二次验证；未装配归档适配器拒绝安全替换。 |
| `src/ncm2/context.py` | 对外槽位收口为 `db_session / entry / task_center`；`attach_protected_entry()` 内部装配守卫/哈希/网关/归档/签发器并收进入口，适配器不挂对外槽位。 |
| `main.py` | 装配入口由旧适配器挂载改为 `attach_protected_entry()`，打印「适配器内部持有，不对外暴露」。 |
| `tests/test_context.py` | 旧适配器槽位名更新为 entry/task_center；新增断言适配器槽位为未知槽位、取值即拒绝。 |
| `tests/test_gateway.py` / `tests/test_archive.py` | 旧手工构造许可改用受控签发器签发；fixture 传 `assembled=True`。 |

### 1.3 未改动边界

- 未新增 02–10 专题尚未批准的业务表、凭据加密、复杂业务逻辑。
- 未开放任何云端删除、覆盖、MOVE 或不可逆操作；远端写入及不可逆副作用调用即拒绝。
- 未改动正式源码、正式数据库、正式配置；开发与测试全部落在隔离目录与临时目录。

---

## 2. 唯一执行入口调用链说明

### 2.1 正常受保护操作调用链（以本地删除为例）

```
业务模块 / 任务处理器
        │  只持有 ProtectedOperationEntry 接口，不 import / 不实例化适配器
        ▼
ProtectedOperationEntry.execute(permit, operation, target, payload, ...)
        │
        ├─ 1. 许可存在性：permit 为 None → DENIED（未持有许可）
        ├─ 2. 可信签发校验：not permit.is_trusted() → DENIED（伪造许可）
        ├─ 3. 要素校验：对象 / 操作 / 目标 / 模式 / 授权 / 哈希，任一不符 → DENIED
        ├─ 4. 执行前复核：PathGuard 解析路径；存在哈希绑定时重算对象哈希比对
        │        （路径替换 / 重解析点 / 授权后对象变化 / TOCTOU）→ DENIED
        ├─ 5. 原子消费：入口锁内 check + 扣减次数；并发第二次拒绝
        ▼
内部适配器（_gateway / _archive，入口私有持有）
        ├─ 适配器侧二次验证：装配标记 + 许可可信 + 操作类型一致
        ├─ 执行实际副作用
        ▼
ExecutionResult：SUCCESS / DENIED / FAILED / UNCERTAIN
```

### 2.2 风险分层与分发口径

| 操作层 | 类型 | 入口处理 |
| --- | --- | --- |
| 只读查询 | READ_ONLY_QUERY | 目录列表、对象状态、元数据读取、只读探针；不占不可逆许可 |
| 远端下载 | REMOTE_DOWNLOAD | 本批未开放；下载落地受本地文件安全约束（后续专题） |
| 可逆写入 | WRITE | 本地可逆写入，经入口 + 许可 |
| 不可逆副作用 | DESTRUCTIVE | 删除 / 覆盖 / 归档替换 / MOVE，经入口 + 许可 + 适配器二次验证 |

- 只读接口不得包装实际写入行为；写入探针不得因名称含「检查」绕过安全执行入口。
- 结果分级：
  - **SUCCESS**：许可有效且副作用完成；
  - **DENIED**：无许可/伪造/要素不符/失效/越权，未产生副作用；
  - **FAILED**：许可有效但 IO/适配器出错；
  - **UNCERTAIN**：中断后无法确认是否落地，必须人工复核，不得当作成功。

---

## 3. AppContext 与适配器依赖关系图

```
AppContext（对外槽位）
 ├─ db_session    → Database（M1 隔离数据层）
 ├─ entry         → ProtectedOperationEntry（M5b 统一执行入口）
 └─ task_center   → （M6 预留）

ProtectedOperationEntry（私有持有，不对外暴露实例）
 ├─ _guard     : PathGuard
 ├─ _hash      : HashService
 ├─ _gateway   : LocalFileGateway   (assembled=True)
 ├─ _archive   : ArchiveStorage     (assembled=True)
 └─ _issuer    : PermitIssuer

依赖方向（单向，禁止回环）：
  业务层 ──▶ 执行入口接口 ──▶ 适配层适配器
  适配层 ──▶ security.errors / security.permit（契约与错误类型）
  security.entry_point ──▶ 适配层适配器（装配时注入）

业务层不可见：gateway / archive / guard / hash_service / backup_storage 实例；
经 AppContext.get(...) 取这些槽位会抛 KeyError（未知槽位）。
```

> 层间循环说明：`entry_point` 依赖适配层适配器，而适配层只依赖 `security.errors`、
> `security.permit` 子模块；因此 `security/__init__.py` 不在包初始化期导入
> `entry_point`，避免「包初始化 → 入口 → 适配层 → 回 security 包」的循环导入。

### 3.1 适配器不可绕过的约束落实

- 适配器构造默认 `assembled=False`；未经入口装配的适配器，受保护方法抛
  `AdapterNotAssembledError`，不执行副作用。
- 受保护操作只暴露经入口的调用面；业务层拿不到适配器引用，也无法在装配外
  构造合法装配上下文。
- 适配器侧二次验证不接受普通布尔值或可伪造的上下文标记作为授权凭证。

---

## 4. 许可签发 / 验证 / 消费 / 撤销 / 失效状态说明

### 4.1 签发

- 唯一来源：`PermitIssuer.issue(...)`；业务模块不能自行构造合法许可。
- 绑定要素：操作类型、目标对象、模式、授权范围、对象身份/版本哈希、范围、
  有效期、使用次数、关联任务。
- 模式与授权范围取签发器当前上下文，调用处不可覆盖、不可扩大授权。
- 不允许跨对象、跨操作类型复用许可。

### 4.2 验证（入口 + 适配器双层）

- 入口：存在性 → 可信签发标记 → 要素一致性 → 执行前路径/对象复核。
- 适配器：装配标记 → 许可可信 → 操作类型一致。

### 4.3 消费

- 单次许可只成功消费一次；校验与扣减在同一把锁内原子完成。
- 并发重复消费：最多一次成功，其余拒绝。
- 次数用尽置 EXHAUSTED；单次许可消费后置 CONSUMED。

### 4.4 撤销与失效

| 失效情形 | 处理 |
| --- | --- |
| 授权撤销 | `issuer.revoke(permit)` → 状态 REVOKED，入口与适配器双重拒绝 |
| 过期 | 超过 `expires_at` → 拒绝 |
| 对象哈希/目标变化 | 要素复核或执行前复核不一致 → 拒绝 |
| 切换模式 | 模式不符 → 拒绝 |
| 次数用尽 | EXHAUSTED → 拒绝 |
| 进程重启 | 内存许可不保留；重启后需重新经签发流程获取许可（持久化归 04） |

### 4.5 状态机

```
ISSUED ──消费成功(单次)──▶ CONSUMED
ISSUED ──消费成功(多次, 次数尽)──▶ EXHAUSTED
ISSUED ──撤销──▶ REVOKED
ISSUED ──过期(校验时)──▶ 拒绝（状态由校验逻辑判定）
```

---

## 5. 专项测试用例及完整测试结果

### 5.1 测试环境

- 解释器：`F:\NCM\rt\venv\Scripts\python.exe`（Python 3.13.18，pytest 9.2.0）
- 工作目录：`F:\NCM\ncm2`
- 命令：`python -m pytest tests/ -q`
- 全部用例使用隔离临时目录 / 隔离数据库，不触正式库、正式资料目录与真实云端。

### 5.2 M5b 专项用例与覆盖场景（`tests/test_entry_point.py`，16 例）

| # | 场景 | 期望结果 | 对应用例 |
| --- | --- | --- | --- |
| 1 | 无许可直接执行 | 拒绝，对象保留 | `test_no_permit_rejected` |
| 2 | 伪造许可（手工构造、不可信签发） | 拒绝，对象保留 | `test_forged_permit_rejected` |
| 3 | 许可绑定对象不一致 | 拒绝，对象保留 | `test_subject_mismatch_rejected` |
| 4 | 许可绑定操作不一致 | 拒绝，对象保留 | `test_operation_mismatch_rejected` |
| 5 | 许可过期 | 拒绝，对象保留 | `test_expired_permit_rejected` |
| 6 | 许可撤销 | 拒绝，对象保留 | `test_revoked_permit_rejected` |
| 7 | 同一许可重复使用 | 第二次拒绝 | `test_single_permit_reuse_rejected` |
| 8 | 并发重复消费（8 线程） | 成功 ≤1，其余拒绝 | `test_concurrent_consume_at_most_one_success` |
| 9 | 业务模块直接获取适配器 | 不可行（无公开适配器属性/槽位） | `test_entry_does_not_expose_adapter_instances` |
| 10 | 直接实例化适配器执行受保护操作 | 拒绝（未装配） | `test_direct_instantiated_adapter_rejects_destructive` |
| 11 | 绕过统一入口调用底层方法 | 适配器侧拒绝 | `test_bypass_entry_adapter_call_rejected` |
| 12 | 授权后目标对象发生变化 | 拒绝，对象保留 | `test_object_changed_after_grant_rejected` |
| 13 | 归档适配器未合法装配 | 拒绝执行 | `test_unassembled_archive_adapter_rejects` |
| 14 | 未预期异常中断 | 归 UNCERTAIN，不冒充成功 | `test_unexpected_exception_is_uncertain` |
| 15 | 经入口写入 + 只读回读成功 | SUCCESS | `test_write_and_read_via_entry` |
| 16 | 经入口删除成功 | SUCCESS，目标不存在 | `test_delete_via_entry_success` |

### 5.3 全量回归结果

```
84 passed, 1 skipped in 1.06s
```

- 1 skipped 为符号链接创建受环境权限限制自动跳过（与 M5b 无关）。
- M5b 新增 16 个入口专项用例；基线为 68 passed / 1 skipped。

### 5.4 可运行阶段版本验证

- 隔离环境启动 `main.py` 正常退出（退出码 0），装配隔离数据库与统一执行入口。
- 启动产物仅落在 `F:\NCM\data_ncm2\`；正式库 `library.db` LastWriteTime 未被本轮更新。

---

## 6. 绕过路径专项审查结果

| 绕过路径 | 审查结论 |
| --- | --- |
| 业务模块直接持有 Gateway/Archive 实例 | 不可行：适配器不挂对外槽位，入口属性私有；`get()` 未知槽位抛 KeyError |
| 业务模块自行实例化适配器 | 可行实例化，但受保护方法因 `assembled=False` 抛 `AdapterNotAssembledError` |
| 拿到适配器引用后无许可调用 | 适配器侧二次验证：无许可 / 不可信许可 / 操作不符均拒绝 |
| 以布尔标记或上下文标记冒充授权 | 不被接受；授权依据是可信签发许可 + 装配标记 |
| 只读接口夹带写入 | 只读分发不触发写适配器；写入探针不得借「检查」名义绕过入口（后续专题补用例） |
| 路径替换 / 重解析点 / TOCTOU | 执行前经 PathGuard 复核；哈希绑定对象重算比对，变化即拒绝 |
| 并发重复消费 | 入口锁内原子消费，最多一次成功 |

> 审查方式：调用链静态核查 + 上述专项用例动态验证。Python 私有属性在运行时
> 仍可经 `_` 前缀访问，真正的不可行依赖「不向业务层传递适配器引用 + 装配标记
> 二次验证」，而非单纯名称隐藏；该口径已在 §3.1 记录。

---

## 7. 旧版兼容性与隔离情况说明

### 7.1 旧版保护

- 旧版 v0.4.207 继续作为当前可用版本，未改动其源码、数据库与配置。
- 新开发在隔离工程 `ncm2/` 与隔离数据根 `data_ncm2/` 内进行；正式资料库接入
  必须等 02 专题批准迁移方案。
- 新旧版本可区分；未完成的新架构不影响旧版正常使用。

### 7.2 隔离核验

- 测试与启动使用临时目录 / `data_ncm2/`；未写 `F:\NCM\data` 正式数据根。
- 未连接真实云端，未执行任何远端删除 / 覆盖 / MOVE。
- 旧版工作区未提交改动保持未暂存、未纳入本批提交。

### 7.3 已知限制（归后续专题）

- 许可为内存最小实现，无持久化；表结构、字段、撤销持久化归 04 专题。
- 任务排队、并发上限、暂停/取消/重试骨架归 M6 / 03 专题。
- 远端下载落地的本地约束与远端写入闸门归对应专题（05 等）。

---

## 8. 可运行阶段版本

- **版本**：NCM2 `2.0.0a0`（M5b 阶段）
- **可运行项**：隔离环境启动；隔离数据库建表与 schema 版本记录；本地受控读写、
  哈希验证、归档暂存回读校验；统一执行入口通过无许可、伪造、绕过、对象变化、
  未装配、异常中断等专项测试。
- **尚不可用**：正式资料库接入、云端操作、UI、任务调度与业务功能迁移。
- **下一模块**：M6 任务中心基础框架（待 M5b 安全边界验收通过后进入）。
