# NCM2 第一阶段 B 交付台账

> 任务编号：NCM2-P1-B-IMPLEMENT
> 仓库：https://github.com/loriYu/AO3Reader
> 实施基线：`f5bc14e2ff55a579c5a625cc880438d984df67fe`
> NCM1 固定 SHA：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`

## 1. 基线与同步状态

| 项 | 值 |
| --- | --- |
| 实施基线 SHA | `f5bc14e2ff55a579c5a625cc880438d984df67fe` |
| 基线核对 | 提交前本地 main 与远端 origin/main 一致（均为 f5bc14e），无落后/未推送；未覆盖或回退他人提交 |
| 最终 HEAD SHA | `3ebfc0ab61c9b4ef5b9b8494290d1a94f0a61ffa`（台账自身随最后一笔提交，其 blob SHA 以最终交付回复为准） |
| 远端同步 | 推送后 `origin/main` = 本地 HEAD，逐笔推送，未覆盖他人提交 |
| 工作区状态 | 本批 tracked 已提交；`__pycache__/`、`dev/`、`logs/` 为未跟踪本地产物，未入库 |

## 2. 提交链

| 序号 | 提交 SHA | 父提交 | 说明 |
| --- | --- | --- | --- |
| 1 | `55834fc5f47c0c525ecf9baf58582d82d55722c4` | `f5bc14e2ff55a579c5a625cc880438d984df67fe` | feat(ncm2-p1-b): 迁入规则识别与广告诊断只读闭环（内建规则/词典/引擎/诊断/候选建议/只读预览） |
| 2 | `77ab16a7c57ff81ed935aac1bdd5fccadf2d61cd` | `55834fc5f47c0c525ecf9baf58582d82d55722c4` | docs(ncm2-p1-b): 回填第一阶段 B 交付台账提交链与固定 SHA 审核链接 |
| 3 | `3ebfc0ab61c9b4ef5b9b8494290d1a94f0a61ffa` | `77ab16a7c57ff81ed935aac1bdd5fccadf2d61cd` | docs(ncm2-p1-b): 补章节规则语义备注（名称沿用 NCM1 原文，仅规整空格不做全角转写） |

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

- `tests/test_ncm2_p1b_rules_data.py`（A1–A5，5 例）
- `tests/test_ncm2_p1b_engine.py`（B1–B5、F1–F4，25 例）
- `tests/test_ncm2_p1b_ad_diagnosis.py`（C1–C5、G1、F1，19 例）
- `tests/test_ncm2_p1b_suggestion.py`（D1–D3，7 例）
- `tests/test_ncm2_p1b_service.py`（E2、G1、留痕，5 例）
- `tests/test_ncm2_p1b_ui.py`（E1、H1/H2、I1/I2、G2，7 例）

### 3.4 修改既有测试

- `tests/test_ui_app.py`（导航断言随新增导航项同步）
- `tests/test_ui_b5.py`（导航 labels 期望同步）

### 3.5 交付文档（`docs/`）

- `NCM2第一阶段B规则识别引擎实施报告.md`
- `NCM2第一阶段B规则数据迁移核对表.md`
- `NCM2第一阶段B规则引擎与诊断测试报告.md`
- `NCM2第一阶段B只读诊断安全核查报告.md`
- `NCM2第一阶段B规则诊断预览使用说明.md`
- `NCM2第一阶段B交付台账.md`（本文件）

## 4. 测试结果

| 项 | 结果 |
| --- | --- |
| 本批定向三轮 | 68 passed / 轮（1.35s / 1.44s / 1.66s） |
| 全量回归 | 1353 passed, 2 skipped（2 skipped 为 Windows 专用） |
| 环境 | Ubuntu Linux，Python 3.12.11，pytest 9.2.0，offscreen Qt |

## 5. 审核材料链接

> 固定 SHA 基于提交 `3ebfc0ab61c9b4ef5b9b8494290d1a94f0a61ffa`；24 个首笔提交文件 Raw 核验 24/24 PASS（HTTP 200，Content-Length=下载字节=本地字节，SHA-256 一致，逐字节相同），后续台账/核对表补丁随最终提交。

| 材料 | 固定 SHA 页面 | Raw |
| --- | --- | --- |
| 实施报告 | [blob](https://github.com/loriYu/AO3Reader/blob/3ebfc0ab61c9b4ef5b9b8494290d1a94f0a61ffa/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E8%A7%84%E5%88%99%E8%AF%86%E5%88%AB%E5%BC%95%E6%93%8E%E5%AE%9E%E6%96%BD%E6%8A%A5%E5%91%8A.md) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/3ebfc0ab61c9b4ef5b9b8494290d1a94f0a61ffa/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E8%A7%84%E5%88%99%E8%AF%86%E5%88%AB%E5%BC%95%E6%93%8E%E5%AE%9E%E6%96%BD%E6%8A%A5%E5%91%8A.md) |
| 规则数据迁移核对表 | [blob](https://github.com/loriYu/AO3Reader/blob/3ebfc0ab61c9b4ef5b9b8494290d1a94f0a61ffa/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E8%A7%84%E5%88%99%E6%95%B0%E6%8D%AE%E8%BF%81%E7%A7%BB%E6%A0%B8%E5%AF%B9%E8%A1%A8.md) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/3ebfc0ab61c9b4ef5b9b8494290d1a94f0a61ffa/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E8%A7%84%E5%88%99%E6%95%B0%E6%8D%AE%E8%BF%81%E7%A7%BB%E6%A0%B8%E5%AF%B9%E8%A1%A8.md) |
| 测试报告 | [blob](https://github.com/loriYu/AO3Reader/blob/3ebfc0ab61c9b4ef5b9b8494290d1a94f0a61ffa/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E8%A7%84%E5%88%99%E5%BC%95%E6%93%8E%E4%B8%8E%E8%AF%8A%E6%96%AD%E6%B5%8B%E8%AF%95%E6%8A%A5%E5%91%8A.md) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/3ebfc0ab61c9b4ef5b9b8494290d1a94f0a61ffa/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E8%A7%84%E5%88%99%E5%BC%95%E6%93%8E%E4%B8%8E%E8%AF%8A%E6%96%AD%E6%B5%8B%E8%AF%95%E6%8A%A5%E5%91%8A.md) |
| 安全核查报告 | [blob](https://github.com/loriYu/AO3Reader/blob/3ebfc0ab61c9b4ef5b9b8494290d1a94f0a61ffa/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E5%8F%AA%E8%AF%BB%E8%AF%8A%E6%96%AD%E5%AE%89%E5%85%A8%E6%A0%B8%E6%9F%A5%E6%8A%A5%E5%91%8A.md) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/3ebfc0ab61c9b4ef5b9b8494290d1a94f0a61ffa/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E5%8F%AA%E8%AF%BB%E8%AF%8A%E6%96%AD%E5%AE%89%E5%85%A8%E6%A0%B8%E6%9F%A5%E6%8A%A5%E5%91%8A.md) |
| 用户操作说明 | [blob](https://github.com/loriYu/AO3Reader/blob/3ebfc0ab61c9b4ef5b9b8494290d1a94f0a61ffa/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E8%A7%84%E5%88%99%E8%AF%8A%E6%96%AD%E9%A2%84%E8%A7%88%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E.md) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/3ebfc0ab61c9b4ef5b9b8494290d1a94f0a61ffa/_tmp-ncm2-stage2d/ncm2/docs/NCM2%E7%AC%AC%E4%B8%80%E9%98%B6%E6%AE%B5B%E8%A7%84%E5%88%99%E8%AF%8A%E6%96%AD%E9%A2%84%E8%A7%88%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E.md) |
| 交付台账 | 本文件；链接以最终交付回复给出的 HEAD 为准 | 同左 |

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

- 业务源码：新增 rules 包与诊断页；修改 main_window 与 pages 导出（均为本批授权范围内）。
- 测试代码：新增 6 个 p1b 测试文件；同步 2 个既有 UI 导航断言。
- 数据库：未修改数据库结构；未写正式库；未执行真实资料处理。
