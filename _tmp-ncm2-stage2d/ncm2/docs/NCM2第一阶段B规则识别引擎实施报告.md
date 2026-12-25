# NCM2 第一阶段 B 规则识别引擎实施报告

> 任务编号：NCM2-P1-B-IMPLEMENT（方案 B，项目负责人已授权编码）；复核整改：NCM2-P1-B-REVIEW-FIX、NCM2-P1-B-REVIEW-FIX-2
> 仓库：https://github.com/loriYu/AO3Reader
> 本批交付最终 HEAD：`b06174a8091fd5314bcb064ef837ccfb60b5696f`；本批实际功能提交：`55834fc5f47c0c525ecf9baf58582d82d55722c4`
> REVIEW-FIX-2 整改基线：`9bcf101f54073a076eae32557ef7b74257d58cdb`（本地 main 与 origin/main 一致，未覆盖他人提交、未回退已关闭批次）
> NCM1 参考源码固定 SHA：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
> 性质：L1 识别/建议层只读闭环；本批不写回、不接云端、不做规则持久化编辑。

## 1. 实际实现的功能

本批把 NCM1 的规则识别与建议能力迁入 NCM2，形成可实际使用的只读闭环：

**内建规则数据 → 规则匹配 → 广告诊断 → 元数据建议 → 只读预览 → 用户查看**

具体落地：

1. **内建规则数据（只读常量）**：迁入 NCM1 `DEFAULT_RULES` 7 条正则规则、`DEFAULT_LEXICON` 三类词典（version 17 / status 9 / quality 6）；内建默认广告词表为空（与 NCM1 `RuleStore.ad_keywords = []` 一致）。规则集版本与完整内容摘要沿用既有留痕口径：摘要纳入规则集版本标识、每条规则的 id/name/target/pattern/replacement/enabled/priority、三类词典完整条目，以及本次诊断实际使用的额外广告词与额外正则（正则含表达式内容与编译 flags）；按确定性序列化（固定字段序、列表保序、`ensure_ascii=False`）计算，相同规则内容、相同顺序得到相同摘要，任一规则表达式、替换值、优先级、目标、启用状态、词典条目，或本次额外广告词/正则的增删改、flags 变化摘要必然变化。额外词/正则仅参与单向哈希计算，明文不写入结果、日志或普通审计记录。
2. **规则引擎纯函数**：规则匹配、按 `(priority, id)` 稳定排序、逐条替换、`max_len` 截断保护、正则合法性与 ReDoS 校验、启用状态与目标类型语义、章节标题识别边界、单条规则异常隔离、空/损坏规则安全默认。纯函数不访问数据库/文件系统/Qt/网络，无跨调用共享可变状态，相同输入结果确定。
3. **广告识别与诊断纯函数**：书头广告（含停止边界与纯符号装饰行判定）、正文广告规则族、强信号、作者引流与联系方式、导航/推广/群号/谐音拆字、句内网址/圈号/标签串；作话保留、长句剧情保护、高/低置信度分类、简介广告识别与夹心简介建议、不足 6 字边界。诊断结构含 `line_no / rule / confidence / line / context`。
4. **只读候选建议**：复用既有 `metadata / normalize / tags / completion` 模块，产出文件名拆分、归一、标签抽取、简介诊断、书名线索候选；原始 `title / author / platform` 不被覆盖，建议与原值分列；不改 `detect_completion` 三值行为。
5. **只读诊断预览界面**：真实用户入口，支持粘贴样例文本诊断、选择本地资料只读读取；展示命中规则、位置行号、置信度、上下文、标签/简介/书名候选、规则版本与摘要；空结果、异常、读取失败状态齐备；所有展示内容经既有 `redact_extended` 脱敏。

## 2. NCM1 对照情况

| 能力 | NCM1 实现位置（固定 SHA eaa36658） | NCM2 本批落地 | 一致性 |
| --- | --- | --- | --- |
| 内置规则表 | `modules/rules.py` `DEFAULT_RULES` | `rules/constants.py` `DEFAULT_RULES` | 7 条逐字段一致 |
| 三类词典 | `modules/rules.py` `DEFAULT_LEXICON` | `rules/constants.py` `DEFAULT_LEXICON` | 17/9/6 逐字一致 |
| 规则排序/替换 | `modules/rules.py` `enabled_rules`/`apply` | `rules/engine.py` | 排序键、截断、异常跳过一致 |
| 正则合法性/ReDoS | `modules/rules.py` `check_pattern`/`RISK_PATTERNS` | `rules/engine.py` `check_pattern` | 空/超长/语法错/风险正则拒绝一致 |
| 广告词注入 | `modules/adlexicon.py` | `rules/adlexicon.py` | 额外词/正则经显式上下文参数传入；默认空；命中口径一致；无模块级跨调用可变状态 |
| 广告识别诊断 | `modules/adclean.py` 各规则族 | `rules/ad_diagnosis.py` | 规则族/置信度/剧情保护/作话保留/纯符号行一致 |
| 候选建议 | `modules/identify.py` `parse_filename`/`classify` | `rules/suggestion.py` 复用 NCM2 既有 ingest 模块 | 拆分/归一/标签/完结线索一致 |

### 2.1 与 NCM1 的范围裁剪（如实标注，不标注为"完全一致"）

以下 NCM1 行为本批**未迁入**，属授权边界内的范围裁剪，已在测试与核对表中登记：

1. **简介前缀站点元信息剥离未迁**：NCM1 `clean_summary` 先经 `strip_meta_prefix` 剥 `_PREFIX_PATTERNS` 开头站点串；本批 `diagnose_summary` 未迁入该 17 条前缀正则，仅做句级广告诊断。归后续 L2/简介专题。
2. **书尾垃圾行判定裁剪**：NCM1 `is_ad_line` 叠加 `is_junk_line`（`completion_scan` 书尾垃圾）；本批 `diagnose_head` 不叠加书尾垃圾判定。纯符号装饰行（`_symbol_ratio > 0.5`）已在复核整改中补回，对齐 NCM1 `_symbol_ratio` 实现与判定顺序。
3. **置信度映射扩展**：NCM1 `_RULE_CONFIDENCE` 仅 strong/homophone/signoff/nav/market/extra 六族；本批为 `head_label/head_ad/symbol_deco/author_note/site_meta/sentence` 补充了置信度映射（high/low），属诊断展示层扩展，不改变 NCM1 既有六族口径。
4. **简介 changed 口径（复核整改已对齐）**：NCM1 短路口径 `if not dropped and not trimmed and prefix_stripped == original: return original, False`；本批未迁 `strip_meta_prefix`（`prefix_stripped == original` 恒成立），`changed` 按 NCM1 口径短路：既无整句删除（`dropped`）、也无片段裁剪（`trimmed`）时判未改动；有删除/裁剪时按 `body != stripped` 判断是否有差异。
5. **adlexicon 会话状态（复核整改已消除）**：NCM1 用模块级可变列表在进程内注入一次；本批复核整改去除模块级可变状态，额外广告词/正则由诊断调用参数显式传递，一次诊断注入不污染下一次，并发诊断互不影响；命中语义与 NCM1 一致。
6. **规则持久化未迁**：NCM1 `RuleStore` 的 `load/save/export/import_from/upsert_rule/delete_rule` 与 rules.json 落盘、`chapter_title_patterns`（依赖持久化自定义规则）属 L2，本批不实现。
7. **命名清理与未接线遗留模块未迁**：`naming.py`（build_name/sanitize）、`titleclean.py`、`byline.py` 不在本批范围；其中 titleclean/byline 在 NCM1 主程序本就未接线。

### 2.2 复核整改（NCM2-P1-B-REVIEW-FIX）四项缺陷修复

独立复核发现的四项缺陷，本轮仅修复以下范围，未扩大功能：

1. **rule_digest 摘要覆盖范围**：原实现仅对规则 ID 清单计算摘要；已改为完整规则内容摘要（版本标识 + 规则七字段 + 三类词典），确定性序列化，补充字段变异/词典变异/重复计算一致性测试。
2. **adlexicon 跨调用全局可变状态**：删除模块级 `_EXTRA_AD_KEYWORDS`/`_EXTRA_AD_PATTERNS` 及 setter，额外词/正则改为 `clean_extra_keywords`/`compile_extra_patterns` 整理后经调用参数显式传入；补充单会话隔离、跨会话隔离、并发隔离与重复诊断稳定性测试。
3. **书头纯符号行识别补回**：对齐 NCM1 `adclean.is_ad_line` 与 `_symbol_ratio`，新增 `symbol_deco` 规则族（high 置信度），判定顺序为纯符号 → 来源标签 → 书头广告 → 额外词；补充正向纯符号样例与章节标题/短标题/普通剧情反例保护，停止边界回归保持通过。
4. **简介 changed 语义对齐**：按 NCM1 `clean_summary` 完整短路逻辑维护 `dropped/trimmed` 计数，覆盖无广告、仅剥前缀、广告删除、夹心清理、短简介、空简介场景；补充逐项对照测试，只产出诊断与建议，不执行回写。

### 2.3 REVIEW-FIX-2 自定义规则摘要与诊断上下文一致性

本轮仅补 REVIEW-FIX 遗留的一致性缺口，未扩大功能：

1. **摘要纳入本次诊断额外上下文**：`compute_rule_digest` 在版本标识、规则七字段、三类词典之外，纳入本次诊断实际使用的额外广告词（保序去重后条目）与额外正则（每条表达式内容 + 编译 flags 整数）；增加/删除/修改广告词或正则、flags 变化均使摘要变化；相同内容重复计算摘要一致。
2. **一次诊断固定同一份不可变快照**：`diagnose_text` 入口用 `adlexicon.build_context` 把传入的广告词/正则统一规范化为不可变元组快照，正文、书头、简介、候选建议四处复用同一份快照，不重复消费生成器、各步骤不拿到不同词表；摘要基于同一份快照计算；并发诊断各自携带独立上下文，互不污染。
3. **隔离与一致性测试**：补充不传词 vs 传词、同词重复一致、改词、正则增/改/删、flags 不同、规则 name 变异等摘要断言；生成器输入时正文/书头/简介共用完整词表；并发两会话不同词表结果与摘要各自正确。

## 3. 新增和修改的代码文件

### 3.1 新增源码（`src/ncm2/rules/`）

| 文件 | 职责 |
| --- | --- |
| `__init__.py` | 包导出：常量/引擎/广告诊断/广告词库/建议/服务 |
| `constants.py` | 内建规则、三类词典、规则集版本、完整内容摘要留痕 |
| `engine.py` | 规则匹配、`(priority,id)` 排序、替换、截断保护、合法性/ReDoS 校验、章节标题边界 |
| `adlexicon.py` | 纯函数：额外广告词/正则整理编译与命中判定，上下文显式传参，无模块级可变状态（不落库） |
| `ad_diagnosis.py` | 书头（含纯符号装饰行）/正文/简介广告规则族识别、置信度、剧情保护、作话保留、诊断结构 |
| `suggestion.py` | 复用既有 ingest 模块的只读候选建议（拆分/归一/标签/完结线索/书名线索） |
| `service.py` | 诊断编排：规则引擎 + 广告诊断 + 候选建议聚合，只读结果结构 |

### 3.2 新增 UI 源码

| 文件 | 职责 |
| --- | --- |
| `src/ncm2/ui/pages/rules_diagnosis_page.py` | 只读诊断预览页：样例/本地资料诊断、疑点表格、候选区、版本摘要、空/异常/失败状态 |

### 3.3 修改既有源码

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/ui/pages/__init__.py` | 导出 `RulesDiagnosisPage` |
| `src/ncm2/ui/main_window.py` | 导航项增加"规则诊断"；构造页面并装入栈；隐私刷新遍历纳入该页 |

### 3.4 新增测试（`tests/`）

| 文件 | 覆盖验收项 |
| --- | --- |
| `test_ncm2_p1b_rules_data.py` | A1–A5 规则数据/顺序/词典/广告词；摘要完整性（确定性、规则字段/name/词典变异、额外词/正则增删改、正则 flags 变异、同 ID 不同表达式） |
| `test_ncm2_p1b_engine.py` | B1–B5 引擎；F1–F4 异常隔离 |
| `test_ncm2_p1b_ad_diagnosis.py` | C1–C5 广告诊断；G1 幂等；F1 边界；额外词上下文隔离/并发隔离；纯符号正反样例；简介 changed 逐项对照 |
| `test_ncm2_p1b_suggestion.py` | D1–D3 候选建议 |
| `test_ncm2_p1b_service.py` | E2 只读边界；G1 幂等；版本留痕；生成器输入快照一致性；并发不同词表隔离与摘要正确性 |
| `test_ncm2_p1b_ui.py` | E1 预览一致性；H1/H2 隔离；I1 脱敏；G2 版本留痕 |

## 4. 核心调用链

### 4.1 文本诊断链路

```
用户粘贴文本 / 选择本地资料（UI 页）
  → RuleDiagnosisService.diagnose_text / diagnose_file
      → ad_diagnosis.diagnose_body（正文规则族定位）
      → ad_diagnosis.diagnose_head（书头停止边界）
      → ad_diagnosis.diagnose_summary（简介广告建议）
      → suggestion.suggest（复用 metadata/normalize/tags/completion 候选）
  → 只读结果结构（rule_set_version / rule_digest / body_issues / head_issues /
    summary_diagnosis / suggestion / completion）
  → 页面渲染（经 redact_extended 脱敏）
```

### 4.2 规则引擎链路

```
engine.apply(text, target, max_len, rules)
  → engine.enabled_rules(rules, target)：过滤 enabled、target∈(target,"all",None)，按 (priority,id) 排序
  → 逐条 engine.check_pattern 校验；非法/风险正则跳过
  → re.sub 替换；re.error 单条跳过
  → sample + text[max_len:] 截断保护
```

### 4.3 候选建议链路

```
suggestion.suggest(filename, body, existing_summary, existing_tags, existing_platform)
  → engine.apply(filename stem, target="filename") 文件名规则候选
  → normalize.normalize_title / normalize_author / normalize_platform
  → tags.parse_tags（旧 JSON 容错）
  → completion.detect_completion（三值只读线索，不改语义）
```

## 5. 用户实际操作入口

- 主窗口左侧导航"规则诊断"页进入。
- 可直接在文本框粘贴待诊断正文样例，点"诊断文本"；或点"选择本地资料…"选择隔离/本地资料只读读取后诊断。
- 疑点表格展示：行号、规则族、置信度、命中行、上下文。
- 候选区展示：书名候选、作者候选、来源平台、标签、简介疑似广告标记。
- 页头展示规则集版本与完整内容摘要；空结果/读取失败/异常均有独立状态提示。

## 6. 副作用边界

本批严格保持只读：

- 不写文件、不写本地库、不触发云端取回/上传/对账；
- 诊断候选/建议均为只读线索，不回填书目、不自动裁决；
- 不触发清洗任务完成状态，不解除挂账① fail-closed，不恢复缤纷 S3；
- 规则为代码内建只读常量，不新增数据库表、不新增 rules.json、不实现规则持久化编辑。

## 7. 未完成内容和限制

1. 规则增删改、启停、优先级持久化、导入导出、用户自定义广告词/词典编辑——L2 范围，本批未实现。
2. 正式资料正文清洗写回、文件覆盖/删除/重命名、本地正本备份与回滚落地——L2。
3. 标签/简介/书名自动回填、批量标签重打——L2。
4. 简介前缀站点元信息剥离（`strip_meta_prefix`/`_PREFIX_PATTERNS`）未迁入，归后续简介专题。
5. 书尾垃圾行判定（`completion_scan.is_junk_line`）未迁入；正文/书头诊断不叠加书尾垃圾判定。
6. 资料库选书读正本诊断的接入链路（reader.get_detail / PathGuard 只读网关）待后续核对；本批页面支持粘贴文本与文件选择只读读取。
7. Windows/NTFS 行为本环境无法实测，测试报告如实标注未运行。
8. 规则持久化口径（本地 rules.json vs 入库全局）属 L2 决策，本批不代决。

## 8. 测试与回归结论

- 定向规则用例：90 passed（rules_data 13 / engine 25 / ad_diagnosis 31 / suggestion 7 / service 7 / ui 7）。
- 全量回归：1375 passed, 2 skipped（2 skipped 为 Windows 专用用例，Linux 环境如实标注）。
- 既有已关闭批次（D8-1/D8-2/D8-3 C1/D8-5 R1）与入库链路（metadata/normalize/tags/completion/clean）用例随全量回归通过。
