# BookOrbit 调研 · ChatGPT 第八轮补充修订（中断历史与当前待恢复状态分离）

- 任务编号：NCM2-RESEARCH-BOOKORBIT-01（第八轮补充修订，只修 `interrupt_seq` 语义冲突）
- 修订基线：`805cc14209b2eb76386c4db83a662cbf799a2ecf`（第八轮 HEAD，12,829 B，SHA256 `5bc8c37c…`）
- 修订范围：**仅第八轮 §3.2 / §3.3 中 `interrupt_seq` 的双重用途**（既当历史记录又当“是否处于待恢复中断”的判据）
- 明确不改：`RESTORE_PENDING` 三值判定、`CLEANED` 三项硬结账条件（已通过）；A2/A4/A5；C1 原任务十态与双维度；C3 与 G1/G2；K0–K4；`K1_FROZEN`；原任务只读；RI 独立记录；审计挂起规则
- 效力：本文替代第八轮 §3.2 / §3.3 中关于 `interrupt_seq` 的全部表述，其余条款继续有效
- 边界：不改 NCM 产品源码 / 数据库 / 配置 / 正式资料 / 云端数据；不启动功能开发
- BookOrbit 研究版本未变更：`55b93f66276596337b985efc26140bdd4ac302a8`
- 编制日期：2026-12-25

---

## 0. 冲突与结论

第八轮同时写了两条互相打架的规则：

1. “重启恢复后继续执行，**保留** `interrupt_seq`”；
2. “`interrupt_seq` 非空就解释为真实中断”。

结果：一个已经恢复、正在正常推进的 RI，因为历史上被打断过一次，会**永久**被统计为“中断中”。这是把**历史事实**当成**当前状态**用。

**结论**：拆成三个互不替代的概念——历史中断记录（只增）、当前待恢复中断（布尔 + 一次中断的明细）、恢复进行中（布尔）。`interrupt_seq` 降级为**纯历史序号**，**任何逻辑不得仅凭它判断当前是否需要恢复**。

| 概念 | 字段 | 回答的问题 | 是否可用于判“现在要不要恢复” |
|---|---|---|---|
| 历史中断记录 | `interrupt_history[]`、`interrupt_seq`（累计次数） | 这台 RI 历史上被打断过几次、每次在哪 | **否**（仅供追溯与统计） |
| 当前待恢复中断 | `interruption_pending`（布尔）+ `pending_interrupt{seq, at_state, detected_at, evidence_ref}` | 现在是否有一次**尚未进入恢复流程**的中断 | **是**（唯一判据） |
| 恢复进行中 | `recovery_in_progress`（布尔） | 现在是否已在恢复流程内 | 用于 UI 与“待恢复数”扣除，不用于判“需要恢复” |

---

## 1. 新增字段定义（完整、可直接落表）

| 字段 | 类型 | 写入时机 | 语义 | 约束 |
|---|---|---|---|---|
| `interrupt_seq` | 整数，默认 0 | 每次检测到真实中断 +1 | **历史累计中断次数**，只增不减、不重置（跨恢复、跨终态都保留） | 不得用于任何“当前状态”判定；`=0` 只表示“从未中断过” |
| `interrupt_history` | 追加式数组 | 每次真实中断追加一条 | 元素：`{seq, at_state, detected_at, evidence_ref, resume_at, resume_outcome}`；`resume_at`/`resume_outcome` 在该次中断被恢复流程接管时回填 | 只追加，禁止改写/删除；`resume_outcome ∈ {continuing, failed_restored, failed_unsafe}` |
| `interruption_pending` | 布尔，默认 false | 检测到真实中断置 `true`；**进入恢复流程时置 `false`**；落终态时确保为 `false` | **当前是否存在“已中断但尚未开始恢复”的实例** | 唯一用于“待恢复中断数”统计的字段 |
| `pending_interrupt` | 对象，可空 | 与 `interruption_pending=true` 同时写；置 false 时清空 | `{seq, at_state, detected_at, evidence_ref}`，指向 `interrupt_history` 中对应那一条 | 必须能在 `interrupt_history` 找到同 `seq` 的记录，禁止孤立存在 |
| `recovery_in_progress` | 布尔，默认 false | 恢复判定入口开始执行时置 `true`；恢复结束（继续或落终态）置 `false` | 当前是否在恢复流程内 | 与 `interruption_pending` **互斥**（同一时刻不允许两者同真） |
| `ri_task_result` | 枚举 | 见 §2 | `UNSETTLED`（运行中/未结账）／`INTERRUPTED`（**仅 `interruption_pending=true` 时**）／`SUCCEEDED`／`FAILED` | 第八轮“`UNSETTLED` 是内部占位”的口径不变；`INTERRUPTED` 只在一个狭窄窗口成立（见 §2） |

**互斥与不变量（实现侧应加断言）**

| # | 不变量 |
|---|---|
| I1 | `interruption_pending = true ⇒ pending_interrupt ≠ null`，且 `pending_interrupt.seq` 能在 `interrupt_history` 命中 |
| I2 | `interruption_pending = true ⇒ recovery_in_progress = false` |
| I3 | `recovery_in_progress = true ⇒ interruption_pending = false` |
| I4 | `interrupt_seq = interrupt_history 的条数 = 历史最大 seq`（三者恒等） |
| I5 | 终态（`CLEANED` / `FAILED_RESTORED` / `FAILED_RESTORE_UNSAFE`）⇒ `interruption_pending=false` 且 `recovery_in_progress=false`，但 `interrupt_seq` 与 `interrupt_history` **保留** |
| I6 | `ri_task_result = INTERRUPTED ⇒ interruption_pending = true`（反向不强制：pending 时也可能已进入恢复而改记 `UNSETTLED`，见 §2） |

---

## 2. `ri_task_result` 的精确取值口径

| 当前情形 | `ri_task_result` | 说明 |
|---|---|---|
| 正常运行（含长时间等人工确认），无中断 | `UNSETTLED` | 第八轮“内部占位、不得计入中断统计”的口径不变 |
| 检测到真实中断，**尚未进入恢复流程** | `INTERRUPTED` | 这是 `INTERRUPTED` **唯一**合法窗口，且必须 `interruption_pending=true` |
| 已进入恢复流程（`recovery_in_progress=true`） | `UNSETTLED` | **不再显示为中断**；历史记录仍在 `interrupt_history` 中 |
| 恢复后继续推进 | `UNSETTLED` | `interrupt_seq` 保留、`interrupt_history` 保留 |
| 成功结账 | `SUCCEEDED` | 仅 `CLEANED` |
| 失败落终态 | `FAILED` | `FAILED_RESTORED` / `FAILED_RESTORE_UNSAFE` |

---

## 3. 状态转换（事件驱动，逐条可执行）

| # | 触发事件 | 字段变化 | 状态（C1 十态，不新增） |
|---|---|---|---|
| T1 | 正常推进（无中断） | 无变化（`pending=false`、`recovering=false`、历史为空） | 保持不变 |
| T2 | 检测到真实中断 `Detect(state, evidence)` | `interrupt_seq += 1`；`interrupt_history.push({seq, at_state=state, detected_at, evidence_ref})`；`interruption_pending=true`；`pending_interrupt={...}`；`ri_task_result=INTERRUPTED` | 停在中断时所处状态 |
| T3 | 进入恢复流程 `BeginRecovery()` | `interruption_pending=false`；`pending_interrupt=null`；`recovery_in_progress=true`；`ri_task_result=UNSETTLED`；回填该次历史的 `resume_at` | 保持不变（仍为中断时所处状态，待判定） |
| T4 | 恢复判定：可继续 | `recovery_in_progress=false`；回填历史 `resume_outcome=continuing` | 按第八轮判定规则进入下一状态（如 `RESTORE_PENDING`→`REPLACED`） |
| T5 | 恢复判定：落失败 | `recovery_in_progress=false`；`interrupt_history` 回填 `failed_restored` 或 `failed_unsafe` | `FAILED_RESTORED` 或 `FAILED_RESTORE_UNSAFE` |
| T6 | 恢复过程中再次中断 `Detect()` | `interrupt_seq += 1`（**在旧序号基础上递增**）；追加新历史条目（`at_state` 为当时状态，通常仍在同一状态）；`interruption_pending=true`；`pending_interrupt` 指向新条目；`recovery_in_progress=false`；`ri_task_result=INTERRUPTED`；旧条目的 `resume_outcome` 记为 `interrupted_again`（新增枚举值） | 保持当时状态 |
| T7 | 正常结账 `CLEANED` | 确保 `pending=false`、`recovering=false`；历史与 `interrupt_seq` 保留 | `CLEANED` |

**关于 T6（第二次中断）**：`interrupt_seq` 必须递增到 2、3……，**不得复用或清零**；`pending_interrupt.seq` 必须等于新的 `interrupt_seq`；旧的 `pending_interrupt` 已被 T3 清空，不会产生两条并存。

---

## 4. UI 文案与统计口径

### 4.1 UI 文案（按字段组合，不按 `interrupt_seq`）

| 字段组合 | 文案 | 颜色/符号 |
|---|---|---|
| `pending=false`、`recovering=false`、无历史 | “进行中” | 中性 |
| `pending=true` | “已中断·待恢复（第 N 次）” | `!` |
| `recovering=true` | “恢复中（第 N 次中断）” | `…` |
| `pending=false`、`recovering=false`、历史非空、任务未结账 | “进行中（历史中断 N 次）” | 中性，**不得**显示为中断 |
| `CLEANED` + 历史非空 | “修复成功（曾中断 N 次）” | `●` |
| 失败终态 + 历史非空 | “修复失败·未生效/数据风险（曾中断 N 次）” | `!` / `!!` |

### 4.2 统计口径

| 指标 | 定义 | 禁止 |
|---|---|---|
| 待恢复中断数 | `count(interruption_pending = true)` | **禁止**用 `count(interrupt_seq > 0)` 代替 |
| 恢复进行中数 | `count(recovery_in_progress = true)` | 禁止并入待恢复数重复计数 |
| 历史中断次数（累计） | `sum(interrupt_seq)`，可单列展示 | 禁止当作“当前中断任务数” |
| 成功任务数 | `count(ri_state = CLEANED)` | 不变（第八轮口径） |
| 失败任务数 | `count(ri_state ∈ {FAILED_RESTORED, FAILED_RESTORE_UNSAFE})` | 不变 |
| 有中断史的任务数 | `count(interrupt_seq > 0)` | 仅作画像展示，**不得**计入待恢复/中断中 |

---

## 5. 必须覆盖的验证案例（逐条给期望值）

设 RI 初始：`interrupt_seq=0`、`interrupt_history=[]`、`pending=false`、`recovering=false`、`ri_task_result=UNSETTLED`。

| # | 场景 | 期望字段 | 期望 UI / 统计 |
|---|---|---|---|
| V1 | 正常运行，从未中断 | `seq=0`、`history=[]`、`pending=false`、`recovering=false`、`UNSETTLED` | “进行中”；待恢复数不增；不计入中断 |
| V2 | 第一次真实中断（在 `REPLACED` 状态被杀） | `seq=1`、`history=[{seq1, at_state=REPLACED}]`、`pending=true`、`recovering=false`、`INTERRUPTED` | “已中断·待恢复（第 1 次）”；待恢复数 +1 |
| V3 | 重启后进入恢复流程并成功继续（判定为 `REPLACED`→`VERIFIED`） | `seq=1`（保留）、`history[0].resume_outcome=continuing`、`pending=false`、`recovering=false`、`UNSETTLED` | “恢复中”已结束→“进行中（历史中断 1 次）”；**待恢复数 -1，归零** |
| V4 | 恢复过程中再次中断（在 `RESTORE_PENDING` 时再次被杀） | `seq=2`、`history` 两条（第 1 条 `resume_outcome=interrupted_again`，第 2 条 `at_state=RESTORE_PENDING`）、`pending=true`、`recovering=false`、`INTERRUPTED` | “已中断·待恢复（第 2 次）”；待恢复数 +1（不是 +2） |
| V5 | 恢复成功并结账 | `seq` 保留（如 2）、`pending=false`、`recovering=false`、`CLEANED`、`task_result=SUCCEEDED` | “修复成功（曾中断 2 次）”；**不计入待恢复**；计入成功数 1 |
| V6 | 恢复失败落 `FAILED_RESTORED(NOT_APPLIED)` 或 `FAILED_RESTORE_UNSAFE` | `pending=false`、`recovering=false`、`task_result=FAILED`；`restore_outcome` 分别为 `NOT_APPLIED` / `FAILED` | 按真实失败终态统计；**不计入待恢复**；历史次数保留 |
| V7 | 历史中断记录存在（`seq=1`），当前任务正常推进 | `pending=false`、`recovering=false`、`UNSETTLED`、`seq=1` | 显示“进行中（历史中断 1 次）”；**待恢复数不增**；不得显示中断 |
| V8 | 历史中断记录存在（`seq=2`），任务已成功（`CLEANED`） | `pending=false`、`recovering=false`、`SUCCEEDED`、`seq=2` | 显示“修复成功（曾中断 2 次）”；成功数 1；待恢复 0；有中断史任务数 +1（仅画像） |

**反例（应判违规）**

| # | 违规写法 | 原因 |
|---|---|---|
| X1 | 用 `interrupt_seq > 0` 判定“需要恢复” | 把历史当现状 |
| X2 | 恢复开始后仍保留 `pending=true` | 待恢复数与“恢复中数”双计 |
| X3 | 恢复成功后清零 `interrupt_seq` | 破坏历史追溯与序号连续性 |
| X4 | 第二次中断复用 `seq=1` | 序号不递增，历史不可区分 |
| X5 | 历史非空即 `ri_task_result=INTERRUPTED` | 正常运行被误报中断（第八轮冲突的根源） |

---

## 6. 与第八轮 §3.2 / §3.3 的替代关系

| 第八轮原文 | 本文件 |
|---|---|
| “保留 `interrupt_seq` 供追溯” | 保留，但**明确它是历史序号，不参与现状判定**（§1） |
| “只有 `interrupt_seq` 非空才被解释为真实中断” | **删除**。改为：`interruption_pending=true` 才表示当前待恢复；`interrupt_seq>0` 只表示“有过中断”（§1、§4.2） |
| “UI、报表、统计一律按 `interrupt_seq` 是否存在分流” | 改为按 `interruption_pending` / `recovery_in_progress` / `interrupt_seq` **三字段组合**分流（§4.1） |
| “重启恢复后继续 → 仍 `UNSETTLED`，保留 `interrupt_seq`” | 保留该结论，并补上 `pending=false`、`recovering=false` 的显式置位（T3、T4） |
| C1 兼容说明（非终态可存 `INTERRUPTED` 占位） | 兼容仍可用，但**占位判定改为看 `interruption_pending`**，不得看 `interrupt_seq`；C1 原任务十态与双维度不受影响 |

**迁移（存量数据）**：历史数据只有 `interrupt_seq`、无新字段时，一次性推导：若该 RI 未落终态且存在“中断事件后无对应恢复/结账事件”，则置 `pending=true` 并把该事件明细写入 `interrupt_history`；否则 `pending=false`。推导只做一次，之后只读写新字段，禁止运行时回退到“凭 seq 判断”。

---

## 7. 未验证

1. 全为设计口径，未在 Windows/NTFS 实测；“检测到真实中断”的判据（状态进入事件缺失 + 进程不在）在异常退出码/断电场景下可靠性未验证。
2. 新字段（`interruption_pending`、`pending_interrupt`、`recovery_in_progress`、`interrupt_history`）与 NCM 现有 `tasks` / `task_events` 的物理映射未定（同表加列 vs 独立表），属后续评审，不属本批。
3. `interrupt_history` 的追加写入在断电下的完整性（是否可能丢最后一条）未验证。
4. V1–V8 未做故障注入演练，未统计第二次中断的实际发生率。
5. 存量数据一次性推导规则在“中断事件与恢复事件时间戳缺失”的历史数据上可能误判，需抽样核对。

---

## 8. 效力与停止

| 文档 | 状态 |
|---|---|
| 报告与第一至七轮修订 | 原样保留，继续有效 |
| `ChatGPT第八轮独立审核修订.md` | 原样保留；三值判定与 `CLEANED` 硬条件有效，§3.2/§3.3 的中断语义由本文件替代 |
| **本文件** | 中断历史 / 当前待恢复 / 恢复进行中三者分离的最终口径 |

本轮只提交本文件：未改 NCM 产品源码、数据库、配置、正式资料与云端数据；未启动功能开发。完成即停止，等待 ChatGPT 独立终审，不自行宣布研究通过。
