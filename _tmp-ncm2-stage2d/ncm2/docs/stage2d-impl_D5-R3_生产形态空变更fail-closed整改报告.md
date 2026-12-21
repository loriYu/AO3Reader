# NCM 2.0 · D5-R3 生产形态空变更缺失 binding fail-closed 整改报告（待独立复核，未宣布通过）

> 状态：生产形态空变更缺绑定放行边界已收口，定向 / 相关 / 非 UI 全量回归通过；
> **本报告不构成 D5 验收通过结论**，最终结论由独立复核裁定。
> 边界：本轮只修复生产形态空变更缺失 binding 的 fail-closed 边界，不重做 P0 批量模型、
> 不重审 D3/D4、不扩成全项目重构；未连接真实云盘、未写正式库、未触碰缤纷云，未执行
> 任何正式迁移 / 上传 / 删除 / 覆盖。

## 一、整改背景与范围

D5-R2 的 P0 批量多对象一次性授权模型本轮独立复核通过，不再整改。

B1 空变更残留一个明确边界问题：`library/writer.py` 的 `apply_edit()` 在
`normalized` 为空时，只有 `binding is not None` 才调用 `verify_grant_only()`；
`binding is None` 时直接返回 `success(changed=False)`，**没有区分生产形态与隔离测试
形态**，与整改报告声明的“生产形态无绑定快照由入口 fail-closed”不一致。

### 本轮明确不改的约束

- 不放宽 ONCE / max_uses=1；有效空变更仍不消费授权，授权保持 `ISSUED`；
- 不把所有模式都跳过核验来保留旧测试；
- 不改 P0 批量授权模型；不改既有已通过的两本有效对象一次授权测试；
- 不重做 D5 已完成的核心授权机制。

## 二、整改方案

### 2.1 隔离兼容判断收口为入口明确能力

旧口径在 writer 内通过 `getattr(entry, "_isolated_test", False)` 读取隔离标志，
并隐含地用 `binding is None` 推断形态。本轮在入口暴露明确的只读能力属性：

- `entry_point.py:110-117` 新增 `legacy_chain_allowed` property，返回
  `self._isolated_test`。语义：是否允许旧当场凭证链兼容（仅显式隔离测试形态）。
- `writer.py:230-237` 新增 `_legacy_allowed()`，统一从该入口能力读取；writer 不再
  凭 `binding is None` 推断当前是生产形态还是隔离测试形态。
- `_compatible_permit` 改用 `_legacy_allowed()` 判断旧直签分支，口径统一。

### 2.2 单条路径空变更 fail-closed（`apply_edit`）

`writer.py:184-203` 空变更分支重构：

- **生产形态**（`legacy_chain_allowed=False`）：
  - `binding is None` → 直接拒绝（“生产形态缺少持久化授权绑定：空变更须先完成授权
    只读核验”），不返回 `changed=False` 成功；
  - `binding` 非空 → 先 `verify_grant_only` 只读核验（不占用、不消费）；核验通过才
    返回 `changed=False`；缺授权 / 伪造 / 撤销 / 过期 / 摘要漂移一律拒绝，零副作用。
- **显式隔离测试形态**（`legacy_chain_allowed=True`）：保留旧无绑定兼容行为，空变更
  不拒绝。

### 2.3 批量路径缺绑定整批拒绝（`apply_batch`）

`writer.py:290-332` 新增生产形态绑定缺失闸门：

- `binding_missing = binding is None and not self._legacy_allowed()`；
- 循环内在范围白名单闸门之后、整批占用闸门之前判定：生产形态缺绑定则逐条记
  `denied` 条目（“生产形态缺少持久化授权绑定：批量写回须经持久化授权核验”），
  不逐本尝试、不产生写入副作用；空变更与写回均不放行；
- 闸门位于 writer 本身的生产执行边界，不只依赖任务 handler 层拦截。

## 三、证据分层

### 3.1 已完成且有源码证据

- 入口 `legacy_chain_allowed` 只读能力属性；writer `_legacy_allowed()` 统一读取。
- 单条空变更：生产形态缺绑定拒绝、有效绑定只读核验通过；隔离形态保留兼容。
- 批量缺绑定：生产形态整批拒绝，不逐本尝试、不放行空变更。
- `_compatible_permit` 旧直签分支统一走 `_legacy_allowed()`，生产形态无绑定不留当场凭证。

### 3.2 已完成且有测试证据（真实服务 + 生产形态装配，无 Mock 核心授权链路）

新增 `tests/test_d5_r3_empty_change_production.py`，真实 `GrantService` + 真实
writer + 真实 `ProtectedOperationEntry`（`isolated_test=False`）+ 真实任务仓储 /
可信任务入口，`tmp_path` 隔离库；断言落到隔离库记录、操作留痕、授权终态等真实副作用。
逐条矩阵见配套文档 `stage2d-impl_D5-R3_测试矩阵与副作用核验.md`。

### 3.3 仅有设计说明、尚未独立验证

- 跨进程 / 跨机器分布式调度并发（挂账项 4）。
- 生产形态 UI 异步落定后的界面刷新时序（本轮断言以隔离库真实副作用为准）。

### 3.4 挂账遗留（不因本轮收口或 D6 开始自动关闭）

沿用 D5 既有挂账，状态标注如下：

1. SecurityContext 生产统一上下文提供者接口（归 04 专题）——**保留挂账**。
2. 归档取源字节只读凭证业务层直签——**保留挂账**。
3. 多对象批量授权 `max_uses=1` 限制——**保留挂账**；本轮 P0 在不放宽该限制前提下
   解决批量模型，`max_uses` 仍为 1。
4. 跨进程、跨机器分布式调度并发——**保留挂账**。
5. 悬挂 `issued` 授权主动回收——**保留挂账**；有效空变更未消费授权保持 `ISSUED`，
   依赖既有重启失效 / 过期机制。
6. `preview_digest` 未按本次重建对象重新计算——**保留挂账**。
7. Qt/PySide6 与非 UI 同进程混跑问题：本轮三路径链复现 `EXIT=3 Aborted`，第五份原始
   记录 `d5_crash_run5.log` 保留不删、不改写为偶发环境错误；后续 UI 与非 UI 分进程
   执行；精确根因证据不足时如实标注未查明。
8. 缺 D4→D5 逐行源码 diff：本机源码根非 Git 仓库、无 D4 基线，本批仅提供文件 / 函数 /
   行号 / 改动说明，待取得基线后补齐逐行对照——**保留挂账**。
9. writer 空变更早退未走持久化核验：R2 已定向处理，R3 进一步收口生产形态缺绑定边界；
   最终口径以独立复核为准。
10. batch-metadata 入口统一性是否仍有其他绕过唯一可信入口的任务创建路径——**保留挂账**，
    以独立复核源码核查为准。

## 四、测试与回归结果（实际执行）

环境：隔离 venv（pytest 9.2.0 / SQLAlchemy 2.1.9 / PySide6 6.12.0），隔离临时库，
不接云端。

| 分组 | 命令口径 | 结果 | 日志 |
| --- | --- | --- | --- |
| R3+R2 定向（R3 八例 + R2 十五例） | `pytest test_d5_r3_empty_change_production.py test_d5_r2_batch_grant.py test_d5_r2_empty_change.py -q` | 23 passed | `d5_r3_directed.log` |
| 相关回归（D4/D5 链 + 并发 + writer） | 8 个相关测试文件 | 153 passed | `d5_r3_related.log` |
| 非 UI 全量 | `pytest tests/ --ignore=<4 个 Qt 文件> -q` | 445 passed, 1 skipped | `d5_r3_full_run_no_ui.log` |
| UI 分进程 | app / b5 / preview 各独立进程 | 8 + 5 + 12 = 25 passed | `d5_r3_ui_split_process.log` |
| UI 三路径链 | 独立进程 | `EXIT=3 Aborted`（既有挂账项 7，第五份原始记录保留） | `d5_crash_run5.log` |

> 三路径链 Aborted 属既有 Qt 混跑崩溃挂账，非本轮 writer / 入口改动引入；堆栈落在
> `resolve_binding` / `verify` / `execute` / `undo` 的库会话与调度线程，与既往四份
> `EXIT=3` 记录同类，根因未查明，不归类为环境偶发。

## 五、修改文件清单与关键行号

详见配套文档 `stage2d-impl_D5-R3_源码改动清单与diff说明.md`。

> 说明：本机源码根非 Git 仓库、无 D4 基线，清单为文件 / 函数 / 行号 / 改动说明，
> **不是逐行前后对照 diff**；逐行差异待取得 D4 基线后补齐（挂账项 8）。

## 六、执行边界与后续顺序

- 本轮只做生产形态空变更 fail-closed 定向收口，不扩大为全项目重新审计，不重审 D3/D4。
- 未连接真实云盘、未写正式数据库、未触碰缤纷云；未执行正式迁移 / 上传 / 删除 / 覆盖。
- 材料归档公开仓后再提交独立复核；通过后按既有归档节奏推送 GitHub，再继续原定 D6，
  保持 D1–D7 完整目标，不新增阶段、不跳阶段、不暂停、不缩减。
- 本报告不自行宣布 D5 通过；测试覆盖不等同生产链路已验证；未验证项不得标记为完成。
