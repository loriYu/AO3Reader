# 批次 D 实施 · D2.1 策略闸门定向修订 · 交付说明

> 阶段：批次 D 正式实施 · D2.1（D2 独立验收"有条件通过"后的两项定向修复）。
> 设计基线：批次 D D5 最终设计稿；上一阶段 D2 本地主体 `c866a8f0…`、归档 `60f95bd…`。
> 隔离：隔离库 + `tmp_path` 测试；不连真实云盘，不写正式库与正式资料目录，不改旧版 `app/`、`dev/`。
> 状态：D2.1 完成，**暂停等待 ChatGPT 独立复核**；未自行宣布批次 D 通过，未进入 D3–D7。

## 1. 本轮问题与修复前后行为

### P1-1：运行模式必须来自可信上下文提供者

**修复前**：`PolicyGate.decide()` 保留 `mode` / `authorization` 覆盖参数；`_resolve_snapshot(mode, authorization)` 在调用方显式传入 `mode` 时直接构造 `available=True` 的快照，**绕过注入的 Provider**——即便 Provider 是 OFFICE，调用方传 `mode="home"` 即可按 HOME 判定。

**修复后**：
- `decide()` 移除 `mode`、`authorization` 两个覆盖参数（`inspect.signature` 锁定公开 API 不含这两项）。
- 快照**唯一**来自注入的 `ContextProvider`；Provider 缺失 / 抛异常 / 不可用 → `CONTEXT_UNAVAILABLE` 保守拒绝。
- 测试切换模式通过注入不同的 `LocalModeProvider` 实现，不留生产环境任意模式覆盖通道。
- 未为兼容旧测试保留覆盖参数。

### P1-2：ro / rw 授权等级必须参与准入

**修复前**：`ContextSnapshot` 已带 `authorization`，但 `PolicyGate.decide()` 未读取该字段；只要模式矩阵 ALLOWED，ro 也能通过写动作（METADATA_WRITE / LOCAL_WRITE / LOCAL_DESTRUCTIVE / CLOUD_UPLOAD 等）。

**修复后**：
- 准入判定先过授权等级门槛：空 / 未知 / 非法等级 → `UNKNOWN_AUTHORIZATION` 拒绝，**不静默降级为 ro**。
- `ro` 仅可申请只读动作（`READ_LOCAL`、`CLOUD_READ`）；写动作需 `rw`，等级不足 → `READONLY_INSUFFICIENT` 拒绝。
- `rw` 按既有 `ro < rw` 覆盖关系通过等级门槛，后续仍走模式矩阵 / 受控 / 例外通道判定。
- 既有 `SecurityContext.covers()` 契约未改；准入层结论不替代 M5b 执行层当场核验（执行层复核归 D4）。

## 2. 文件清单

### 修改源码

| 路径 | 改动 | 兼容约束 |
| --- | --- | --- |
| `src/ncm2/security/policy.py` | 新增授权等级常量 `AUTH_RO/AUTH_RW/AUTH_RW_RANK`、`READONLY_ACTIONS`、`authorization_rank()`、`is_readonly_action()`；非法等级返回 `None` 而非降级 ro | 未改动既有 `Mode/Category/Action/Scope/Source/DecisionStatus/Visibility` 枚举与默认矩阵 |
| `src/ncm2/security/policy_gate.py` | `decide()` 移除 `mode`/`authorization` 参数；`_resolve_snapshot()` 只从 Provider 取快照；新增授权等级门槛与 `UNKNOWN_AUTHORIZATION` / `READONLY_INSUFFICIENT` 理由码 | 例外通道 / 类别一致性 / 矩阵判定顺序不变；准入层仍不产生副作用 |
| `src/ncm2/security/context_provider.py` | `LocalModeProvider` 授权等级原样保留，不在提供者层静默降级为 ro；`snapshot()` 原样带出 | `normalize_authorization()` 工具函数保留（兼容出口），未被闸门用于降级；`ContextSnapshot` 字段不变 |
| `src/ncm2/security/sec_context.py` | `snapshot()` 授权字段原样带出（不再 `normalize_authorization` 降级）；移除未使用导入 | `current()` 二元组、`covers()` 等级比较契约不变；M5b 签发器 / 入口未改 |

### 修改测试

| 路径 | 改动 |
| --- | --- |
| `tests/test_policy_gate.py` | 删除 `test_explicit_mode_bypasses_provider`（被移除的绕过通道）；新增 P1-1 用例 3 项、P1-2 用例 6 项；补入新理由码导入 |

### 未改动（红线核对）

- `entry_point.py`、`issuer.py`、`permit.py`、`ticket.py`、`result.py`：M5b 已验收核心未改；
- `tasks/`、`library/`、`db/`、`orm.py`、`ui/`：未改；
- 旧版 `app/`、`dev/`；正式库 `library.db`；正式资料目录；真实云端适配器。

## 3. 与 D5 设计条款对应

| 设计条款 | D2.1 落点 |
| --- | --- |
| §6.2 上下文提供者为唯一运行模式来源 | `_resolve_snapshot()` 仅读 Provider；`decide` 无覆盖参数 |
| 默认拒绝：上下文缺失 / 不可用 / 未知要素不放行 | Provider 缺失 / 异常 / `available=False` → `CONTEXT_UNAVAILABLE`；非法等级 → `UNKNOWN_AUTHORIZATION` |
| §2.2 只读 / 写动作区分 | `READONLY_ACTIONS` 与 `is_readonly_action()` |
| 既有 `ro < rw` 等级覆盖语义（sec_context） | `authorization_rank()` 序号比较；`covers()` 契约保持不变 |
| 准入层不替代执行层核验 | 等级 / 矩阵结论均为准入结论；M5b 当场复核归 D4 |

## 4. 测试结果

### 执行命令

```
cd F:\NCM\ncm2
$env:QT_QPA_PLATFORM='offscreen'
F:\NCM\rt\venv\Scripts\python.exe -m pytest tests/test_policy_gate.py -q
F:\NCM\rt\venv\Scripts\python.exe -m pytest tests/ -q
```

### 统计

- 定向（闸门）：**43 passed**，0 failed，0 skipped（D2 原 34 项 − 1 绕过用例 + 新增 9 项）。
- 全量回归：**309 passed, 1 skipped**（D2 全量 300 passed / 1 skipped + 净增 9；既有 1 skipped 为符号链接权限自动跳过，保持原状）。

### 原始日志

- `docs/stage2d-impl_D2.1_policy_gate_pytest.txt`（定向 43 passed）
- `docs/stage2d-impl_D2.1_full_pytest.txt`（全量 309 passed / 1 skipped）

### 新增用例

P1-1：
1. `decide` 签名不含 `mode` / `authorization` 参数。
2. Provider 为 OFFICE，不能由参数改成 HOME 放行上传。
3. Provider 为 HOME，按 HOME 判定，不能强制改成 OFFICE 口径。
4. Provider 不可用时不放行（无覆盖参数可用）。

P1-2：
1. OFFICE + ro + `READ_LOCAL`：允许。
2. OFFICE + ro + `METADATA_WRITE`：拒绝（`READONLY_INSUFFICIENT`）。
3. HOME + ro + `CLOUD_UPLOAD`：拒绝。
4. HOME + rw + `CLOUD_UPLOAD`：准入允许。
5. 未知授权等级（`superuser`）：拒绝（`UNKNOWN_AUTHORIZATION`）。
6. 空授权等级：拒绝（`UNKNOWN_AUTHORIZATION`）。

### 失败与处理记录

- 首轮实现中等级拒绝分支误用了尚未解析的 `scope_enum` 与未定义常量；已改为直接传入原始 `scope`，并在 `policy.py` 公开 `AUTH_RW_RANK` 常量，避免访问私有字典。
- 全量回归未出现既有测试被打挂；未通过修改 / 删除既有安全测试换取通过。

## 5. 安全边界与诚实口径

- 本批仍为准入层加固；准入 ALLOWED 不代表副作用已被允许执行，执行层当场核验归 D4。
- 例外对象上限 20、脱敏字段清单、模式配置存储与防篡改、长期授权密钥方案仍为待拍板项，按保守默认拒绝处理。
- 本批未实现授权持久化、审计落库、跨进程签名 / 来源校验；进程内 HMAC 既有边界不变，不夸大防篡改能力。
- T01–T38 仍为实施阶段待落地测试；本批新增 9 项为 D2.1 闸门单元测试，不代表 T01–T38 全部已执行通过。

## 6. 遗留与下一阶段边界

- D3：授权 / 对象明细 / 审计三表、授权状态机、完整性摘要、一次性消费、崩溃 / 并发占用。
- D4：入口要素扩展核验与执行层例外复核兜底（含授权等级在执行层的当场复核）。
- D5：M6 排队 / 执行 / 恢复重验挂钩；D6：模式切换与审计落库；D7：全量回归与交付。

## 7. 隔离与提交

- 测试全部 `tmp_path` 隔离 SQLite；隔离库 `data_ncm2` 未被本轮写脏（184,320 B / 2026-12-19 13:15:32 未变）。
- 正式库 `library.db` 保持 919,183,360 B / 2026-12-18 15:54:33，未变。
- `git add` 限定本批 `ncm2/src/ncm2/security/`、`ncm2/tests/test_policy_gate.py` 与本批 docs；旧版 `app/`、`dev/` 与历史遗留未跟踪件不纳入。
- 本地提交、GitHub 归档提交 / 父归档 / 远端 blob 清单：归档后回填。
