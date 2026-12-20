# NCM 2.0 · D4 复核整改报告：旧路径收口核查 + 生产 fail-closed

> 对应复核意见两项遗留。本轮不扩大审计范围，不重审 D3；隔离临时库，不接真实云盘、不写正式库、不触碰正式资料与缤纷云。
> 基线：D4 编码前 406 passed / 1 skipped；D4 编码后 425 passed / 1 skipped；本轮整改后 430 passed / 1 skipped。

## 一、复核结论对照

| 复核遗留项 | 本轮处置 | 状态 |
| --- | --- | --- |
| 1. writer / archive 旧直签路径收口 | 全量调用点与绕过分支核查，结论见 §二；注入服务后旧路径必然被入口拒绝；彻底改造（context_json 写 grant_id、handler 回读重建 binding）归 D5，已挂追踪，不因 D5 开始关闭 | 核查闭环，残余改造归 D5 |
| 2. GrantService 缺失生产 fail-closed | 生产装配期 + 执行入口双层 fail-closed；隔离测试兼容须显式 `isolated_test=True`；补 5 项定向测试 | 本轮闭环 |

## 二、整改项 1：旧直签路径收口与绕过分支核查

### 2.1 旧直签调用点盘点（源码现状）

业务层副作用只经统一执行入口 `ProtectedOperationEntry.execute` 分发；适配器（LocalFileGateway / ArchiveStorage / MetadataGateway）仅在入口内部构造、内部装配锚点，业务层不直接持有适配器实例。

| 编排层 | 方法 | 位置 | 动作 | 是否经持久化授权核验 |
| --- | --- | --- | --- | --- |
| `library/writer.py` | `apply_edit` | L139；`issue_permit` L179；`execute` L195 | METADATA_WRITE | 注入 GrantService 后：无 binding → 入口拒绝（见 §2.2） |
| `library/writer.py` | `undo` | L280；`issue_permit` L308；`execute` L322 | METADATA_WRITE | 同上 |
| `library/archive_service.py` | 取源字节 | L251；`execute` L255 | READ_ONLY_QUERY（只读，不占写授权） | 只读链，不触发持久化占用 |
| `library/archive_service.py` | 归档写入 | L269；`execute` L273 | WRITE | 注入 GrantService 后：无 binding → 入口拒绝 |

### 2.2 注入服务后旧路径是否必然拒绝（结论：是）

入口 `execute` 首次持久化核验分支（`security/entry_point.py` L136–147）：
- 已装配 `grant_service` 且为写 / 副作用 → 调 `_authorize_grant(operation, binding)`；
- `_authorize_grant`（L207）在 `binding is None` 时直接拒绝（L212–215，"缺少持久化授权绑定：受保护副作用须持授权记录"），不进入适配器分发。

writer/archive 上述旧路径调用 `execute` 时**未传 binding**，因此在 GrantService 已注入的生产形态下，旧当场凭证（Permit）即使签发通过，也会在持久化核验闸门被拒，文件 / 数据库无副作用。该路径已由既有定向用例 `test_side_effect_without_binding_denied` 覆盖（注入服务、无 binding → DENIED、目标不落盘）。

### 2.3 是否存在其他执行入口 / 恢复入口 / 异常分支绕过

全仓检索适配器引用与 `execute` / `issue_permit` 调用点：

- 适配器类仅被 `entry_point.py` 导入与构造；`library/reader.py` 的 `s.execute(...)` 为 SQLAlchemy 只读查询，非副作用；`db/database.py` 为连接 PRAGMA 初始化。
- 任务调度 `tasks/scheduler.py`：`_execute`（L236）把入口实例 `self._entry` 传给登记 handler（L249）；handler（archive）经归档服务 → 入口，不直接取适配器。
- 任务恢复 `tasks/recovery.py`：只做状态归位，结果不确定转 INTERRUPTED 待核验，**不自动重放副作用**，不绕过许可 / 授权机制。
- 未发现第二处副作用执行入口、独立恢复重放入口，或异常分支绕过持久化核验直调适配器。

### 2.4 唯一可信入口构造 binding 的口径（D5 落地约束）

- 授权绑定快照（`AuthorizationBinding`）只能由唯一任务提交入口在授权 `confirm` 成功后构造；`grant_id` 由 GrantService 生成落库，仅作定位句柄。
- 业务调用方 / 编排层不得自行拼装 grant_id、对象集合或摘要上下文；入口核验始终从当前任务与实际对象重新构造核验快照，与 GrantRecord 的对象、Action、scope、target、param_digest、preview_digest 逐项比对。
- 现状残余：writer/archive 旧路径仍当场 `issue_permit`、`context_json` 尚未写 grant_id、handler 回读重建 binding 未完成 —— 这部分随 D5 任务链收口，本轮保留过渡口径，但生产注入服务后旧路径已被闸门拒绝，不构成可放行旁路。

## 三、整改项 2：生产 fail-closed（GrantService 缺失）

### 3.1 问题

原实现 `if self._grant_service is not None and side_effect:`：服务未注入时跳过持久化核验，回退旧当场凭证链放行副作用。复核要求生产模式缺服务必须拒绝，且装配失败不得退回旧 Permit 路径；旧 M5b 隔离测试兼容须显式标注，不能成为生产默认。

### 3.2 实现（双层 fail-closed）

**(a) 入口层 `security/entry_point.py`**

- 构造新增仅关键字参数 `isolated_test: bool = False`（L57–59），存 `self._isolated_test`（L69）。
- 首次核验分支（L136–147）对写 / 副作用：
  - `grant_service` 非空 → 走持久化核验 / 占用（现状不变）；
  - `grant_service` 为空且**非**隔离测试 → `DENIED`："生产模式未装配持久化授权服务，拒绝写 / 副作用；旧当场凭证链不得作为生产放行"；
  - `isolated_test=True` → 显式隔离测试形态，保留 M5b 旧当场凭证链。
- 锁内二次核验（L183–185）条件不变；生产缺服务已在首次核验拒回，不会到达锁内。

**(b) 装配层 `context.py` · `attach_protected_entry`（L53）**

- 新增 `isolated_test: bool = False`（L53）。
- 生产装配（默认）取到 `grant_service is None` 时，装配期即 `RuntimeError` 拒绝（L79–82："生产装配：授权服务未先挂载，拒绝装配可放行写 / 副作用的执行入口"），不留下"缺服务却可放行"的入口实例。
- 透传 `isolated_test` 到入口构造（L83–87）。

**(c) 生产装配链证据 `ui/app.py`**

`Ncm2Application.__init__` 顺序：`attach_database`（L44）→ `attach_grant_service(db)`（L48，先实例化 + 启动恢复，失败向上抛出、失败关闭）→ `attach_protected_entry(db)`（L49）。授权服务先于入口挂载；若授权服务恢复失败，应用在装配期即中止，不进入可用副作用状态。

### 3.3 隔离测试标注盘点

既有 M5b 契约层隔离测试构造入口时已显式标注 `isolated_test=True`，覆盖：`test_entry_point.py`、`test_archive.py`、`test_archive_service.py`、`test_archive_task.py`、`test_gateway.py`、`test_task_entry_integration.py`、`test_tags_group_preservation.py`、`test_writer_metadata.py`、`test_writer_batch_task.py`、`test_writer_batch_scope.py`、`test_writer_preview_consistency.py`、`test_context.py`、`test_ui_b5.py`、`test_ui_preview_consistency.py`。`test_d4_grant_entry.py` 注入真实 GrantService，走生产严格形态，不加隔离标注。

## 四、新增 / 修改测试（`tests/test_d4_grant_entry.py`）

新增 5 项定向用例：

| 用例 | 验证点 |
| --- | --- |
| `test_production_entry_without_grant_service_denies_side_effect` | 生产默认缺服务，持有效当场凭证写 WRITE → DENIED，理由含"未装配持久化授权服务"，目标不落盘 |
| `test_production_entry_missing_service_read_only_still_allowed` | 生产缺服务不拦截只读；只读不占写授权记录 |
| `test_isolated_test_entry_explicit_legacy_chain` | 显式 `isolated_test=True` 无服务时保留旧链（兼容仅隔离测试开放） |
| `test_production_assembly_without_grant_service_raises` | 装配期：生产未先挂授权服务 → `RuntimeError` 匹配"授权服务未先挂载" |
| `test_isolated_assembly_explicit_flag_allows_entry` | 隔离装配显式标记后可构造旧链入口 |

## 五、测试结果（隔离库）

| 范围 | 结果 | 日志 |
| --- | --- | --- |
| 定向 `test_d4_grant_entry.py` | **24 passed**（原 19 + 新增 5） | `stage2d_D4_directed_result.txt` |
| 相关回归（入口 / 写回 / 归档 / 授权服务 / 集成 / 启动装配 / 上下文 / UI 隔离装配） | **282 passed** | `stage2d_D4_relevant_result.txt` |
| 全量回归 | **430 passed, 1 skipped**（23.70s） | `stage2d_D4_pytest_result_full.txt` |

- skipped 仍为既有 symlink 权限项（WinError 1314，环境不允许创建符号链接），非本轮新增。
- 无新增失败；既有 406 全量用例保持通过。

## 六、改动文件与关键位置

生产：
- `ncm2/src/ncm2/security/entry_point.py`：构造 `isolated_test`（L48–69）；fail-closed 首次核验（L136–147）；`_authorize_grant`（L207）；`_reverify_consume_grant`（L245）。
- `ncm2/src/ncm2/context.py`：`attach_protected_entry` 装配期 fail-closed（L53、L79–87）。
- 既有 D4 生产件：`action_mapping.py`、`grant_binding.py`、`writer.py`、`archive_service.py`、`ui/app.py`、`security/__init__.py`（沿上一轮，未在本轮改动）。

测试：`tests/test_d4_grant_entry.py`（新增 5 用例）；14 个既有隔离测试文件补 `isolated_test=True` 标注。

完整 diff：`stage2d_D4_rework.diff`（23 文件，覆盖 ncm2/src 与 ncm2/tests）。

## 七、遗留与风险（不冒充已闭环）

1. **D5 任务链接口**：`context_json` 写 grant_id、handler 回读重建 `AuthorizationBinding`、writer/archive 旧直签路径彻底改为经授权记录签发，归 D5 任务链；本轮已确认注入服务后旧路径被闸门拒绝，无生产旁路。
2. **上下文提供者**：`SecurityContext` 仍为隔离环境固定 local/rw 快照；生产真实运行模式 / 授权实时联动由 04 专题提供者接口接入，本批未验收。
3. **审计事件落库**：归 D6；云端只读 / 远端适配器归后续批次。
4. 本轮未接真实云盘、未写正式库；所有副作用验证使用 `tmp_path` 隔离临时库与隔离目录。
