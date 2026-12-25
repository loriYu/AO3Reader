# BookOrbit 调研 · ChatGPT 第七轮审核修订（RI 状态机与双维度映射补齐）

- 任务编号：NCM2-RESEARCH-BOOKORBIT-01（第七轮审核修订，只补 RI 内部完整性）
- 修订基线：`339a3644e61a9c4f46b700802a0cdee9c82ea11a`（第六轮 HEAD，字节 12,526，SHA256 `97b68e58…`）
- 修订范围：**仅 RI（恢复/修复意图记录）的状态机完整性与双维度映射**；不新增任何状态
- 明确不改：A2 / A4 / A5；C1 原任务十态与 `task_result` / `restore_outcome` 双维度；C3 空间公式与 G1/G2；K0–K4 参数；`K1_FROZEN` 规则；原任务只读、RI 独立、审计不可用统一挂起
- 效力：本文只补第六轮 RI 的“逐状态细则”，与第六轮冲突的 RI 表述以本文为准
- 边界：不改 NCM 产品源码 / 数据库 / 配置 / 正式资料 / 云端数据；不启动功能开发
- BookOrbit 研究版本未变更：`55b93f66276596337b985efc26140bdd4ac302a8`
- 编制日期：2026-12-25

---

## 0. 本轮补的是什么

第六轮只给了 RI 的状态**清单**和一句话含义，缺三样东西：① 每个状态的进入条件与磁盘副作用；② 中断后的判定入口；③ 审计不可用时各状态怎么挂。结果在“临时写入 → 原子替换 → 回读校验”三段之间留下空档（写完临时没进入点、替换后未定义回读失败归哪、`BACKED_UP` 是否适用没写）。

本文补齐：**10 个状态（全部复用 C1，不新增）**，逐状态 5 项细则 + 双维度取值 + 三段空档的封闭规则。

```
STARTED ─┬─► BACKED_UP ─► TEMP_WRITTEN ─► RESTORE_PENDING ─► REPLACED ─► VERIFIED ─► RESTORED_VERIFIED ─► CLEANED
         │        │              │                │            │           │              │
         │        │              │                │            └───────────┴──────────────┴──► FAILED_RESTORE_UNSAFE
         └────────┴──────────────┴────────────────┴──────────────────────────────────────────► FAILED_RESTORED
```

---

## 1. 三个易错点的前置规则（先定，避免再出现空档）

| 规则 | 内容 |
|---|---|
| R-① 备份复用 | RI **必须复用** K1 备份，**禁止重新复制一份备份**（不得产生第二份原件副本，避免空间与证据膨胀）。`BACKED_UP` 在 RI 中语义为“已有备份校验就绪”，不是“刚复制完” |
| R-② 副作用分界线 | **以“原件内容是否已被改动”为界**：改动之前任一步失败 → `FAILED_RESTORED`（`NOT_APPLIED`）；改动之后任一步失败 → `FAILED_RESTORE_UNSAFE`（`FAILED`） |
| R-③ 三段无空档 | 临时写入完成即 `TEMP_WRITTEN`；原子替换完成即 `REPLACED`；回读校验完成即 `VERIFIED`。三段各自“开始前/完成后/失败”三种结果都有明确归属，不允许停留在中间无状态 |

---

## 2. RI 十态逐状态细则

> 表中“磁盘副作用”指**对原件或新增文件的实际写入**；“中断后判定”指进程被杀/断电后重启时的入口结论；“审计不可用”指审计写入失败或不可用时的行为。

### 2.1 `STARTED`

| 项 | 内容 |
|---|---|
| 进入条件 | RI 记录已创建并落盘（`ri_id`、`orig_task_id`、`k1_backup_id`、`orig_snapshot`、`orig_now`、`freeze_reason`、`verify_result` 齐备）；**人工确认记录尚未齐备**或**尚未取得 ONCE 许可** |
| 允许的下一状态 | `BACKED_UP`（确认 + 许可 + 备份校验通过）；`FAILED_RESTORED`（人工取消、许可失败/过期、空间不足、路径或属性阻断） |
| 磁盘副作用 | **无**（只读：读原件与备份指纹） |
| 中断后判定 | 重读原件与备份指纹：原件仍 == `orig_now` 且备份校验通过 → 可继续（需重新确认与许可）；原件已再变化 → 更新 `orig_now` 并**要求重新人工确认**，仍留 `STARTED`；备份校验失败 → `FAILED_RESTORE_UNSAFE`（证据转 K3） |
| 审计不可用 | 停在 `STARTED`；不推进、不取消；不得因“挂太久”自动判失败 |

### 2.2 `BACKED_UP`（RI 中适用，语义为“备份就绪”）

| 项 | 内容 |
|---|---|
| 进入条件 | 人工确认记录齐备 **且** ONCE 许可已取得（`max_uses=1`，绑定 `ri_id`/`k1_backup_id`/`file_id`/路径/`orig_sha256+size`）；**K1 备份回读校验通过**（`backup_sha256 == orig_sha256 && backup_size == orig_size`） |
| 允许的下一状态 | `TEMP_WRITTEN`（开始写恢复临时文件）；`FAILED_RESTORED`（空间闸门不通过、临时创建失败、许可在执行前复核时失效） |
| 磁盘副作用 | **仅只读复核**；**不复制新备份**（R-①）。若实现中出现第二份备份，判违规 |
| 中断后判定 | 备份仍校验通过 → 停在 `BACKED_UP`（许可若过期则回 `STARTED` 重新取许可）；备份丢失或校验失败 → `FAILED_RESTORE_UNSAFE`（K3） |
| 审计不可用 | 停在 `BACKED_UP`；不写临时、不替换；许可不得顺延（需重新获取） |

### 2.3 `TEMP_WRITTEN`

| 项 | 内容 |
|---|---|
| 进入条件 | 恢复临时文件写完 **并 fsync 成功**（Windows 为文件句柄 `FlushFileBuffers`）；临时文件 SHA256+size == `orig_snapshot` |
| 允许的下一状态 | `RESTORE_PENDING`（进入执行窗口，见 2.4）；`FAILED_RESTORED`（临时写失败、fsync 失败、指纹不符、空间不足） |
| 磁盘副作用 | **新增临时文件**（原件未动） |
| 中断后判定 | 临时存在且指纹匹配 → 可续（进 `RESTORE_PENDING` 前重新校验原件仍 == `orig_now`）；临时不完整/指纹不符 → 删临时（审计可写时）→ `FAILED_RESTORED`；原件已变 → 回 `STARTED` 重新确认 |
| 审计不可用 | 停在 `TEMP_WRITTEN`；**不删临时**（登记待清理）；不替换 |

### 2.4 `RESTORE_PENDING`

| 项 | 内容 |
|---|---|
| 进入条件 | 临时就绪且原件复核仍 == `orig_now`；**执行窗口已开**（持有效许可），正准备或正在做原子替换 |
| 允许的下一状态 | `REPLACED`（原子替换返回成功）；`FAILED_RESTORED`（替换前复核失败：占用探测失败、属性/ACL 阻断、许可失效、原件指纹变化而未替换成功） |
| 磁盘副作用 | **尚无**（替换尚未完成；若替换已发生但未确认，按 2.5 中断判定归属） |
| 中断后判定 | 判原件现状：== `orig_snapshot`（替换未发生）→ `FAILED_RESTORED(NOT_APPLIED)`；== 恢复内容（替换已完成）→ `REPLACED`；两者都不等 → `FAILED_RESTORE_UNSAFE`（K3，禁止用不自洽的备份二次覆盖） |
| 审计不可用 | 停在 `RESTORE_PENDING`；**不执行替换**；不清理任何证据 |

### 2.5 `REPLACED`

| 项 | 内容 |
|---|---|
| 进入条件 | 原子替换返回成功，且目录项已持久化（Windows 目录句柄 `FlushFileBuffers`） |
| 允许的下一状态 | `VERIFIED`（回读校验通过）；`FAILED_RESTORE_UNSAFE`（回读不符、目录项持久化失败导致内容不确定） |
| 磁盘副作用 | **原件内容已被改为恢复内容**（关键副作用点） |
| 中断后判定 | 回读原件：== `orig_snapshot` → 补记校验 → `VERIFIED`（通常已成功恢复）；!= 且无法确认 → `FAILED_RESTORE_UNSAFE`；若为“替换未真正生效”（仍等于 `orig_now`）→ 归 `FAILED_RESTORED(NOT_APPLIED)` |
| 审计不可用 | 停在 `REPLACED`；不判成功、不判失败；不回滚（回滚也是写动作） |

### 2.6 `VERIFIED`

| 项 | 内容 |
|---|---|
| 进入条件 | 回读原件 `SHA256 == orig_sha256` **且** `size == orig_size`（严格相等）；结构类附加校验（章节数、文件可解析性）通过 |
| 允许的下一状态 | `RESTORED_VERIFIED`（数据层通过，转结账前过渡）；`FAILED_RESTORE_UNSAFE`（附加校验失败，视为内容不可用） |
| 磁盘副作用 | 无（只读校验） |
| 中断后判定 | 已满足 `VERIFIED` 条件 → 直接补记 → 进 `RESTORED_VERIFIED`；条件不满足 → `FAILED_RESTORE_UNSAFE` |
| 审计不可用 | 停在 `VERIFIED`；不得进 `CLEANED` |

### 2.7 `RESTORED_VERIFIED`（过渡态，非终态）

| 项 | 内容 |
|---|---|
| 进入条件 | `VERIFIED` 通过，且**尚未完成结账三件事**：①写结账审计；②备份转 K2；③解除“待修复”标记 |
| 允许的下一状态 | `CLEANED`（三件事全部完成且审计可写）；若结账过程中发现属性/ACL 无法恢复 → `FAILED_RESTORE_UNSAFE` |
| 磁盘副作用 | 无内容写入；可能有属性/ACL 恢复动作（失败即转 UNSAFE） |
| 中断后判定 | 回读仍 == `orig_snapshot` → 补做结账（审计可写时）→ `CLEANED`；不再相等 → `FAILED_RESTORE_UNSAFE` |
| 审计不可用 | **停在 `RESTORED_VERIFIED`**；不得结账、不得转 K2、不得解除待修复 |

### 2.8 `CLEANED`（RI 的终态·修复成功）

| 项 | 内容 |
|---|---|
| 进入条件 | 结账三件事全部完成：审计已落盘、备份转 K2 已登记、待修复标记已解除（或保留并注明原因） |
| 允许的下一状态 | 无（终态，只可追加事件） |
| 磁盘副作用 | 无（清理临时属结账动作，见 2.9 约束） |
| 中断后判定 | 不会中断在 `CLEANED` 之前的部分结账：若三件事差一步，回到 `RESTORED_VERIFIED` 补做 |
| 审计不可用 | 不得进入 `CLEANED`（结账必须以审计落盘为前提） |

### 2.9 失败终态

| 状态 | 进入条件 | 磁盘后果 | 备份归属 | 允许再入 |
|---|---|---|---|---|
| `FAILED_RESTORED`（RI） | 失败发生在**原件被改动之前**（`STARTED`/`BACKED_UP`/`TEMP_WRITTEN`/`RESTORE_PENDING` 的替换前失败、人工取消、许可失效、空间不足、属性阻断） | 原件**未改动**；可能有临时残留 | **仍 `K1_FROZEN`**（不回 K1、不进 K3） | 可人工新建 RI（序号递增），须重新确认与许可 |
| `FAILED_RESTORE_UNSAFE`（RI） | 失败发生在**原件被改动之后**，或备份本身不可信 | 原件可能已损坏；临时/坏副本保留 | **K3**（无期限、永不自动清理） | 不允许自动重试；需人工按取源顺序补源后再议 |

---

## 3. 双维度映射（RI 专属，不改 C1 定义）

### 3.1 映射表（逐状态）

| RI 状态 | `ri_task_result` | `ri_restore_outcome` | 说明 |
|---|---|---|---|
| `STARTED` | `INTERRUPTED` | `NOT_REQUIRED` | 未结账；未进入恢复动作 |
| `BACKED_UP` | `INTERRUPTED` | `NOT_REQUIRED` | 备份就绪，原件未动 |
| `TEMP_WRITTEN` | `INTERRUPTED` | `NOT_REQUIRED` | 临时就绪，原件未动 |
| `RESTORE_PENDING` | `INTERRUPTED` | `PENDING` | 已决定恢复、尚未完成 |
| `REPLACED` | `INTERRUPTED` | `PENDING` | 已写入、未校验 |
| `VERIFIED` | `INTERRUPTED` | `PENDING` | 数据校验通过、未结账 |
| `RESTORED_VERIFIED` | `INTERRUPTED` | `RESTORED` | 数据已回到快照，但结账未完 |
| `CLEANED` | `SUCCEEDED` | `RESTORED` | **仅表示本次修复成功** |
| `FAILED_RESTORED` | `FAILED` | `NOT_APPLIED` | 原件从未被改动 |
| `FAILED_RESTORE_UNSAFE` | `FAILED` | `FAILED` | 数据处于风险 |

**约束**：RI 的 `SUCCEEDED` 与 `RESTORED` 组合只出现在 `CLEANED`；`CLEANED` 不允许出现在“原件未改”的路径上（防止把“没做成”记成成功）。

### 3.2 必须解释的六个问题

**（1）为什么 RI 的 `CLEANED` 只是“本次修复成功”**

因为 RI 是一个**新任务实例**：它的 `SUCCEEDED` 只回答“这次把原件恢复到快照这件事是否完成”。原任务的 `SUCCEEDED` 回答的是“当初那次替换是否成功”，两者是不同问题。RI 成功无法追溯改变“当初那次替换失败了”这一历史事实。

**（2）为什么原任务永远停在 `FAILED_RESTORED(NOT_APPLIED)`**

原任务是**已结账的只读历史**：`task_result=FAILED`、`restore_outcome=NOT_APPLIED` 是当时的客观结论（原件未被改动）。后续修复不改变当时事实，只改变**现在**的数据状态；因此修复结果必须记在新记录上，而不是回写旧结论。原任务行只追加只读标记“已关联 RI-xxx”。

**（3）`FAILED_RESTORED` 与 `FAILED_RESTORE_UNSAFE` 的区别**

区别只有一个判据：**原件是否已被改动**。
- 未改动 → `FAILED_RESTORED`（`NOT_APPLIED`）：数据是安全的，原件就是原样，备份仍冻结在 K1_FROZEN，风险最低；
- 已改动且未能回到快照 → `FAILED_RESTORE_UNSAFE`（`FAILED`）：数据处于风险，必须保留全部证据（含备份、坏副本、临时、原件现状快照），打待修复标记，禁止自动重试。

命名上刻意区分“失败但安全”与“失败且不安全”，因为这两种失败对用户的含义完全不同。

**（4）为什么 `RESTORED_VERIFIED` 不是终态**

它只证明“数据字节回到了快照”，还有三件事没做完：①结账审计落盘；②备份从 `K1_FROZEN` 转 K2 并登记；③解除或更新“待修复”标记。任何一件没做完就宣布成功，都会造成：备份归属错乱（K1 冻结态长期滞留或误删）、审计缺口（无法追溯谁在何时修复）、待修复标记残留导致该书永久阻断。因此它必须作为**过渡态**存在，且在审计不可用时应当能停住。

**（5）中断如何记录 `INTERRUPTED`**

- 每个状态进入时写一条“状态进入事件”（含 `ri_id`、状态、时间、指纹）；进程异常终止后，这条事件就是中断证据；
- 重启后由恢复判定入口读该事件 + 磁盘事实，把 `ri_task_result` 置 `INTERRUPTED`，并记 `interrupt_at_state`、`interrupt_seq`（第几次中断）；
- `INTERRUPTED` **不是终态**：判定后必须落到某个非终态继续，或落到两个失败终态之一；不允许长期停留在 `INTERRUPTED`；
- 若判定结论是“可继续”，则**保留** `interrupt_seq` 计数，供审计统计稳定性。

**（6）审计不可用时如何挂起、恢复后如何继续**

- 挂起：所有非终态（`STARTED`、`BACKED_UP`、`TEMP_WRITTEN`、`RESTORE_PENDING`、`REPLACED`、`VERIFIED`、`RESTORED_VERIFIED`）一律停在原状态，不结账、不替换、不清理备份、不删临时；原任务也不得被顺手标记。
- 判定：挂起期间不得“补写”任何结账结论；磁盘事实可能变化，故解挂必须**重读**。
- 恢复：仅人工触发 → 重读原件/备份/临时指纹 → 与 `orig_snapshot` / `orig_now` 比对 → **先补写挂起记录**（含 `ri_id`、挂起状态、时段、未执行动作清单）→ 再按 §2 的对应状态规则继续或落终态 → 最后补写结账审计。
- 二次失败：审计再次不可写 → 退回挂起，不降级。

---

## 4. 三段空档的封闭检查（临时写入 / 原子替换 / 回读校验）

| 阶段 | 开始前 | 完成后 | 失败 | 是否有空档 |
|---|---|---|---|---|
| 临时写入 | 在 `BACKED_UP`，通过空间闸门（沿用 C3 公式 G2 口径，不改公式） | 进 `TEMP_WRITTEN`（含 fsync 与临时指纹校验） | 归 `FAILED_RESTORED`；删临时（审计可写时） | 无：开始前有状态、完成有状态、失败有归属 |
| 原子替换 | 在 `RESTORE_PENDING`，执行前复核（许可、原件指纹、占用/属性） | 进 `REPLACED`（含目录项持久化） | 复核失败 → `FAILED_RESTORED`；替换返回失败但内容可能已变 → 按 §2.4 中断判定（三选一） | 无：包含“返回失败但状态不确定”的判定分支 |
| 回读校验 | 在 `REPLACED` | 进 `VERIFIED`（严格相等 + 附加校验） | 归 `FAILED_RESTORE_UNSAFE` | 无 |

**补充**：替换返回“失败但不确定”的窗口是历史上最容易被漏掉的一段，本文用“§2.4 中断判定三选一（`orig_snapshot` / 恢复内容 / 都不等）”把它封闭，禁止在该窗口直接判成功或直接判失败。

---

## 5. 未验证

1. 全为设计口径，未在 Windows/NTFS 实测；“返回失败但内容已变”的窗口在真实文件系统上的分布未测。
2. RI 的十态与 NCM 现有 `tasks` / `task_events` 映射方案（同表加 `kind=restore` vs 独立表）未定，属后续评审。
3. `interrupt_seq` 统计口径、挂起时长阈值未定；未做并发（同一备份多 RI 竞争）压测。
4. 解挂“先补挂起记录再结账”的端到端流程未演练。

---

## 6. 效力与停止

| 文档 | 状态 |
|---|---|
| 报告与第一至五轮修订 | 原样保留，继续有效 |
| `ChatGPT第六轮独立审核修订.md` | 原样保留；RI 定义与“原任务只读”有效，逐状态细则由本文件补齐 |
| **本文件** | RI 状态机与双维度映射的最终口径 |

本轮只提交本文件：未改 NCM 产品源码、数据库、配置、正式资料与云端数据；未启动功能开发。完成即停止，等待 ChatGPT 独立终审，不自行宣布通过。
