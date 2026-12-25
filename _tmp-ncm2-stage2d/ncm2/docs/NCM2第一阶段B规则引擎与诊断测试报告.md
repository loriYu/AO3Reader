# NCM2 第一阶段 B 规则引擎与诊断测试报告

> 任务编号：NCM2-P1-B-IMPLEMENT；复核整改：NCM2-P1-B-REVIEW-FIX、NCM2-P1-B-REVIEW-FIX-2
> 仓库：https://github.com/loriYu/AO3Reader
> REVIEW-FIX-2 整改基线：`9bcf101f54073a076eae32557ef7b74257d58cdb`

## 1. 测试环境

| 项 | 值 |
| --- | --- |
| 操作系统 | Ubuntu Linux（vm 隔离环境） |
| Python | 3.12.11（`/opt/python3.12/bin/python3`） |
| pytest | 9.2.0（`/home/user/.local/bin/pytest`） |
| Qt 平台 | `QT_QPA_PLATFORM=offscreen`（不启动真实事件循环） |
| 导入路径 | `PYTHONPATH=src` |
| 测试夹具 | 临时目录、临时 SQLite；不接正式库/正式资料目录/真实云盘 |

## 2. 测试命令

```bash
# 本批定向（六个 p1b 测试文件）
QT_QPA_PLATFORM=offscreen PYTHONPATH=src pytest tests/test_ncm2_p1b_rules_data.py \
  tests/test_ncm2_p1b_engine.py tests/test_ncm2_p1b_ad_diagnosis.py \
  tests/test_ncm2_p1b_suggestion.py tests/test_ncm2_p1b_service.py \
  tests/test_ncm2_p1b_ui.py -q

# 全量回归
QT_QPA_PLATFORM=offscreen PYTHONPATH=src pytest -q
```

## 3. 测试分组与用例统计

| 验收组 | 验收项 | 测试文件 | 用例数 | 结果 |
| --- | --- | --- | --- | --- |
| A | A1 版本/摘要留痕；A2 清单顺序；A3 规则字段；A4 词典；A5 广告词；摘要完整性（确定性/规则字段与 name 变异/词典变异/额外词变异/正则增改删/flags 变异） | `test_ncm2_p1b_rules_data.py` | 13 | 13 passed |
| B | B1 排序；B2 命中/不命中；B3 截断；B4 合法性/ReDoS；B5 章节边界 | `test_ncm2_p1b_engine.py` | 25 | 25 passed |
| C | C1 书头停止边界；C2 正文规则族；C3 置信度；C4 简介 6 字；C5 结构只读；额外词上下文/并发隔离；纯符号正反样例；简介 changed 对照 | `test_ncm2_p1b_ad_diagnosis.py` | 31 | 31 passed |
| D | D1 拆分；D2 不覆盖原值；D3 旧标签 JSON 容错 | `test_ncm2_p1b_suggestion.py` | 7 | 7 passed |
| E | E1 预览一致性；E2 预览不落文件/库；生成器快照一致性；并发不同词表隔离与摘要正确性 | `test_ncm2_p1b_service.py` / `test_ncm2_p1b_ui.py` | 7 + 7 | 14 passed |
| F | F1 空/空白/非法；F2 单规则隔离；F3 损坏规则；F4 重入确定性 | `test_ncm2_p1b_engine.py` / `test_ncm2_p1b_ad_diagnosis.py` | 见对应文件 | passed |
| G | G1 重复诊断一致；G2 版本/摘要留痕 | `test_ncm2_p1b_service.py` / `test_ncm2_p1b_ui.py` | 见对应文件 | passed |
| H | H1 纯函数无 IO；H2 隔离路径 | `test_ncm2_p1b_ui.py` | 见对应文件 | passed |
| I | I1 展示脱敏；I2 无日志/打印敏感输出 | `test_ncm2_p1b_ui.py`（静态检查） | 见对应文件 | passed |
| J | J1 全量；J2 已关闭批次；J3 入库链路 | 全量 pytest | — | 见 §5 |

本批定向用例合计：**90**（REVIEW-FIX-2 新增 6 例：额外词/正则/flags 摘要变异 4 例、生成器快照一致性 1 例、并发不同词表隔离与摘要正确性 1 例；计数以分文件统计为准）。

## 4. 关键断言与预期值

### 4.1 规则数据（A 组）

- A1：`RULE_SET_VERSION` 非空；`rule_digest()` 两次计算相等；摘要非空；同 ID 不同 pattern/replacement/priority/target/enabled/name/词典条目得到不同摘要；本次额外广告词增/改/删、额外正则增/改/删、正则 flags 不同均得到不同摘要；完全相同内容（含相同额外上下文）重复计算一致。
- A2：规则 ID 清单与常量声明顺序逐位相等：`r_site_suffix, r_site_bracket, r_pipe_category_prefix, r_favorites_prefix, r_genre_bracket_head, r_genre_bracket_tail, r_chapter_space`。
- A3：7 条规则 `id/name/target/pattern/replacement/enabled/priority` 与 NCM1 基准逐字段相等。
- A4：词典计数 version=17、status=9、quality=6，条目逐字相等。
- A5：内建默认广告词为空；额外词/正则经显式上下文传入，子串、忽略大小写命中；不传上下文回到默认空判定。

### 4.2 规则引擎（B 组）

- B1：`enabled_rules` 按 `(priority, id)` 稳定排序；禁用规则排除；`target="all"/None` 纳入。
- B2：站点后缀、题材括号头规则命中；普通书名保留；章节号规则规整空格。
- B3：`max_len` 截断后尾部原样保留，输出长度等于原文。
- B4：空串/超 300 字符/语法错误/嵌套量词风险正则均被 `check_pattern` 拒绝并返回原因；合法正则通过。
- B5：章节标题正则识别中文/阿拉伯数字/英文前缀/番外；普通数字开头句子不误判。

### 4.3 广告诊断（C 组）

- C1：书头广告命中；遇到 >30 字且句末标点结尾的剧情行即停止扩散，后续广告行不被扫到。
- C2：nav/signoff/homophone/strong/market/extra 各族命中对应规则名；作话标签行保留；长句剧情不整行判删。
- C3：strong/homophone/signoff=high；nav/market/extra=low。
- C4：广告句识别；不足 6 字 `insufficient_length=True`、建议文本为空；空简介不判广告。
- C5：诊断条目含 `line_no/rule/confidence/line/context`；诊断不修改输入文本。
- C6（上下文隔离）：注入词 A 的会话不影响未注入会话；词 B 会话不污染词 A 会话；`ThreadPoolExecutor` 并发诊断互不污染；重复诊断结果稳定。
- C7（纯符号行）：NCM1 `_symbol_ratio > 0.5` 的纯符号装饰分隔线判 `symbol_deco`（high）；普通章节装饰、章节标题、短标题、普通剧情句不误判；既有书头停止边界继续有效。
- C8（简介 changed 对照 NCM1）：空简介、纯普通长句、短广告（<6 字）、整句广告删除、夹心广告留正文、作者碎碎念整句删除六类场景，`changed/insufficient_length/suspected_ad` 与 NCM1 `clean_summary` 短路口径一致；只产出诊断与建议，不回写。

### 4.4 候选建议（D 组）

- D1：书名号优先拆分书名/作者；候选均标待确认。
- D2：归一候选不覆盖原始 `title/author/platform`；未命中保留原值。
- D3：旧 JSON 字符串、纯列表字符串、非法 JSON、`None` 均容错解析；完结三值 `已完结/未完结/未知` 不变。

### 4.5 预览与边界（E/H/I 组）

- E1：页面疑点表格规则/置信度与纯函数 `diagnose_body+diagnose_head` 结果逐项一致。
- E2：临时样例文件诊断前后 SHA-256 不变；不产生新库记录。
- E3（快照一致性）：传入生成器时，正文/书头/简介复用同一份不可变快照，不重复消费词表；并发两会话携带不同词表，各自命中与摘要互不污染，摘要与单次直算一致。
- H1：纯函数层 import 语句不引入 Qt/DB/网络/文件系统模块；不接入日志模块、不标准输出打印。
- H2：诊断服务读取路径来自调用方传入的隔离路径，不引用正式数据目录。
- I1：展示文本经 `redact_extended` 出口；敏感凭据明文不出现在表格/候选区。

## 5. 三轮定向与全量回归结果

### 5.1 定向回归（本批 90 用例）

| 轮次 | 结果 |
| --- | --- |
| REVIEW-FIX-2 整改后定向 | 90 passed in 2.34s（rules_data 13 / engine 25 / ad_diagnosis 31 / suggestion 7 / service 7 / ui 7） |

### 5.2 全量回归（J1）

| 项 | 结果 |
| --- | --- |
| 全量 pytest | **1375 passed, 2 skipped**, 104 warnings |
| 耗时 | 约 234.60s |
| 跳过用例 | 2 个（Windows 专用，Linux 环境跳过，既有基线一致） |

### 5.3 既有批次回归（J2/J3）

- J2：已关闭批次 D8-1（13→14 列迁移）、D8-2（资料管理）、D8-3 C1（本地导入）、D8-5 R1（归档只读视图）用例随全量回归通过，未被规则层改动破坏。
- J3：入库链路 `extract_meta / normalize / tags / completion / clean` 既有用例随全量回归通过；元数据拆分、归一候选、标签结构、完结三值、排版规整行为保持不变。

## 6. 未运行 / 未覆盖测试及原因

| 项 | 状态 | 原因 |
| --- | --- | --- |
| Windows / NTFS 专用用例（2 skipped） | 跳过 | 当前环境为 Linux offscreen，无 Windows 运行时；既有基线即跳过，不以 Linux 结果替代 Windows 实测 |
| C6 片段级删除与计数 | 未实现 | 属 L2 写回范围，本批只产出诊断，不执行删除 |
| D4 规范文件名生成 | 未实现 | 属 L2，本批只出候选，不生成落盘文件名 |
| E3 应用结果与预览一致 | 未实现 | 属 L2 人工裁决重建范围 |
| G3 清洗幂等 | 未实现 | 属 L2 清洗闭环 |
| H3 备份与护栏 | 未实现 | 属 L2 本地写回护栏 |
| H4 云端闭环阻断 | 保持 fail-closed | 挂账①未解除，本批不实现云端闭环 |

## 7. 测试边界说明

- 所有断言在隔离临时目录/临时 SQLite 夹具内复现；未引用正式资料路径、云端账号或真实样本。
- 纯函数层不访问数据库/Qt/文件系统/网络；涉及 IO 的预览与服务层单独标注只读边界。
- Mock 仅用于测试隔离外部适配器；预览链路真实调用规则引擎与诊断服务，未用 Mock 冒充业务输出。
