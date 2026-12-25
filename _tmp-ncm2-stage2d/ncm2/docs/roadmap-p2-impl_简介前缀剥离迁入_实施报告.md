# NCM2 P2 简介前缀元信息剥离 —— 实施报告

> 批次：NCM2-P2-IMPL
> 任务书：将 NCM1 `modules/adclean.py` 的 15 条 `_PREFIX_PATTERNS` 与 `strip_meta_prefix()` 完整剥离语义迁入 NCM2，接入现有 `rules/ad_diagnosis.py` 的 `diagnose_summary()` 只读简介诊断链路。
> NCM1 固定 SHA：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
> 工作起点 HEAD：`ea6d27aedf2276885c5123be80301b5d307a22e1`（P1-B 最终 HEAD `43e21c39e642fd72a53f7d5ccc1a8583ce97c722`）

## 1. 基线与同步状态

| 项 | 值 |
| --- | --- |
| 起点 HEAD | `ea6d27aedf2276885c5123be80301b5d307a22e1`，与 `origin/main` 一致 |
| 纸面基线 `2c898e4` | 为当前 HEAD 祖先；远端相对其仅含两笔已批准的闭环矩阵文档更新，无源码/测试改动 |
| 未覆盖/回退 | 未覆盖他人提交，未回退已关闭批次（D8-1/D8-2/D8-3 C1/D8-5 R1/D8-4/NCM2-P1-B） |
| 本批性质 | L1 只读诊断层纯函数迁移，不写文件、不写库、不触云端 |

## 2. NCM1 源码定位与调用链

- 规则：`modules/adclean.py` `_PREFIX_PATTERNS`（L70–L99，**15 条** `re.compile`；仅 #4/#6/#7 带 `re.I`）。
- 剥离函数：`strip_meta_prefix(text, rounds=30)`（L102–L111）：去 `\r`、去 BOM、循环按序剥前缀直到无变化。
- 诊断编排：`clean_summary(summary)`（L485–L553）：首步剥前缀（L496），句级诊断基于剥离后文本（L497），短路 `if not dropped and not trimmed and prefix_stripped == original: return original, False`（L541），结尾 `body != original.strip()`（L553）。
- 上层调用：NCM1 `clean_summary` 被 `modules/intro_clean.py` 在简介重抽预览/回填时复用；该链路整体带 DB 读 + 本地写回，**本批只迁其中的前缀剥离纯函数，不迁重抽服务**。

## 3. NCM2 改造前缺口

`rules/ad_diagnosis.py` `diagnose_summary` 直接对 `stripped` 做 `SPLIT_RE.split`，无前缀剥离；`changed` 短路为 `False if (not dropped and not trimmed) else body != stripped`，漏掉「仅剥前缀即有差异」这一状态（P1-B 遗留缺口 #1）。`rules/suggestion.py`、`rules/service.py` 复用同一诊断链路，缺口沿链路一致。

## 4. 本批实际改动

### 4.1 源码：`src/ncm2/rules/ad_diagnosis.py`

1. 在规则族区新增 `_PREFIX_PATTERNS`（15 条，顺序、表达式、flags、空白处理与 NCM1 逐字一致，详见迁移核对表 §1）。
2. 新增纯函数 `strip_meta_prefix(text, rounds=30)`，语义对齐 NCM1（去 `\r`、去 BOM、`max(1, rounds)` 轮、单轮按序 `sub("", count=1)`、无变化即停）。
3. `diagnose_summary` 入口先 `prefix_stripped = strip_meta_prefix(stripped)`；句级拆分、广告句判定、夹心剥离、建议文本均基于 `prefix_stripped`。
4. `changed` 短路纳入前缀状态：既无整句删除、无片段裁剪、且 `prefix_stripped == stripped` 时判未改动；有删除/裁剪/前缀剥离时按 `body != stripped` 比较。
5. 未改动 `length`（仍按原始 `stripped` 计）、不足 6 字退回、孤立编号括号/空括号/孤冒号清理、400 字截断等既有口径。

### 4.2 测试：`tests/test_ncm2_p1b_ad_diagnosis.py`

追加 P2 前缀用例（详见测试报告 §2）：15 条逐条正向、逐条反向、连续重复前缀、剥离后为空、未匹配纯文本、仅前缀无广告词、前缀加广告词、前缀位于中间不剥、空/短简介、正常书名/作者/剧情误剥保护、并发隔离、NCM1 快照动态对照（快照缺失则跳过）。

## 5. 摘要与上下文口径

- 前缀正则属诊断规则族，按 P1-B 既定口径**不纳入** `compute_rule_digest`；未改 `RULE_SET_VERSION`。
- 额外广告词/正则仍经不可变 `DiagnosisContext` 快照传入；本批未引入模块级可变状态，未产生跨调用共享词表。

## 6. 交付后用户可实际使用

在现有「规则诊断」预览页粘贴简介（或只读选择本地文件）时，简介诊断建议先剥掉开头的站点元信息前缀（站点统计、书名/作者标签、平台 VIP/日期状态、收藏/积分计数、题材标签串、开头装饰符号），再给出可保留建议文本与 `changed` 判断；正常书名、作者、剧情正文开头、短标题、装饰符号不被误剥。全程只读，不回写书目。

## 7. 安全边界

- 只读诊断：不写文件、不写正式库、不连正式资料库/资料目录、不上传/下载/删除/覆盖/迁移资料。
- 不新增数据库表、不写 `rules.json`、不实现规则持久化编辑。
- 未削弱现有安全授权、审计与写入保护机制。

## 8. 未解决事项（归后续批次，不在本批）

1. 书尾垃圾行判定（`completion_scan.is_junk_line`）—— 完结/L2 专题。
2. 广告词库持久化、规则 CRUD/启停/管理 UI —— 持久化口径拍板后实施。
3. 已入库资料重扫、清洗预览确认、单本/批量清洗与写回 —— 广告清洗闭环批次，复用本批诊断上下文与规则摘要机制。
4. 简介重抽服务完整链路（DB 读 + 本地写回）—— L2 授权后实施。
5. Windows/NTFS 行为本环境无法实测，待 Windows 专项。
