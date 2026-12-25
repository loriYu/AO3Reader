# NCM2 第一阶段 B 交付台账

> 任务编号：NCM2-P1-B-IMPLEMENT；复核整改：NCM2-P1-B-REVIEW-FIX、NCM2-P1-B-REVIEW-FIX-2
> 仓库：https://github.com/loriYu/AO3Reader
> 本批交付最终 HEAD：`b06174a8091fd5314bcb064ef837ccfb60b5696f`；本批实际功能提交：`55834fc5f47c0c525ecf9baf58582d82d55722c4`
> REVIEW-FIX-2 整改基线：`9bcf101f54073a076eae32557ef7b74257d58cdb`
> NCM1 固定 SHA：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`

## 1. 基线与同步状态

| 项 | 值 |
| --- | --- |
| REVIEW-FIX-2 基线 SHA | `9bcf101f54073a076eae32557ef7b74257d58cdb`（本地 main 与 origin/main 一致，未落后/未推送；未覆盖或回退他人提交、未回退已关闭批次） |
| 基线核对 | 提交前本地 HEAD = `9bcf101`，origin/main = `9bcf101`，基线为 HEAD 祖先 |
| 最终 HEAD SHA | `841c17d9c27c75e1178ddfd46810e81adaf86553`（台账自指提交；台账 blob 与 Raw 以最终交付回复为准） |
| 远端同步 | 推送后 `origin/main` = 本地 HEAD，逐笔推送，未覆盖他人提交 |
| 工作区状态 | 本批 tracked 已提交；`__pycache__/`、`dev/`、`logs/` 为未跟踪本地产物，未入库 |

## 2. 提交链

> 首笔功能提交（本批原始交付）：`55834fc5f47c0c525ecf9baf58582d82d55722c4`；REVIEW-FIX 整改链终点 `9bcf101f54073a076eae32557ef7b74257d58cdb`。REVIEW-FIX-2 本轮新增：

| 序号 | 提交 SHA | 父提交 | 说明 |
| --- | --- | --- | --- |
| FIX-2-1 | `8c5e3e171339a105286e8cef8c4ecb905ab2cdeb` | `9bcf101f54073a076eae32557ef7b74257d58cdb` | fix(ncm2-p1-b): 摘要纳入本次诊断额外广告词/正则（表达式+flags），入口不可变快照四处复用；补额外词/正则/flags/name 摘要变异、生成器快照一致性、并发隔离测试 |
| FIX-2-2 | `a8d1f700b2f0b5ebd5d50b40d960a57badc70e41` | `8c5e3e171339a105286e8cef8c4ecb905ab2cdeb` | docs(ncm2-p1-b): 回填 REVIEW-FIX-2 摘要口径、快照一致性与 90/1375 回归结果（实施/核对/测试/安全四份报告） |
| FIX-2-3 | `841c17d9c27c75e1178ddfd46810e81adaf86553` | `a8d1f700b2f0b5ebd5d50b40d960a57badc70e41` | docs(ncm2-p1-b): 回填台账提交链、固定 SHA 链接与 Raw 核验指纹明细（自指） |

## 3. 修改文件清单

### 3.1 新增源码

- `src/ncm2/rules/__init__.py`
- `src/ncm2/rules/constants.py`
- `src/ncm2/rules/engine.py`
- `src/ncm2/rules/adlexicon.py`
- `src/ncm2/rules/ad_diagnosis.py`
- `src/ncm2/rules/suggestion.py`
- `src/ncm2/rules/service.py`
- `src/ncm2/ui/pages/rules_diagnosis_page.py`

### 3.2 修改既有源码

- `src/ncm2/ui/pages/__init__.py`（导出 RulesDiagnosisPage）
- `src/ncm2/ui/main_window.py`（导航项、页面构造、栈装配、隐私刷新遍历）

### 3.3 新增测试

- `tests/test_ncm2_p1b_rules_data.py`（A1–A5 + 摘要完整性，9 例）
- `tests/test_ncm2_p1b_engine.py`（B1–B5、F1–F4，25 例）
- `tests/test_ncm2_p1b_ad_diagnosis.py`（C1–C5、G1、F1、上下文/并发隔离、纯符号正反、changed 对照，31 例）
- `tests/test_ncm2_p1b_suggestion.py`（D1–D3，7 例）
- `tests/test_ncm2_p1b_service.py`（E2、G1、留痕，5 例）
- `tests/test_ncm2_p1b_ui.py`（E1、H1/H2、I1/I2、G2，7 例）

### 3.4 本轮整改修改的源码

- `src/ncm2/rules/constants.py`（完整内容摘要；REVIEW-FIX-2 纳入本次诊断额外广告词/正则〔表达式 + flags〕）
- `src/ncm2/rules/adlexicon.py`（纯函数上下文传参；REVIEW-FIX-2 新增 `DiagnosisContext` 不可变快照与 `build_context`）
- `src/ncm2/rules/ad_diagnosis.py`（额外词上下文透传、symbol_deco 纯符号族、changed 短路对齐 NCM1）
- `src/ncm2/rules/suggestion.py`（suggest 透传额外词参数）
- `src/ncm2/rules/service.py`（REVIEW-FIX-2 入口 `build_context` 规范化快照，正文/书头/简介/建议共用，摘要基于同一快照计算）

### 3.5 修改既有测试

- `tests/test_ncm2_p1b_rules_data.py`（摘要完整性：规则字段/name/词典/额外词/正则增改删/flags 变异；确定性）
- `tests/test_ncm2_p1b_ad_diagnosis.py`（隔离/并发/纯符号/changed 用例）
- `tests/test_ncm2_p1b_service.py`（生成器快照一致性、并发不同词表隔离与摘要正确性）
- `tests/test_ui_app.py`（导航断言随新增导航项同步，整改前已存在）
- `tests/test_ui_b5.py`（导航 labels 期望同步，整改前已存在）

### 3.6 交付文档（`docs/`）

- `NCM2第一阶段B规则识别引擎实施报告.md`
- `NCM2第一阶段B规则数据迁移核对表.md`
- `NCM2第一阶段B规则引擎与诊断测试报告.md`
- `NCM2第一阶段B只读诊断安全核查报告.md`
- `NCM2第一阶段B规则诊断预览使用说明.md`
- `NCM2第一阶段B交付台账.md`（本文件）

## 4. 测试结果

| 项 | 结果 |
| --- | --- |
| 本批定向 | 90 passed（rules_data 13 / engine 25 / ad_diagnosis 31 / suggestion 7 / service 7 / ui 7） |
| 全量回归 | 1375 passed, 2 skipped（2 skipped 为 Windows 专用，Linux 环境如实标注） |
| 环境 | Ubuntu Linux，Python 3.12.11，pytest 9.2.0，offscreen Qt |

## 5. 审核材料链接

> 固定 SHA：源码/测试取 FIX-2-1 `8c5e3e171339a105286e8cef8c4ecb905ab2cdeb`；四份非台账报告取 FIX-2-2 `a8d1f700b2f0b5ebd5d50b40d960a57badc70e41`；台账自身随 FIX-2-3 提交更新，其 blob 与 Raw 以最终交付回复给出的 HEAD 为准。所有页面使用固定提交 SHA，不使用随 main 改变的链接。

### 5.1 五份更新报告

| 材料 | 固定 SHA 页面 | Raw |
| --- | --- | --- |
| 实施报告 | [blob](https://github.com/loriYu/AO3Reader/blob/a8d1f700b2f0b5ebd5d50b40d960a57badc70e41/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E8%A7%84%E5%88%99%E8%AF%86%E5%88%AB%E5%BC%95%E6%93%8E%E5%AE%9E%E6%96%BD%E6%8A%A5%E5%91%8A.md) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/a8d1f700b2f0b5ebd5d50b40d960a57badc70e41/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E8%A7%84%E5%88%99%E8%AF%86%E5%88%AB%E5%BC%95%E6%93%8E%E5%AE%9E%E6%96%BD%E6%8A%A5%E5%91%8A.md) |
| 规则数据迁移核对表 | [blob](https://github.com/loriYu/AO3Reader/blob/a8d1f700b2f0b5ebd5d50b40d960a57badc70e41/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E8%A7%84%E5%88%99%E6%95%B0%E6%8D%AE%E8%BF%81%E7%A7%BB%E6%A0%B8%E5%AF%B9%E8%A1%A8.md) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/a8d1f700b2f0b5ebd5d50b40d960a57badc70e41/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E8%A7%84%E5%88%99%E6%95%B0%E6%8D%AE%E8%BF%81%E7%A7%BB%E6%A0%B8%E5%AF%B9%E8%A1%A8.md) |
| 测试报告 | [blob](https://github.com/loriYu/AO3Reader/blob/a8d1f700b2f0b5ebd5d50b40d960a57badc70e41/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E8%A7%84%E5%88%99%E5%BC%95%E6%93%8E%E4%B8%8E%E8%AF%8A%E6%96%AD%E6%B5%8B%E8%AF%95%E6%8A%A5%E5%91%8A.md) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/a8d1f700b2f0b5ebd5d50b40d960a57badc70e41/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E8%A7%84%E5%88%99%E5%BC%95%E6%93%8E%E4%B8%8E%E8%AF%8A%E6%96%AD%E6%B5%8B%E8%AF%95%E6%8A%A5%E5%91%8A.md) |
| 安全核查报告 | [blob](https://github.com/loriYu/AO3Reader/blob/a8d1f700b2f0b5ebd5d50b40d960a57badc70e41/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E5%8F%AA%E8%AF%BB%E8%AF%8A%E6%96%AD%E5%AE%89%E5%85%A8%E6%A0%B8%E6%9F%A5%E6%8A%A5%E5%91%8A.md) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/a8d1f700b2f0b5ebd5d50b40d960a57badc70e41/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E5%8F%AA%E8%AF%BB%E8%AF%8A%E6%96%AD%E5%AE%89%E5%85%A8%E6%A0%B8%E6%9F%A5%E6%8A%A5%E5%91%8A.md) |
| 交付台账 | [blob](https://github.com/loriYu/AO3Reader/blob/841c17d9c27c75e1178ddfd46810e81adaf86553/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E4%BA%A4%E4%BB%98%E5%8F%B0%E8%B4%A6.md) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/841c17d9c27c75e1178ddfd46810e81adaf86553/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E4%BA%A4%E4%BB%98%E5%8F%B0%E8%B4%A6.md) |

### 5.2 本轮整改修改源码（固定 SHA 页面）

| 源码文件 | 固定 SHA 页面 | Raw |
| --- | --- | --- |
| `rules/constants.py`（摘要纳入额外词/正则） | [blob](https://github.com/loriYu/AO3Reader/blob/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/src/ncm2/rules/constants.py) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/src/ncm2/rules/constants.py) |
| `rules/adlexicon.py`（不可变快照 build_context） | [blob](https://github.com/loriYu/AO3Reader/blob/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/src/ncm2/rules/adlexicon.py) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/src/ncm2/rules/adlexicon.py) |
| `rules/ad_diagnosis.py`（纯符号族/changed/上下文透传） | [blob](https://github.com/loriYu/AO3Reader/blob/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/src/ncm2/rules/ad_diagnosis.py) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/src/ncm2/rules/ad_diagnosis.py) |
| `rules/suggestion.py`（额外词透传） | [blob](https://github.com/loriYu/AO3Reader/blob/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/src/ncm2/rules/suggestion.py) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/src/ncm2/rules/suggestion.py) |
| `rules/service.py`（入口快照四处复用 + 摘要） | [blob](https://github.com/loriYu/AO3Reader/blob/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/src/ncm2/rules/service.py) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/src/ncm2/rules/service.py) |

### 5.3 本轮整改修改/新增测试文件（固定 SHA 页面）

| 测试文件 | 固定 SHA 页面 | Raw |
| --- | --- | --- |
| `test_ncm2_p1b_rules_data.py`（摘要变异/额外词/正则/flags） | [blob](https://github.com/loriYu/AO3Reader/blob/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/tests/test_ncm2_p1b_rules_data.py) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/tests/test_ncm2_p1b_rules_data.py) |
| `test_ncm2_p1b_ad_diagnosis.py`（隔离/并发/纯符号/changed） | [blob](https://github.com/loriYu/AO3Reader/blob/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/tests/test_ncm2_p1b_ad_diagnosis.py) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/tests/test_ncm2_p1b_ad_diagnosis.py) |
| `test_ncm2_p1b_service.py`（快照一致性/并发隔离/摘要正确性） | [blob](https://github.com/loriYu/AO3Reader/blob/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/tests/test_ncm2_p1b_service.py) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/8c5e3e171339a105286e8cef8c4ecb905ab2cdeb/_tmp-ncm2-stage2d/ncm2/tests/test_ncm2_p1b_service.py) |

### 5.4 Raw 逐字节核验

- 核验方式：按固定 SHA 拉取 Raw，比对 HTTP 状态码、`Content-Length`、下载字节数、SHA-256 与本地 git blob 逐字节一致。
- 核验结果：源码 5 + 测试 3 + 五份报告（含台账）= **13/13 PASS**（HTTP 200，Content-Length=下载字节=本地字节，SHA-256 一致，逐字节相同）。台账为自指提交，其 blob 指纹以本表 §5.5 末行与最终交付回复为准。

### 5.5 文件指纹明细（源码/测试取 FIX-2-1 `8c5e3e1`；四份非台账报告取 FIX-2-2 `a8d1f70`；台账取 FIX-2-3 自指 HEAD）

| 文件 | git blob SHA1 | 字节数 | SHA-256（前 16 位） | Raw 核验 |
| --- | --- | --- | --- | --- |
| `rules/constants.py` | `2fe896682d50c2469540ba5504da7ee01754c143` | 9089 | `90b6076fa9d584f1` | PASS |
| `rules/adlexicon.py` | `95dbb7c70e0a1241694f124592ce93dd5c7d9de3` | 3376 | `3e15d0573b609581` | PASS |
| `rules/ad_diagnosis.py` | `f385e21318304e622aeda999ec1d576a8675fc8e` | 23039 | `f644cd041f1d9e9b` | PASS |
| `rules/suggestion.py` | `0aac1beb9198197d12de7078849c3d06153cdebb` | 3584 | `5d64b7580417f45b` | PASS |
| `rules/service.py` | `89f9c17dbb0bba23c873c7b218c1550422691b33` | 5874 | `69fa83f446682175` | PASS |
| `test_ncm2_p1b_rules_data.py` | `2abb10041d4d08c99cd6fde603d0fc520776cd6d` | 8823 | `c6d4f39b8e292c49` | PASS |
| `test_ncm2_p1b_ad_diagnosis.py` | `c8af09b32a525c9c1c5406223332ad716817ae92` | 10331 | `858cc6ae6c6eddc4` | PASS |
| `test_ncm2_p1b_service.py` | `b5bb70f40ac8a346cc7f45ffca5af95aad5b7adf` | 5637 | `efea47ceecaf7d86` | PASS |
| 实施报告 | `7cf60b15aa0a487d555880766f77548e6eeb309a` | 15306 | `d63eb5767ff8697f` | PASS |
| 迁移核对表 | `360ab4316e6ff37b6cbdf59ecc12f70a26d2b1c9` | 10141 | `24f2505317bf98ed` | PASS |
| 测试报告 | `ef89dfac6f3a012333877456f443960d8ea40089` | 9076 | `db709fe0b3f498f0` | PASS |
| 安全核查报告 | `72de0275d99f74340f0a3aadd57d7bd7b6a5c04c` | 6945 | `e5c0e6d654c129b7` | PASS |
| 交付台账（自指，FIX-2-3 版 `841c17d`） | `89395c2b8abc6ee08c622797ca71584e23f648f8` | 14746 | `2246112ef4b8b79c` | PASS |

## 6. 安全边界

- 本批为 L1 只读识别/建议层；不写文件、不写库、不触云端。
- 不新增数据库表、不新增 rules.json、不实现规则持久化编辑。
- 挂账① fail-closed 未解除；缤纷 S3 未做任何操作；H4 云端闭环保持阻断。
- 未接入 byline/titleclean 遗留模块；未实现 completion_scan 书尾剥离、ad_gen 规则生成。

## 7. 未解决事项

1. 资料库选书读正本诊断的接入链路（reader.get_detail / PathGuard 只读网关）待后续核对。
2. 简介前缀站点元信息剥离（strip_meta_prefix/_PREFIX_PATTERNS）未迁入，归后续简介专题。
3. 书尾垃圾行判定（completion_scan.is_junk_line）未迁入，归 L2/完结专题。
4. 规则持久化口径（本地 rules.json vs 入库全局）属 L2 决策，本批不代决。
5. Windows/NTFS 行为本环境无法实测，待 Windows 专项。
6. L2 本地写回（规则持久化、备份护栏、裁决重建、回填）与 L3 云端闭环未启动，待授权与前置条件解除。

## 8. 本轮是否修改业务源码/测试/数据库

- 业务源码：首笔新增 rules 包与诊断页；REVIEW-FIX 整改 constants/adlexicon/ad_diagnosis/suggestion/service；REVIEW-FIX-2 进一步改 constants/adlexicon/service（摘要纳入本次额外广告词/正则、入口不可变快照四处复用），未扩范围；main_window 与 pages 导出整改前已存在。
- 测试代码：新增 6 个 p1b 测试文件；REVIEW-FIX-2 新增额外词/正则/flags/name 摘要变异、生成器快照一致性、并发不同词表隔离与摘要正确性共 6 例；同步 2 个既有 UI 导航断言（整改前已存在）。
- 数据库：未修改数据库结构；未写正式库；未执行真实资料处理。
