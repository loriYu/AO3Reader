# 批次 D 实施 · D2 上下文提供者与策略闸门骨架 · 交付说明

> 阶段：批次 D 正式实施 · D2（准入闸门骨架）。
> 设计基线：批次 D D5 最终设计稿（归档 `c5cda508648b5a3a9bad3a145adbec1a79c49d66`）。
> 隔离：隔离库 + `tmp_path` 测试；不连真实云盘，不写正式库与正式资料目录，不改旧版 `app/`、`dev/`。
> 状态：D2 完成，**暂停等待独立技术验收**；未自行宣布批次 D 通过，未进入 D3–D7 编码。

## 1. 本批范围（对应设计稿 §13 D2）

落地准入层（策略闸门）骨架，不含执行层接入与授权持久化：

- OFFICE / HOME 模式上下文与模式读取接口；
- 操作类别（LOCAL / CLOUD）与动作细分枚举；
- 模式 × 类别 × 动作默认策略矩阵；
- 默认拒绝机制：未明确允许、上下文不可用、未知要素一律拒绝；
- 统一策略判定入口（PolicyGate）；
- 与既有 M5b 安全上下文的兼容桥接，不破坏既有签发器 / 入口契约；
- 隔离环境单元测试。

**不在本批**（后续阶段）：授权模型与持久化表（D3）、M5b 入口要素扩展核验（D4）、M6 重验接线（D5）、模式切换与审计落库（D6）、全量回归交付（D7）、真实云端适配器（批次 E）。

## 2. 文件清单

### 新增源码

| 路径 | 职责 | 设计条款 |
| --- | --- | --- |
| `src/ncm2/security/policy.py` | 模式 / 类别 / 动作 / 范围 / 来源 / 结论档位 / 呈现态枚举；默认策略矩阵；OFFICE 例外动作白名单、允许范围与对象上限常量 | §2.2、§2.3、§2.4、§4.1 |
| `src/ncm2/security/context_provider.py` | `ContextSnapshot` 快照、`ContextProvider` 协议、内存模式状态源 `LocalModeProvider`；模式 / 授权归一化；提供者异常收敛为不可用 | §6.2、§8.6 |
| `src/ncm2/security/policy_gate.py` | `PolicyGate.decide` 统一准入判定；`PolicyDecision` 结论与拒绝理由码；OFFICE + EXCEPTION 硬约束；默认拒绝与未知项拒绝 | §6.1、§4.1、§三（10 维度准入层） |

### 增量修改源码

| 路径 | 改动 | 兼容约束 |
| --- | --- | --- |
| `src/ncm2/security/sec_context.py` | 新增 `snapshot()` 产出 `ContextSnapshot`；新增归一化辅助导入 | 既有 `current()` 二元组、`covers()`、`set_current()`、`set_available()`、构造签名与 provider 回调行为不变；M5b 签发器 / 入口未改 |
| `src/ncm2/security/__init__.py` | 导出新增枚举、快照、提供者、闸门符号 | 既有导出符号保留 |

### 新增测试

| 路径 | 覆盖 | 设计用例 |
| --- | --- | --- |
| `tests/test_policy_gate.py` | 矩阵准入、默认拒绝、上下文不可用、未知要素拒绝、OFFICE 例外硬约束、类别一致性、快照桥接与既有契约兼容 | T01–T04、T21、T30、T31（准入层） |

### 未改动（红线核对）

- `security/entry_point.py`、`issuer.py`、`permit.py`、`ticket.py`、`result.py`：M5b 已验收核心未改；
- `tasks/`（调度器 / 恢复 / 仓储）、`library/`、`db/`、`orm.py`、`ui/`：未改；
- 旧版 `app/`、`dev/`；正式库 `F:\NCM\data\Database\library.db`；正式资料目录；真实云端适配器。

## 3. 与 D5 设计条款对应

| 设计条款 | D2 落点 |
| --- | --- |
| §6.2 上下文提供者契约 `snapshot() -> ContextSnapshot(mode, authorization, available)` | `context_provider.py` `ContextProvider` / `LocalModeProvider.snapshot()` |
| §2.2 类别 LOCAL/CLOUD、11 类动作细分 | `policy.py` `Category` / `Action` / `_ACTION_CATEGORY` |
| §2.3 模式 × 动作默认矩阵（允许 / 受控 / 禁止） | `policy.py` `_MATRIX` / `matrix_status()` |
| §6.1 两层闸门之准入层（只准入 / 预览，不产生副作用） | `policy_gate.py` `PolicyGate`；执行层强制点接入归 D4 |
| §4.1 OFFICE + EXCEPTION 仅 SINGLE/SELECTED、明细非空、上限 20、仅 CLOUD_UPLOAD、禁 ALL | `policy_gate.py` `_check_office_exception()`；白名单 / 范围 / 上限常量在 `policy.py` |
| §2.4 可见 / 脱敏可见 / 隐藏 / 禁执行四态（UX 建议） | `policy.py` `Visibility`；闸门给出呈现态建议，执行层独立兜底 |
| 默认拒绝：未提供模式 / 上下文不可用 / 未知要素不放行 | `decide()` 快照缺失、`available=False`、provider 异常、未知 mode/category/action/scope/source 均 DENIED |
| §14.2 兼容既有 M5b 契约 | `sec_context.current()` 二元组保留；未改 HMAC 复核、锚点装配、单次票据、目标锁与结果分级 |

## 4. 测试结果

### 执行命令

```
cd F:\NCM\ncm2
$env:QT_QPA_PLATFORM='offscreen'
F:\NCM\rt\venv\Scripts\python.exe -m pytest tests/test_policy_gate.py -q
F:\NCM\rt\venv\Scripts\python.exe -m pytest tests/ -q
```

### 统计

- 定向（新增闸门）：**34 passed**，0 failed，0 skipped。
- 全量回归：**300 passed, 1 skipped**（既有 266 passed / 1 skipped + 新增 34 passed；既有 1 skipped 为符号链接权限自动跳过，保持原状）。

### 原始日志

- `docs/stage2d-impl_D2_policy_gate_pytest.txt`（定向 34 passed）
- `docs/stage2d-impl_D2_full_pytest.txt`（全量 300 passed / 1 skipped）

### 失败与处理记录

1. 首轮 `policy_gate.py` 误把 `normalize_mode` 当作 `policy` 模块函数调用，触发 `AttributeError`（26 项失败）；修正为从 `context_provider` 导入 `normalize_mode`。
2. 例外授权在通过范围 / 明细 / 上限约束后，仍被矩阵对 OFFICE 云端写的默认 DENY 打回（2 项失败）；按设计稿 §2.3「受控例外」语义修正：OFFICE + EXCEPTION 通过硬约束后为例外准入放行，矩阵默认 DENY 仅作用于 DEFAULT 来源。
3. 两处均修复后定向 34 项全过；未通过修改 / 删除既有安全测试来换取通过；既有回归断言保持不变。

## 5. 安全边界与诚实口径

- 本批闸门是**准入层**结论，不替代 M5b 执行层当场核验；准入 ALLOWED 不代表副作用已被允许执行（执行层复核归 D4）。
- `RESTRICTED`（本地不可逆、OFFICE 云端只读、HOME 云端删除）在准入层不放行，需后续阶段的额外确认 / 分类处理流程。
- 例外对象上限 20、脱敏字段清单、模式配置存储与防篡改、长期授权密钥方案为【设计建议】/ 待拍板项，本批按保守默认拒绝处理，未自行扩大权限。
- 本批未实现授权持久化、审计落库、跨进程签名 / 来源校验；进程内 HMAC 既有边界不变，不夸大防篡改能力。
- T01–T38 仍为实施阶段待落地测试；本批新增 34 项为 D2 准入层单元测试，不代表 T01–T38 全部已执行通过。

## 6. 遗留与下一阶段边界

- D3：授权 / 对象明细 / 审计三表、授权状态机、完整性摘要、一次性消费、崩溃 / 并发占用。
- D4：入口要素扩展核验（类别 / 范围 / 来源 / 生命周期 / 快照 / 状态）与执行层例外复核兜底。
- D5：M6 排队 / 执行 / 恢复重验挂钩，多动作逐动作核验。
- D6：模式切换活动任务检查与分类处理、UI 三态 / 脱敏接线、审计事件落库与脱敏。
- D7：全量回归与交付。

## 7. 隔离与提交

- 测试全部 `tmp_path` 隔离 SQLite；隔离库 `data_ncm2` 未被本轮写脏。
- 正式库 `library.db` 保持 919,183,360 B、mtime 2026-12-18 15:54:33，未变。
- `git add` 限定本批 `ncm2/src/ncm2/security/` 与 `ncm2/tests/test_policy_gate.py`、本批 docs；旧版 `app/`、`dev/` 与历史遗留未跟踪件不纳入。
- 本地主体提交：`c866a8f04ac2ed8f4a520ccb24a1232741899aeb`（父提交 `72485036fe431b91ef99a1de5702eefb674d6310`；9 files，+1167）。
- GitHub 归档提交：`60f95bd90bf61bd73933107583665a1621194ca1`（父归档 D5 `c5cda508648b5a3a9bad3a145adbec1a79c49d66`；归档目录 `_tmp-ncm2-stage2d/ncm2/`，174 文件；本批 12 项变更：7 新增 + 5 修改，+1181 / -3）。提交页：https://github.com/loriYu/AO3Reader/commit/60f95bd90bf61bd73933107583665a1621194ca1
- 归档快照同时把 D5 归档后本地回填的三份设计稿文档（设计说明 / 交付说明 / 修订记录）同步到远端，使归档与本地一致；`stage2d_pytest_result.txt` blob 未变。

**归档时点远端 blob SHA（`60f95bd…`）**

| 文件 | blob SHA |
| --- | --- |
| `src/ncm2/security/policy.py` | `ecb2441befd55d4f01bd36f8671b294ffabd9d08` |
| `src/ncm2/security/context_provider.py` | `1287a2d2e34b61030778e7b487dd9011d0d4ac75` |
| `src/ncm2/security/policy_gate.py` | `1174347cada16ab6e182bacf5d2f0070d9553b18` |
| `src/ncm2/security/sec_context.py` | `2ae5c47f9e8dbb35d8a691f03ef70101ba2249ab` |
| `src/ncm2/security/__init__.py` | `60331d6904725057ca2450c16ecac6eeff54988b` |
| `tests/test_policy_gate.py` | `a1f50866034a6388ac06d2a93ecc3365cc4317b5` |
| `docs/stage2d-impl_D2_policy_gate_pytest.txt` | `78df10a248f77a62c0762763b6776b0a8a8e628b` |
| `docs/stage2d-impl_D2_full_pytest.txt` | `21ed898e32505940f7e57362a1fb89ca602b049a` |
| `docs/stage2d-impl_D2_策略闸门交付说明.md`（归档时点占位版） | `ddd4f1bb3f4da0519e66e6d097f581c83e99ce2c` |

> 按既有归档流程：远端归档为归档时点版本，交付说明在归档后回填本提交链 SHA；本地回填再出一个本地提交，不二次推归档。归档 blob 表中交付说明对应归档时点占位版本，回填后本地 blob 以本地提交为准。
