# NCM2 C1 动态广告规则词库持久化与管理 —— 实施报告

> 批次编号：NCM2-C1-IMPL
> 工作起点 HEAD：`e6252529f473fee863eb448a393218e69bb671d5`

## 1. 下一批迁入什么

承接闭环回执 §4 既定顺序的第 1 步：**规则词库持久化 + 动态规则上下文落地**。

- 规则持久化到隔离 SQLite（`ad_rules` 表），重启后仍有效；
- 支持关键词 / 短语 / 正则三类规则的新增、查看、修改、启用、停用、删除；
- 留存来源、创建时间、版本、适用范围、误判反馈备注；
- 启用规则即时并入后续新资料的只读诊断，并进入规则摘要；
- 提供简洁管理界面；损坏 / 不可用时 fail-closed，不静默丢规则。

## 2. 为何按现有蓝图先做它

- 闭环回执 §4 依赖链：规则词库持久化与管理是后续旧资料重扫（C2）、预览确认（C3）、清洗写回（C4）、保护恢复（C5）的前置；规则没有可持久维护的载体，后续闭环无从谈起。
- P1-B 已落地不可变诊断上下文与完整规则摘要，本批在其上叠加持久化规则源，复用既有 `DiagnosisContext` / `compute_rule_digest`，不另造诊断系统。
- 矩阵 P12 / A25 C1 条目既定缺口即"规则持久化、CRUD/启停、管理 UI"，本批正是该缺口；不重排总体规划。

## 3. NCM1 对应源码与调用链

- `modules/rules.py` `RuleStore` L133–L346：规则 upsert/delete、启停/优先级、`add_ad_keyword/remove_ad_keyword`、`export/import_from`、`on_changed`；
- `modules/rules.py` `check_pattern` / `RISK_PATTERNS`：正则合法性与 ReDoS 校验；
- `modules/adlexicon.py`：广告词 / 正则注入命中；
- `ui/pages.py` `RulesPage`：规则管理界面。

详细字段与差异对照见《迁移核对表》。

## 4. NCM2 当前缺失与本批补位

| 层 | 缺失项 | 落地文件 |
| --- | --- | --- |
| 表结构 | 无规则表 | `library/orm.py`：`AdRuleRow`（`ad_rules`）；`db/database.py`：schema 14→15（`create_all` 建新表，无补列） |
| 仓储 | 无规则读写 | `rules/rule_store.py`：`AdRuleStore` + `RuleView` + `RuleStoreError` |
| 诊断编排 | 规则只能临时传入 | `rules/service.py`：`RuleDiagnosisService` 可选注入 `rule_store`，启用规则并入快照与摘要 |
| 装配 | 无词库服务槽 | `context.py`：`rule_store` 槽 + `attach_rule_store`；`ui/app.py` 装配注入 |
| 界面 | 仅只读诊断页 | `ui/pages/rules_library_page.py`：`RulesLibraryPage`；`ui/main_window.py` 条件挂载导航 |

## 5. 交付后用户实际可用什么

- 在"规则词库"页查看全部规则；新增关键词 / 短语 / 正则规则，填名称、范围、优先级、来源、反馈备注；
- 编辑已有规则、启用 / 停用、删除；操作落库，重启软件后规则仍在；
- 新增 / 启用的规则立刻参与后续新资料的广告诊断（诊断结果与规则摘要随之反映该规则）；停用 / 删除后不再命中；
- 规则内容在展示前经既有 `redact_extended` 脱敏。

## 6. 明确不属于本批

- 旧资料重新扫描（单本 / 多选 / 批量）；
- 清洗预览、人工确认、单本 / 批量清洗与旧资料写回；
- 自动把标记广告片段变成删除规则；
- 规则导入 / 导出、词典增删、规则测试实验室；
- 简介重抽写回、书尾垃圾行、命名清理、byline/titleclean；
- 任何云端上传 / 下载 / 删除 / 覆盖。

## 7. 依赖、测试与安全边界

### 7.1 依赖

- 复用 P1-B：`adlexicon.build_context` / `DiagnosisContext`、`engine.check_pattern`、`constants.compute_rule_digest`；
- 持久化复用既有 `Database.session` 短事务（RLock 串行化、WAL + FULL）；
- 未接入授权闸门 / 审计服务：规则维护属本地诊断元数据，不触碰资料正文与云端；后续清洗写回动作仍受既有 04 闸门 / 执行入口 / 审计约束。

### 7.2 测试隔离

- 全部用 `tmp_path` 隔离库；不连正式资料库、正式资料目录、真实云端；
- 校验：空内容、非法类型 / 范围、非法正则、ReDoS、超长；
- 持久化重启复读、版本递增、创建时间保留、启停 / 删除、快照分流与停用排除、新鲜取数无缓存、服务层并入摘要、损坏 / 缺表 fail-closed；
- 既有 P1-B / P2 规则测试与全量回归不破坏。

### 7.3 安全边界

- 规则只参与只读诊断 / 扫描，不自动改写任何已入库资料；
- 不缓存跨会话可变词表，不退回模块级全局可变状态；
- 不削弱既有授权、审计、路径守卫与写入保护机制；
- 数据异常 / 损坏 fail-closed，不伪装正常加载、不静默丢用户规则。

## 8. 完成标准

1. 规则 CRUD 与启停 / 删除落隔离库，重启复读有效；
2. 关键词 / 短语 / 正则三类规则可维护，元数据字段留痕；
3. 启用规则即时进入诊断快照与规则摘要，停用 / 删除后退出；
4. 非法规则被校验拒绝；损坏 / 缺表显式报错；
5. 定向与全量隔离测试通过；未运行 Windows 测试如实标注。

## 9. 修改文件清单（实际作用）

### 9.1 业务源码

- `src/ncm2/library/orm.py`：新增 `AdRuleRow`（`ad_rules`）与类型 / 范围常量；补 `timezone` 导入。
- `src/ncm2/db/database.py`：`SCHEMA_VERSION` 14→15；新表由 `create_all` 建立。
- `src/ncm2/rules/rule_store.py`：新增规则仓储（CRUD、校验、诊断快照装配、fail-closed）。
- `src/ncm2/rules/service.py`：诊断服务可选注入 `rule_store`，并入快照与摘要。
- `src/ncm2/rules/__init__.py`：导出 `rule_store`。
- `src/ncm2/context.py`：新增 `rule_store` 槽位与 `attach_rule_store`。
- `src/ncm2/ui/app.py`：装配 `AdRuleStore` 并传入主窗口。
- `src/ncm2/ui/main_window.py`：条件挂载规则词库页与导航；隐私刷新遍历。
- `src/ncm2/ui/pages/__init__.py`：导出 `RulesLibraryPage`。
- `src/ncm2/ui/pages/rules_library_page.py`：规则管理页。

### 9.2 测试

- `tests/test_ncm2_c1_rule_store.py`：仓储 / 校验 / 快照 / 服务接入 / fail-closed 共 21 例。
- `tests/test_ncm2_c1_rule_ui.py`：页面渲染 / 启停删除 / 主窗口条件挂载共 3 例。
