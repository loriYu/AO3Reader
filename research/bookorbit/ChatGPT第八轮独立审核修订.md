# BookOrbit 调研 · ChatGPT 第八轮审核修订（RI 三处状态语义修正）

- 任务编号：NCM2-RESEARCH-BOOKORBIT-01（第八轮审核修订，只修三处语义）
- 修订基线：`e9cc45730171f839db02e657edffdb08feec66b9`（第七轮 HEAD，17,229 B，SHA256 `5f423916…`）
- 修订范围：**仅三处** —— ① `RESTORE_PENDING` 的三选一判定（快照与恢复目标同源导致的重复条件）；② `CLEANED` 结账条件的模糊例外；③ `INTERRUPTED` 的真实语义
- 明确不改：A2 / A4 / A5；C1 原任务十态与双维度；C3 空间公式与 G1/G2；K0–K4 参数；`K1_FROZEN`；原任务只读、RI 独立、审计不可用统一挂起
- 效力：本文对上述三处构成唯一口径；第七轮中冲突表述失效，其余继续有效
- 边界：不改 NCM 产品源码 / 数据库 / 配置 / 正式资料 / 云端数据；不启动功能开发
- BookOrbit 研究版本未变更：`55b93f66276596337b985efc26140bdd4ac302a8`
- 编制日期：2026-12-25

---

## 0. 三处修正结论

| # | 第七轮的问题 | 修正 |
|---|---|---|
| 1 | `RESTORE_PENDING` 用「等于 `orig_snapshot`」与「等于恢复内容」当两个独立条件，但 `orig_snapshot` 本身就是 K1 备份内容与 RI 恢复目标，两者永远同值 → 出现重复条件、并把“替换是否发生”误判成二义 | 统一三个指纹语义，判定改为**互斥三分支**：等于 `orig_now` → 未发生替换；等于 `orig_snapshot` → 已写入，进 `REPLACED`；都不等 → `FAILED_RESTORE_UNSAFE`，备份转 K3，禁止再覆盖 |
| 2 | `CLEANED` 允许“保留待修复标记并注明原因”也算成功 | 删除该例外：**三项硬条件缺一不可**；待修复无法解除时只能留在 `RESTORED_VERIFIED` 或转人工处置，**不得显示修复成功**，成功统计只认 `CLEANED` |
| 3 | 非终态一律写 `INTERRUPTED`，导致正常运行中的任务被当成“真实中断”计入统计 | 区分**内部占位值 `UNSETTLED`** 与**真实中断 `INTERRUPTED`**；只有检测到真实中断才写 `interrupt_at_state` / `interrupt_seq`；UI 与统计按“是否带中断字段”区分，C1 原任务双维度不动 |

---

## 1. 修正一：`RESTORE_PENDING` 的互斥三分支

### 1.1 三个指纹的唯一定义（不得再混用）

| 名称 | 定义 | 来源 | 用途 |
|---|---|---|---|
| `orig_snapshot` | **原件原始正确版本**的指纹（`sha256` + `size` + `mtime` + 属性/ACL 摘要） | 原替换任务步骤 1 的快照 | ①判断“恢复是否完成”的**唯一目标值**；②K1 备份内容的指纹基准；③RI 的**恢复目标** |
| K1 备份内容指纹 `backup_sha256/backup_size` | 必须 **== `orig_snapshot`**（K1 的定义就是“原件副本”，校验通过即同值） | 冻结时复验 | 用于确认“可用的恢复源”；**当它等于 `orig_snapshot` 时，不构成独立判定条件** |
| `orig_now` | **K1 到期复验失败时**原件当时的指纹 | 复验时实测 | 判断“替换是否发生”：等于它说明原件仍停在冻结时的状态 |

**核心恒等关系（此前被误当成两个条件）**

```
K1 备份内容  ==  orig_snapshot  ==  RI 的恢复目标
且由“复验失败”这一前提保证：orig_now != orig_snapshot
```

因此判定条件只有两个值域、三种结果，且**三者互斥**（不会同时成立，也不会漏判）：

| 命中 | 结论 |
|---|---|
| 现指纹 `== orig_now` | 替换未发生 → `FAILED_RESTORED(NOT_APPLIED)` |
| 现指纹 `== orig_snapshot` | 恢复内容已写入 → `REPLACED` |
| 两个都不等 | 内容不可解释 → `FAILED_RESTORE_UNSAFE` |

### 1.2 修正后的 §2.4 中断判定（替换第七轮原文）

| 项 | 内容 |
|---|---|
| 中断后判定 | ① 原件现指纹 `== orig_now` → **`FAILED_RESTORED(NOT_APPLIED)`**，原件未改动，备份**仍 `K1_FROZEN`**；② 原件现指纹 `== orig_snapshot` → **`REPLACED`**，恢复内容已写入，继续回读校验；③ 两者都不等 → **`FAILED_RESTORE_UNSAFE`**，备份**转 K3**，保留全部证据，**禁止再次覆盖**（禁止用任何备份在新记录里自动重试写入） |

**禁止**：把“等于恢复内容”单列为第四条分支（与 ② 重复）；把 ① 与 ② 合并成“等于任一正确值即成功”；在 ③ 之后自动再建 RI 覆盖。

**前置复核（正常路径，不属中断）**：进入 `RESTORE_PENDING` 后执行前复核若发现原件已被外部改动（不等于 `orig_now` 也不等于 `orig_snapshot`），**不执行替换**，直接按 ③ 落 `FAILED_RESTORE_UNSAFE`（同理：若等于 `orig_snapshot`，说明原件已是正确内容，直接进 `REPLACED` 并跳过写入）。

### 1.3 §2.5 `REPLACED` 中断判定同步

| 现指纹 | 结论 |
|---|---|
| `== orig_snapshot` | 恢复已生效 → 补记校验 → `VERIFIED` |
| `== orig_now` | 替换未真正生效 → `FAILED_RESTORED(NOT_APPLIED)` |
| 都不等 | `FAILED_RESTORE_UNSAFE` |

（第七轮 `REPLACED` 分支里“若为替换未真正生效（仍等于 `orig_now`）”的表述保留，此处只是把三值写全，与 §1.2 完全同一判据。）

### 1.4 §4 三段空档表的同步改写

| 阶段 | 开始前 | 完成后 | 失败 / 不确定 | 是否空档 |
|---|---|---|---|---|
| 临时写入 | `BACKED_UP` + G2 空间闸门 | `TEMP_WRITTEN`（含 fsync + 临时指纹 `== orig_snapshot`） | `FAILED_RESTORED`；删临时（审计可写时） | 无 |
| 原子替换 | `RESTORE_PENDING` + 执行前复核（许可 / 原件指纹 / 占用与属性） | `REPLACED`（含目录项持久化） | 复核发现现指纹 `== orig_now` → `FAILED_RESTORED`；`== orig_snapshot` → 直接 `REPLACED`；其余 → `FAILED_RESTORE_UNSAFE`；替换返回失败 → **同一三值判定** | 无（“返回失败但状态不确定”已由三值判定封闭） |
| 回读校验 | `REPLACED` | `VERIFIED`（`== orig_snapshot` + 附加校验） | `FAILED_RESTORE_UNSAFE` | 无 |

### 1.5 恢复矩阵同步

第七轮恢复矩阵中凡出现“等于恢复内容”的行，一律改为“等于 `orig_snapshot`（= 恢复目标 = K1 备份内容）”；凡“两者都不等”保持 `FAILED_RESTORE_UNSAFE` + K3。矩阵中不再出现第四个指纹值。

---

## 2. 修正二：`CLEANED` 的结账硬条件

### 2.1 三项硬条件（缺一不可，无例外）

| # | 条件 | 判定方式 |
|---|---|---|
| C-a | **结账审计已落盘** | 结账事件写入成功且可回读（不是“已提交到内存队列”） |
| C-b | **备份 K2 转换已登记** | 备份记录新增 K2 归属行（保留 30 天 + 待修复解除后 7 天、每书 1 份），旧 `K1_FROZEN` 行保留为历史，不改写 |
| C-c | **待修复标记已解除** | 该书“待修复”标记状态为已解除，含解除人、时间、依据 |

三项全部满足才可置 `CLEANED`；任何一项未完成 → 停在 `RESTORED_VERIFIED`。

### 2.2 删除的模糊例外

| 第七轮表述 | 处理 |
|---|---|
| “待修复标记已解除（或保留并注明原因）” | **删除**“或保留并注明原因”分支；保留标记不得进 `CLEANED` |

### 2.3 待修复标记无法解除时的处置

| 情形 | 处置 |
|---|---|
| 标记因“原件属性/ACL 未能复原”无法解除 | 停在 `RESTORED_VERIFIED`，置 `needs_manual=true`，界面显示“修复待人工确认（未成功）”；进入人工处置清单，由人决定：接受现状并人工解除 / 继续修复 / 转 K3 保留证据 |
| 标记因“存在其他未结事项”无法解除 | 同上，不得走 `CLEANED` |
| 人工处置后决定接受现状 | 由人工执行“解除标记”动作（写审计），**但 RI 仍是 `RESTORED_VERIFIED`**：本任务不受理“事后追认成功”；如需记录“已接受现状”，写独立人工处置记录，不改 RI 结果 |

**说明**：不允许“先显示成功、再补解除”，也不允许“备注一句就算解除”。

### 2.4 界面与统计口径统一

| 展示项 | 口径 |
|---|---|
| RI 状态文案 | `CLEANED` = “修复成功”；`RESTORED_VERIFIED` = “修复待结账/待人工确认（未成功）”；`FAILED_RESTORED` = “修复失败·未生效（原件未动）”；`FAILED_RESTORE_UNSAFE` = “修复失败·数据风险” |
| 成功计数 | **只统计 `CLEANED`**；`RESTORED_VERIFIED`（含 `needs_manual`）不计入成功，单列“待结账/待人工”计数 |
| 原任务行 | 仍显示 `FAILED_RESTORED(NOT_APPLIED)`；只追加只读标记“修复记录 RI-xxx：成功 / 待人工 / 失败（风险）” |
| 双维度 | `CLEANED` 唯一取 `SUCCEEDED + RESTORED`；`RESTORED_VERIFIED` 取 `UNSETTLED + RESTORED`（见 §3） |

---

## 3. 修正三：`INTERRUPTED` 的真实语义

### 3.1 两个不同的概念（必须分开）

| 概念 | 含义 | 字段 |
|---|---|---|
| **未结账占位** `UNSETTLED` | 任务还在跑、或跑完了但没结账；**不代表中断** | `ri_task_result = UNSETTLED` |
| **真实中断** `INTERRUPTED` | 检测到进程异常终止/掉电，且有中断证据 | `ri_task_result = INTERRUPTED`，**并必须同时具备** `interrupt_at_state`（中断时所处状态）+ `interrupt_seq`（第几次）+ 中断证据事件 |

**规则**：`INTERRUPTED` 只允许出现在“检测到真实中断”的路径上；**没有中断证据就写 `INTERRUPTED` 判违规**。

### 3.2 三个阶段的结果语义

| 阶段 | 触发条件 | `ri_task_result` | 附带字段 | UI / 统计 |
|---|---|---|---|---|
| **正常运行** | 进程存活，状态按 §2 推进（含长时间停在某状态等人工确认） | `UNSETTLED` | 无 `interrupt_*` | 显示“进行中/待确认”，**不计入中断统计** |
| **进程异常中断** | 重启后发现状态进入事件之后没有对应的“完成/失败”事件，且进程已不在 | `INTERRUPTED` | `interrupt_at_state`、`interrupt_seq`（自增）、证据事件（最后一条状态事件 + 磁盘实测） | 显示“已中断·待恢复”，计入中断统计 |
| **重启恢复** | 恢复判定入口完成判定 | 按结论落：继续 → 仍 `UNSETTLED`（保留 `interrupt_seq` 供追溯）；落终态 → `SUCCEEDED` / `FAILED` | 保留 `interrupt_seq`（只增不清） | 继续任务显示“恢复中”；终态照常统计 |

### 3.3 存储统一时的兼容规定（若必须沿用 C1 枚举）

若物理存储只能存 C1 的枚举值（没有 `UNSETTLED`），则规定：

1. 非终态一律存 `INTERRUPTED`，但它是**内部占位值**，语义等同于 `UNSETTLED`；
2. **只有 `interrupt_seq` 非空** 才被解释为真实中断；`interrupt_seq` 为空即“进行中”；
3. UI、报表、统计一律按 `interrupt_seq` 是否存在分流，**不得直接读原始枚举值**；
4. 该兼容规定只作用于 RI（`kind=restore`）；**C1 原任务的十态与双维度定义不变**，原任务仍按其原语义解释。

### 3.4 与第七轮双维度表的差异（仅 RI）

| RI 状态 | 第七轮 | 本轮 |
|---|---|---|
| `STARTED` / `BACKED_UP` / `TEMP_WRITTEN` | `INTERRUPTED + NOT_REQUIRED` | `UNSETTLED + NOT_REQUIRED`（真实中断时另加 `INTERRUPTED` 与中断字段） |
| `RESTORE_PENDING` | `INTERRUPTED + PENDING` | `UNSETTLED + PENDING` |
| `REPLACED` / `VERIFIED` | `INTERRUPTED + PENDING` | `UNSETTLED + PENDING` |
| `RESTORED_VERIFIED` | `INTERRUPTED + RESTORED` | `UNSETTLED + RESTORED` |
| `CLEANED` | `SUCCEEDED + RESTORED` | 不变 |
| `FAILED_RESTORED` | `FAILED + NOT_APPLIED` | 不变 |
| `FAILED_RESTORE_UNSAFE` | `FAILED + FAILED` | 不变 |

---

## 4. 未验证

1. 全为设计口径，未在 Windows/NTFS 实测；“替换返回失败但内容已变”的分布未测。
2. “真实中断”的检测判据（状态进入事件缺失 vs 进程不在）在异常退出码/断电场景下的可靠性未验证。
3. `interrupt_seq` 的存储与统计口径未与 NCM 现有 `tasks`/`task_events` 表对齐（映射方案未定）。
4. `needs_manual` 的人工处置清单流程未做端到端演练。
5. 三值判定依赖“`orig_now != orig_snapshot`”这一前提；若某实现把复验逻辑写成“允许相等”，前提失效、判定会退化，需在实现侧加断言。

---

## 5. 效力与停止

| 文档 | 状态 |
|---|---|
| 报告与第一至六轮修订 | 原样保留，继续有效 |
| `ChatGPT第七轮独立审核修订.md` | 原样保留；RI 十态框架有效，三处语义由本文件修正 |
| **本文件** | `RESTORE_PENDING` 判定、`CLEANED` 条件、`INTERRUPTED` 语义的最终口径 |

本轮只提交本文件：未改 NCM 产品源码、数据库、配置、正式资料与云端数据；未启动功能开发。完成即停止，等待 ChatGPT 独立终审，不自行宣布通过。
