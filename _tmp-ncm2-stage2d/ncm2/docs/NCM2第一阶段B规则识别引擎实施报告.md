# NCM2 第一阶段 B 规则识别引擎实施报告

> 任务编号：NCM2-P1-B-IMPLEMENT（方案 B，项目负责人已授权编码）
> 仓库：https://github.com/loriYu/AO3Reader
> 本轮实施基线：`f5bc14e2ff55a579c5a625cc880438d984df67fe`
> NCM1 参考源码固定 SHA：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
> 性质：L1 识别/建议层只读闭环；本批不写回、不接云端、不做规则持久化编辑。

## 1. 实际实现的功能

本批把 NCM1 的规则识别与建议能力迁入 NCM2，形成可实际使用的只读闭环：

**内建规则数据 → 规则匹配 → 广告诊断 → 元数据建议 → 只读预览 → 用户查看**

具体落地：

1. **内建规则数据（只读常量）**：迁入 NCM1 `DEFAULT_RULES` 7 条正则规则、`DEFAULT_LEXICON` 三类词典（version 17 / status 9 / quality 6）；内建默认广告词表为空（与 NCM1 `RuleStore.ad_keywords = []` 一致）。规则集版本与清单摘要沿用既有留痕口径，摘要可重复计算。
2. **规则引擎纯函数**：规则匹配、按 `(priority, id)` 稳定排序、逐条替换、`max_len` 截断保护、正则合法性与 ReDoS 校验、启用状态与目标类型语义、章节标题识别边界、单条规则异常隔离、空/损坏规则安全默认。纯函数不访问数据库/文件系统/Qt/网络，无跨调用共享可变状态，相同输入结果确定。
3. **广告识别与诊断纯函数**：书头广告（含停止边界）、正文广告规则族、强信号、作者引流与联系方式、导航/推广/群号/谐音拆字、句内网址/圈号/标签串；作话保留、长句剧情保护、高/低置信度分类、简介广告识别与夹心简介建议、不足 6 字边界。诊断结构含 `line_no / rule / confidence / line / context`。
4. **只读候选建议**：复用既有 `metadata / normalize / tags / completion` 模块，产出文件名拆分、归一、标签抽取、简介诊断、书名线索候选；原始 `title / author / platform` 不被覆盖，建议与原值分列；不改 `detect_completion` 三值行为。
5. **只读诊断预览界面**：真实用户入口，支持粘贴样例文本诊断、选择本地资料只读读取；展示命中规则、位置行号、置信度、上下文、标签/简介/书名候选、规则版本与摘要；空结果、异常、读取失败状态齐备；所有展示内容经既有 `redact_extended` 脱敏。

## 2. NCM1 对照情况

| 能力 | NCM1 实现位置（固定 SHA eaa36658） | NCM2 本批落地 | 一致性 |
| --- | --- | --- | --- |
| 内置规则表 | `modules/rules.py` `DEFAULT_RULES` | `rules/constants.py` `DEFAULT_RULES` | 7 条逐字段一致 |
| 三类词典 | `modules/rules.py` `DEFAULT_LEXICON` | `rules/constants.py` `DEFAULT_LEXICON` | 17/9/6 逐字一致 |
| 规则排序/替换 | `modules/rules.py` `enabled_rules`/`apply` | `rules/engine.py` | 排序键、截断、异常跳过一致 |
| 正则合法性/ReDoS | `modules/rules.py` `check_pattern`/`RISK_PATTERNS` | `rules/engine.py` `check_pattern` | 空/超长/语法错/风险正则拒绝一致 |
| 广告词注入 | `modules/adlexicon.py` | `rules/adlexicon.py` | 内存态注入；默认空；命中口径一致 |
| 广告识别诊断 | `modules/adclean.py` 各规则族 | `rules/ad_diagnosis.py` | 规则族/置信度/剧情保护/作话保留一致 |
| 候选建议 | `modules/identify.py` `parse_filename`/`classify` | `rules/suggestion.py` 复用 NCM2 既有 ingest 模块 | 拆分/归一/标签/完结线索一致 |

### 2.1 与 NCM1 的范围裁剪（如实标注，不标注为"完全一致"）

以下 NCM1 行为本批**未迁入**，属授权边界内的范围裁剪，已在测试与核对表中登记：

1. **简介前缀站点元信息剥离未迁**：NCM1 `clean_summary` 先经 `strip_meta_prefix` 剥 `_PREFIX_PATTERNS` 开头站点串；本批 `diagnose_summary` 未迁入该 17 条前缀正则，仅做句级广告诊断。归后续 L2/简介专题。
2. **书头纯符号行与书尾垃圾行判定裁剪**：NCM1 `is_ad_line` 叠加 `_symbol_ratio > 0.5` 纯符号行与 `is_junk_line`（`completion_scan` 书尾垃圾）；本批 `diagnose_head` 裁剪掉这两项，正文/书头诊断不叠加书尾垃圾判定。
3. **置信度映射扩展**：NCM1 `_RULE_CONFIDENCE` 仅 strong/homophone/signoff/nav/market/extra 六族；本批为 `head_label/head_ad/author_note/site_meta/sentence` 补充了置信度映射（high/low），属诊断展示层扩展，不改变 NCM1 既有六族口径。
4. **简介 changed 口径**：NCM1 短路口径 `if not dropped and not trimmed and prefix_stripped == original: return original, False`；本批 `changed` 按 `cleaned_suggestion != stripped` 计算。
5. **adlexicon 模块变量改名**：NCM1 `_EXTRA`/`_EXTRA_PATTERNS`，本批改名 `_EXTRA_AD_KEYWORDS`/`_EXTRA_AD_PATTERNS`，注入与命中语义对齐。
6. **规则持久化未迁**：NCM1 `RuleStore` 的 `load/save/export/import_from/upsert_rule/delete_rule` 与 rules.json 落盘、`chapter_title_patterns`（依赖持久化自定义规则）属 L2，本批不实现。
7. **命名清理与未接线遗留模块未迁**：`naming.py`（build_name/sanitize）、`titleclean.py`、`byline.py` 不在本批范围；其中 titleclean/byline 在 NCM1 主程序本就未接线。

## 3. 新增和修改的代码文件

### 3.1 新增源码（`src/ncm2/rules/`）

| 文件 | 职责 |
| --- | --- |
| `__init__.py` | 包导出：常量/引擎/广告诊断/广告词库/建议/服务 |
| `constants.py` | 内建规则、三类词典、规则集版本、清单摘要留痕 |
| `engine.py` | 规则匹配、`(priority,id)` 排序、替换、截断保护、合法性/ReDoS 校验、章节标题边界 |
| `adlexicon.py` | 进程内存态额外广告词/正则注入与命中判定（不落库） |
| `ad_diagnosis.py` | 书头/正文/简介广告规则族识别、置信度、剧情保护、作话保留、诊断结构 |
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
| `test_ncm2_p1b_rules_data.py` | A1–A5 规则数据/顺序/词典/广告词 |
| `test_ncm2_p1b_engine.py` | B1–B5 引擎；F1–F4 异常隔离 |
| `test_ncm2_p1b_ad_diagnosis.py` | C1–C5 广告诊断；G1 幂等；F1 边界 |
| `test_ncm2_p1b_suggestion.py` | D1–D3 候选建议 |
| `test_ncm2_p1b_service.py` | E2 只读边界；G1 幂等；版本留痕 |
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
- 页头展示规则集版本与清单摘要；空结果/读取失败/异常均有独立状态提示。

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

- 定向规则用例三轮重复运行：68 passed / 轮。
- 全量回归：1353 passed, 2 skipped（2 skipped 为 Windows 专用用例）。
- 既有已关闭批次（D8-1/D8-2/D8-3 C1/D8-5 R1）与入库链路（metadata/normalize/tags/completion/clean）用例随全量回归通过。
