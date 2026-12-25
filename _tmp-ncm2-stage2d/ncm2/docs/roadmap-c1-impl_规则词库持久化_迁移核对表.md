# NCM2 C1 动态广告规则词库持久化与管理 —— 迁移核对表

> 批次编号：NCM2-C1-IMPL
> NCM1 固定参考 SHA：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（快照 `_tmp-ncm1-source-audit/source/novelcloud/`）
> P1-B 最终 HEAD：`43e21c39e642fd72a53f7d5ccc1a8583ce97c722`
> 工作起点 HEAD：`e6252529f473fee863eb448a393218e69bb671d5`（P2 关闭后，与 `origin/main` 一致）

## 1. 本批迁入范围（对应闭环回执 §4 第 1 步）

动态广告规则的持久化存储与维护：用户新增/查看/修改/启用/停用/删除规则；规则类型覆盖关键词、短语、正则；留存来源、创建时间、版本、适用范围、误判反馈备注；新规则即时参与后续新资料只读诊断，并进入规则摘要。

## 2. NCM1 源码依据与调用链

| 能力 | NCM1 位置（固定 SHA `eaa36658`） | 说明 |
| --- | --- | --- |
| 规则仓储 | `modules/rules.py` `RuleStore` L133–L346 | `upsert_rule` / `delete_rule`、启停 / 优先级、`add_ad_keyword` / `remove_ad_keyword`、`export/import_from`、`on_changed` 回调 |
| 规则校验 | `modules/rules.py` `check_pattern` / `RISK_PATTERNS` | 空 / 超 300 字符 / `re.error` / 嵌套量词灾难性回溯拒绝 |
| 词典 / 内建规则 | `modules/rules.py` `DEFAULT_RULES` / `DEFAULT_LEXICON` | 已在 P1-B 迁入 `rules/constants.py`，本批不重复 |
| 注入层 | `modules/adlexicon.py` | 已在 P1-B 迁入 `rules/adlexicon.py`（不可变上下文快照） |
| 规则管理页 | `ui/pages.py` `RulesPage` | 浏览 / 编辑 / 启停 / 删除入口 |

NCM1 调用链：`RulesPage` → `RuleStore.upsert_rule/set_enabled/delete_rule` → 落 `rules.json` → `on_changed` 回调外部脚本；诊断时由 `adlexicon` 把 `ad_keywords` / 自定义正则注入命中判断。

## 3. NCM2 现状与本批落地对照

| 子能力 | 本批前 NCM2 现状 | 本批落地 |
| --- | --- | --- |
| 规则持久化 | 无表、无文件；额外词/正则仅经诊断上下文临时传入，重启即失 | 隔离 SQLite 新表 `ad_rules`（schema 14→15）；重启后规则仍有效 |
| 规则 CRUD | 无 | `AdRuleStore.upsert_rule / get_rule / list_rules / set_enabled / delete_rule` |
| 规则类型 | 仅内建规则常量 | `keyword`（子串、忽略大小写）、`regex`（`search`、忽略大小写） |
| 元数据 | 无 | 名称、类型、内容、范围（all/body/head/summary）、启停、优先级、来源、版本、反馈备注、创建/更新时间（UTC） |
| 校验 | 引擎 `check_pattern` 仅用于内建替换规则 | 正则规则复用 `engine.check_pattern`（空 / 超长 / 语法 / ReDoS）；关键词非空与长度上限 |
| 诊断接入 | 显式 `extra_ad_keywords/extra_ad_patterns` 入参 | 注入 `AdRuleStore` 后，启用规则并入本次不可变快照；与显式 extra 叠加；进入 `compute_rule_digest` |
| 管理界面 | 仅只读诊断预览页 `RulesDiagnosisPage` | 新增 `RulesLibraryPage`：列表 + 新增 / 编辑 / 启停 / 删除 / 刷新 |
| 损坏处理 | — | 库不可读 / 行字段越界抛 `RuleStoreError`（fail-closed），不静默回退空表、不丢用户规则 |

## 4. 与 NCM1 的刻意差异（不照搬旧缺陷）

| 项 | NCM1 | NCM2 本批 | 依据 |
| --- | --- | --- | --- |
| 持久化载体 | 本地 `rules.json`（JSON 文件） | 隔离 SQLite `ad_rules` 表 | NCM2 生产持久化体系统一走 SQLite（mode_state/grant/audit/tasks/review/clean/credential 全部入库）；事务、并发、损坏校验更稳；矩阵挂账的 `rules.json vs 入库` 口径本批拍板为**入库** |
| 损坏加载 | `load()` `except Exception: return` 静默吞掉并回退默认 | 读取/装配失败抛 `RuleStoreError`，不伪装正常空表 | 任务书第 6 条；fail-closed 口径 |
| 可变会话状态 | 模块/实例内可变列表，`on_changed` 回调外部脚本 | 仓储不缓存跨会话词表；每次诊断从库内现取不可变快照；无模块级全局可变状态 | P1-B 不可变 `DiagnosisContext` 与并发隔离延续 |
| 外部脚本联动 | `on_changed` 回调手机端 Scriptable 脚本 | 不接入；回调链属旧版外部集成，不在本批范围 | 闭环回执 §1 C1 备注 |
| 词典导入导出 | `export/import_from` | 未迁入 | 属规则管理扩展，后续按需；本批只做 CRUD 与诊断接入 |

## 5. 字段映射（NCM1 规则字典 → NCM2 `ad_rules` 行）

| NCM1 规则字段 | NCM2 列 | 备注 |
| --- | --- | --- |
| `id` | `id`（PK，`u-<uuidhex>`） | 稳定排序键之一 |
| `name` | `name` | 可空，截断 200 |
| `target` | `target` | all/body/head/summary，默认 all |
| `pattern` | `pattern` | 关键词文本或正则表达式 |
| `replacement` | — | 本批规则为广告诊断规则，不做替换；文件名替换规则属命名清理专题，不在本批 |
| `enabled` | `enabled` | 停用规则不进入诊断快照 |
| `priority` | `priority` | 默认 100，`(priority, id)` 稳定排序 |
| （新增） | `rule_type` | keyword / regex |
| （新增） | `source` | 来源，默认 `manual` |
| （新增） | `version` | 每次修改 / 启停递增 |
| （新增） | `feedback` | 误判反馈备注，仅留字段，不接回流闭环 |
| （新增） | `created_at` / `updated_at` | UTC |

## 6. 本批明确不迁入

- 规则词典（lexicon）的增删维护、规则导入 / 导出、测试实验室；
- 旧资料重新扫描、清洗预览、旧资料写回、单本 / 批量清洗；
- 把用户标记的广告片段自动变成删除规则；
- 简介重抽与数据库写回、书尾垃圾行清理、文件命名清理、byline/titleclean；
- L2/L3 其他清洗能力与云端动作。
