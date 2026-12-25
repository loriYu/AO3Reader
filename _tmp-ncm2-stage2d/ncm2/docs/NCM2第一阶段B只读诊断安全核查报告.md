# NCM2 第一阶段 B 只读诊断安全核查报告

> 任务编号：NCM2-P1-B-IMPLEMENT；复核整改：NCM2-P1-B-REVIEW-FIX
> 仓库：https://github.com/loriYu/AO3Reader
> 整改基线：`b06174a8091fd5314bcb064ef837ccfb60b5696f`
> 核查性质：证明本批识别/预览链路保持只读，不产生文件、数据库、云端副作用。

## 1. 核查结论一览

| 核查项 | 结论 | 证据 |
| --- | --- | --- |
| 纯函数无 IO | 通过 | 纯函数层（engine/adlexicon/ad_diagnosis/suggestion）不引入 DB/Qt/网络/文件系统模块；adlexicon 已消除模块级可变状态，额外词/正则经显式上下文传入，单会话/跨会话/并发隔离测试通过 |
| 预览无文件写入 | 通过 | 服务只读读取选定本地资料；诊断前后临时样例文件 SHA-256 不变；无覆盖/删除/重命名路径 |
| 预览无数据库写入 | 通过 | 诊断编排不引入 writer/clean_service 写回方法；不写 `books`/`clean_tasks` 等表 |
| 无真实云端调用 | 通过 | 代码路径不引用云盘/上传/下载/对账模块；H4 云端闭环保持 fail-closed |
| 正式路径/账号未使用 | 通过 | 测试夹具为临时目录/临时 SQLite；不引用正式资料目录、云端账号或真实样本 |
| 展示与日志脱敏 | 通过 | 展示文本经 `redact_extended`；纯函数/服务层不接入 logging、不标准输出打印敏感原文 |
| 规则版本变化不复用旧预览 | 通过 | 结果携带 `rule_set_version` 与 `rule_digest`；清单变化时摘要随之变化，旧预览不可沿用 |

## 2. 分层架构与副作用边界

### 2.1 纯函数层（无 IO）

模块：`rules/constants.py`、`rules/engine.py`、`rules/adlexicon.py`、`rules/ad_diagnosis.py`、`rules/suggestion.py`。

- 不导入数据库、Qt、网络、文件系统模块；
- 不持有跨调用共享可变状态：复核整改已删除 adlexicon 模块级 `_EXTRA_AD_KEYWORDS`/`_EXTRA_AD_PATTERNS` 可变列表，额外词/正则由调用参数显式传入；单会话隔离、跨会话隔离、并发隔离与重复诊断稳定性测试固化在 `test_ncm2_p1b_ad_diagnosis.py`；
- 相同输入与规则版本得到确定性结果。

### 2.2 编排服务层（只读 IO）

模块：`rules/service.py`。

- 仅按调用方传入路径只读读取本地资料；读取/解码失败返回 `read_error` 结构，不抛崩到 UI；
- 不写文件、不写库、不触发云端取回/上传/对账；
- 候选/建议均为只读线索，不回填书目、不自动裁决。

### 2.3 预览 UI 层

模块：`ui/pages/rules_diagnosis_page.py`。

- 只调用规则引擎与诊断服务的只读方法；
- 展示文本经既有 `redact_extended` 脱敏；隐私模式下经 `PresentationController` 占位；
- 不把原始账号、完整路径、敏感原文旁路到日志。

## 3. 副作用逐项核查

### 3.1 文件写入

- 纯函数层无文件系统调用；编排服务只读读取选定文件，不产生覆盖/删除/重命名/归档替换。
- 测试断言：临时样例文件诊断前后 SHA-256 一致（`test_ncm2_p1b_service.py`、`test_ncm2_p1b_ui.py` E2 用例）。

### 3.2 数据库写入

- 诊断编排不引入 `writer`/`clean_service` 写回方法；不写 `books`、`clean_tasks`、复核记录等表。
- 本批不新增数据库表、不新增 `rules.json`；规则为代码内建只读常量。

### 3.3 云端调用

- 代码路径不引用云盘、上传、下载、重传、对账、归档替换模块。
- H4 云端闭环继续保持 fail-closed；挂账①未解除；缤纷 S3 未做任何操作。

### 3.4 正式路径与账号

- 测试夹具使用 `tmp_path` 临时目录与临时 SQLite；未连接正式数据库、正式资料目录或真实云盘。
- 诊断服务读取路径来自调用方传入的隔离路径，不硬编码正式路径。

### 3.5 脱敏

- 所有展示内容经既有 `redact_extended` 扩展层；隐私模式下经 `PresentationController` 占位。
- 纯函数/服务层不接入 `logging` 模块，不通过 `print` 输出敏感原文；静态检查在 `test_ncm2_p1b_ui.py` H1/I2 用例中固化。

### 3.6 规则版本与旧预览隔离

- 诊断结果携带 `rule_set_version` 与 `rule_digest`；摘要由规则版本标识 + 规则七字段（id/name/target/pattern/replacement/enabled/priority）+ 三类词典完整条目按确定性序列化计算，可重复复现。
- 规则表达式、替换值、优先级、目标、启用状态或词典条目变化时摘要随之变化；旧预览不得沿旧版本结果直接执行（G2 口径）。
- 本批规则集版本：`rules-p1-b-1`；完整内容摘要：`f3f6b11d9ae750cb18acbd686493a439200a65658346724f0cf055dab51238d7`。

## 4. 禁止事项遵守情况

| 禁止项（任务书第四节） | 本批状态 |
| --- | --- |
| 规则新增/编辑/删除/启停/优先级持久化 | 未实现 |
| 规则导入导出 | 未实现 |
| 用户自定义广告词/词典编辑 | 未实现 |
| 新增规则数据库表 / rules.json | 未实现 |
| 正式资料正文清洗写回 | 未实现 |
| 文件覆盖/删除/重命名/归档替换 | 未实现 |
| 本地正本备份、留存比例、回滚落地 | 未实现 |
| 人工裁决后实际文件重建 | 未实现 |
| 标签/简介/书名自动回填 | 未实现 |
| 批量标签重打 | 未实现 |
| completion_scan 书尾垃圾剥离 | 未实现 |
| ad_gen 规则生成 | 未实现 |
| byline/titleclean 遗留模块接入 | 未实现 |
| 云端取回/上传/重传/删除/覆盖/对账 | 未实现 |
| 缤纷 S3 任何操作 | 未实现 |

## 5. 隔离环境与路径检查

- 测试在 `QT_QPA_PLATFORM=offscreen` 下运行；夹具指向临时目录与临时 SQLite。
- 未出现正式库连接、正式资料路径、云端账号或上传下载调用（H2 用例固化）。
- 读取失败/编码不可救样本返回结构化 `read_error`，不触发写操作。

## 6. 残留风险与限制

1. 资料库选书读正本诊断的接入链路（reader.get_detail / PathGuard 只读网关）待后续核对；本批页面支持粘贴文本与文件选择只读读取。
2. 简介前缀站点元信息剥离（`strip_meta_prefix`/`_PREFIX_PATTERNS`）未迁入，归后续简介专题。
3. 书尾垃圾行判定（`completion_scan.is_junk_line`）未迁入；正文/书头诊断不叠加书尾垃圾判定。
4. Windows/NTFS 行为本环境无法实测，已在测试报告如实标注。
