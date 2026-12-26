# NCM2 C1 动态广告规则词库持久化与管理 —— 交付台账

> 任务编号：NCM2-C1-IMPL
> 仓库：https://github.com/loriYu/AO3Reader
> NCM1 固定参考 SHA：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
> P1-B 最终 HEAD：`43e21c39e642fd72a53f7d5ccc1a8583ce97c722`
> 工作起点 HEAD：`e6252529f473fee863eb448a393218e69bb671d5`（P2 关闭后，与 `origin/main` 一致）

## 1. 基线与同步状态

| 项 | 值 |
| --- | --- |
| 起点基线 | `e6252529f473fee863eb448a393218e69bb671d5`，与 `origin/main` 一致；无他人未合入提交 |
| 远端核对 | 开工前 `fetch origin`，远端 `main` 同为 `e625252`；未覆盖或回退他人提交 |
| 工作区 | 本批 tracked 文件已提交；`__pycache__/`、`dev/`、`logs/` 为未跟踪本地产物，未入库 |

## 2. 提交链

| 序号 | 提交 SHA | 父提交 | 说明 |
| --- | --- | --- | --- |
| C1-1 | `c191714381ff79cf3ad29d7c33dd180297f2d1d3` | `e6252529f473fee863eb448a393218e69bb671d5` | feat(ncm2-c1): 动态广告规则词库持久化与管理（隔离库 ad_rules + CRUD/启停 + 诊断接入）；补仓储/校验/快照/服务接入/fail-closed/页面隔离测试 24 例 |
| C1-2 | `26cca28852d49a8a488c84db8ff7d9860812ccc9` | `c191714381ff79cf3ad29d7c33dd180297f2d1d3` | docs(ncm2-c1): 回填实施/迁移核对/测试/安全四份报告与矩阵状态 |
| C1-3 | `0722eb4bd5028156e9b891a363815a9053885119` | `26cca28852d49a8a488c84db8ff7d9860812ccc9` | docs(ncm2-c1): 台账提交链、固定 SHA 链接与指纹明细（台账自指收口） |
| C1-4 | `661339027aab3211dd2809319219677057eeacee` | `0722eb4bd5028156e9b891a363815a9053885119` | docs(ncm2-c1): 回填 §5.3 Raw 逐字节核验 17/17 PASS 结论与映射表指纹 |
| C1-R1-1 | `219b306f073fb257eb7bc4076af3302440b764a8` | `661339027aab3211dd2809319219677057eeacee` | fix(ncm2-c1-r1): 规则 target 部位过滤、诊断链路接入同一词库 + 部位隔离/装配集成测试 |
| C1-R1-2 | `8a6535c43cfa76c6c4251946c2174e520c152d1d` | `219b306f073fb257eb7bc4076af3302440b764a8` | docs(ncm2-c1-r1): 复核修复报告与矩阵状态回填 |
| C1-R1-3 | `782bfcebf88a81b44607e726515751e822ec8da9` | `8a6535c43cfa76c6c4251946c2174e520c152d1d` | docs(ncm2-c1-r1): 台账 R1 提交链、文件清单与指纹收口 |
| C1-R1-4 | `48db05a7f048643a8b6dab1808fd4f4c792a5340` | `782bfcebf88a81b44607e726515751e822ec8da9` | docs(ncm2-c1-r1): 回填台账收口提交 SHA |
| C1-R1-5 | `eab034d743f56b443e79b350ad7d5a79873157b2` | `48db05a7f048643a8b6dab1808fd4f4c792a5340` | docs(ncm2-c1-r1): 回填 §9.5 Raw 逐字节核验 9/9 PASS 结论（R1 最终 HEAD） |

## 3. 修改文件清单

### 3.1 业务源码（C1-1）

- `src/ncm2/library/orm.py`：新增 `AdRuleRow`（`ad_rules` 表）与类型/范围常量；补 `timezone` 导入。
- `src/ncm2/db/database.py`：`SCHEMA_VERSION` 14→15；新表由 `create_all` 建立，无补列迁移。
- `src/ncm2/rules/rule_store.py`：新增规则仓储 `AdRuleStore` / `RuleView` / `RuleStoreError`（CRUD、校验、诊断快照装配、fail-closed）。
- `src/ncm2/rules/service.py`：`RuleDiagnosisService` 可选注入 `rule_store`，启用规则并入快照与摘要。
- `src/ncm2/rules/__init__.py`：导出 `rule_store`。
- `src/ncm2/context.py`：新增 `rule_store` 槽位与 `attach_rule_store`。
- `src/ncm2/ui/app.py`：装配 `AdRuleStore` 并传入主窗口。
- `src/ncm2/ui/main_window.py`：条件挂载规则词库页与导航；隐私刷新遍历。
- `src/ncm2/ui/pages/__init__.py`：导出 `RulesLibraryPage`。
- `src/ncm2/ui/pages/rules_library_page.py`：规则管理页。

### 3.2 测试（C1-1）

- `tests/test_ncm2_c1_rule_store.py`：仓储/校验/快照/服务接入/fail-closed 21 例。
- `tests/test_ncm2_c1_rule_ui.py`：页面渲染/启停删除/主窗口条件挂载 3 例。

### 3.3 交付文档（C1-2）

- `roadmap-c1-impl_规则词库持久化_迁移核对表.md`
- `roadmap-c1-impl_规则词库持久化_实施报告.md`
- `roadmap-c1-impl_规则词库持久化_测试报告.md`
- `roadmap-c1-impl_规则词库持久化_安全核查报告.md`
- `NCM2.0_新旧功能映射表.md`：P12 / A25(C1) 状态回填；I 区持久化口径挂账拍板为入库 SQLite
- 本台账

## 4. 测试结果

| 项 | 结果 |
| --- | --- |
| C1 定向（store + UI） | **24 passed**（store 21 + UI 3） |
| 全量回归 | **1436 passed, 2 skipped, 0 failed** |
| 2 skipped | Windows 专用用例，Linux 如实跳过 |
| 基线对照 | P2 关闭时 1411 passed / 1 failed（归档并发偶发，复跑通过）/ 2 skipped；本批新增 24 例，全量无回归 |
| 环境 | Debian/Ubuntu Linux x86_64，Python 3.12.11，pytest 9.2.0，offscreen Qt |
| Windows | **本批未运行 Windows 测试**，Linux 结果不冒充 Windows |

## 5. 审核材料链接（固定 SHA，不随 main 漂移）

### 5.1 四份报告（C1-2 `26cca288`）

| 材料 | blob SHA1 | 字节 | SHA-256 前 16 | Raw |
| --- | --- | --- | --- | --- |
| 迁移核对表 | `520e3dc06fbddfb6880156efdeae1195690c77e7` | 5687 | `2d0e88b28f6cf1fb` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/26cca28852d49a8a488c84db8ff7d9860812ccc9/_tmp-ncm2-stage2d/ncm2/docs/roadmap-c1-impl_%E8%A7%84%E5%88%99%E8%AF%8D%E5%BA%93%E6%8C%81%E4%B9%85%E5%8C%96_%E8%BF%81%E7%A7%BB%E6%A0%B8%E5%AF%B9%E8%A1%A8.md) |
| 实施报告 | `6498f05a24a7733268945ba12e0fbbb8699ee012` | 6251 | `398fcb208f2428b7` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/26cca28852d49a8a488c84db8ff7d9860812ccc9/_tmp-ncm2-stage2d/ncm2/docs/roadmap-c1-impl_%E8%A7%84%E5%88%99%E8%AF%8D%E5%BA%93%E6%8C%81%E4%B9%85%E5%8C%96_%E5%AE%9E%E6%96%BD%E6%8A%A5%E5%91%8A.md) |
| 测试报告 | `b3099d8bf0d64d8952a4c2810cda8413296ea71e` | 4249 | `1119a95fefbad84f` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/26cca28852d49a8a488c84db8ff7d9860812ccc9/_tmp-ncm2-stage2d/ncm2/docs/roadmap-c1-impl_%E8%A7%84%E5%88%99%E8%AF%8D%E5%BA%93%E6%8C%81%E4%B9%85%E5%8C%96_%E6%B5%8B%E8%AF%95%E6%8A%A5%E5%91%8A.md) |
| 安全核查报告 | `18275f9e10527746f56929050be91d946288a9f3` | 3376 | `90ee10c5691a02a9` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/26cca28852d49a8a488c84db8ff7d9860812ccc9/_tmp-ncm2-stage2d/ncm2/docs/roadmap-c1-impl_%E8%A7%84%E5%88%99%E8%AF%8D%E5%BA%93%E6%8C%81%E4%B9%85%E5%8C%96_%E5%AE%89%E5%85%A8%E6%A0%B8%E6%9F%A5%E6%8A%A5%E5%91%8A.md) |
| 新旧功能映射表 | `7f267fa9499697e37fba4e2904a0352fc52d1a58` | 47680 | `2820e2fe03d86941` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/26cca28852d49a8a488c84db8ff7d9860812ccc9/_tmp-ncm2-stage2d/ncm2/docs/NCM2.0_%E6%96%B0%E6%97%A7%E5%8A%9F%E8%83%BD%E6%98%A0%E5%B0%84%E8%A1%A8.md) |

### 5.2 源码与测试（C1-1 `c191714`）

| 文件 | blob SHA1 | 字节 | SHA-256 前 16 | Raw |
| --- | --- | --- | --- | --- |
| `rules/rule_store.py` | `fed1a7f3ae032eb4552a911ff4cd859599efb07a` | 9132 | `547be1dcc4390b36` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/c191714381ff79cf3ad29d7c33dd180297f2d1d3/_tmp-ncm2-stage2d/ncm2/src/ncm2/rules/rule_store.py) |
| `rules/service.py` | `bb8f569fb8c9a436839d4aca21a508eb5fa0e42b` | 6550 | `e84d1b20179d3661` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/c191714381ff79cf3ad29d7c33dd180297f2d1d3/_tmp-ncm2-stage2d/ncm2/src/ncm2/rules/service.py) |
| `library/orm.py` | `f3cfbd46ce3bbe0910c9481a846f9dead3297084` | 50274 | `1dcccbf2ed1c6e7a` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/c191714381ff79cf3ad29d7c33dd180297f2d1d3/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/orm.py) |
| `db/database.py` | `11bd7d86a2e19db54fb9f2ccec0bd3e34d8e927a` | 7243 | `8782969c48faee30` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/c191714381ff79cf3ad29d7c33dd180297f2d1d3/_tmp-ncm2-stage2d/ncm2/src/ncm2/db/database.py) |
| `rules/__init__.py` | `d4087ddf2f69dc03448a9496e8b0ee4decb2cd2b` | 1150 | `48e26563ddede5db` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/c191714381ff79cf3ad29d7c33dd180297f2d1d3/_tmp-ncm2-stage2d/ncm2/src/ncm2/rules/__init__.py) |
| `context.py` | `c901b9c4808f2ed9a5621085fbed1a6e4185a927` | 18394 | `164515e50060af39` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/c191714381ff79cf3ad29d7c33dd180297f2d1d3/_tmp-ncm2-stage2d/ncm2/src/ncm2/context.py) |
| `ui/app.py` | `a6f274ad6dd1f4dc19695378f6f6688f5fb476be` | 8403 | `9f5f43f1ecc30ba9` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/c191714381ff79cf3ad29d7c33dd180297f2d1d3/_tmp-ncm2-stage2d/ncm2/src/ncm2/ui/app.py) |
| `ui/main_window.py` | `43c3e127790c42ca797b6960f3087c98a88a819c` | 19850 | `52775fcb218ceaf2` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/c191714381ff79cf3ad29d7c33dd180297f2d1d3/_tmp-ncm2-stage2d/ncm2/src/ncm2/ui/main_window.py) |
| `ui/pages/__init__.py` | `350ce946495945c9af4bb72233e5abdbd43e4180` | 560 | `02e7f321017334c9` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/c191714381ff79cf3ad29d7c33dd180297f2d1d3/_tmp-ncm2-stage2d/ncm2/src/ncm2/ui/pages/__init__.py) |
| `ui/pages/rules_library_page.py` | `b57c5791f4b7b215d71ee25fe8909649f0397345` | 10304 | `feeafef6b5fef5e2` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/c191714381ff79cf3ad29d7c33dd180297f2d1d3/_tmp-ncm2-stage2d/ncm2/src/ncm2/ui/pages/rules_library_page.py) |
| `test_ncm2_c1_rule_store.py` | `795ac6d52a52b6ee79c123c472c875e97b845fe1` | 9272 | `a5bf40c4cdaf201b` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/c191714381ff79cf3ad29d7c33dd180297f2d1d3/_tmp-ncm2-stage2d/ncm2/tests/test_ncm2_c1_rule_store.py) |
| `test_ncm2_c1_rule_ui.py` | `e966fbcbd066270ec695ea7b6f08719664cef349` | 2767 | `fcbeb44317cbab64` | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/c191714381ff79cf3ad29d7c33dd180297f2d1d3/_tmp-ncm2-stage2d/ncm2/tests/test_ncm2_c1_rule_ui.py) |

### 5.3 Raw 逐字节核验结论

推送后按各文件对应提交 SHA 从 `raw.githubusercontent.com` 下载核验：

- 覆盖范围：§5.1 全部 5 份文档 + §5.2 全部 12 份源码/测试，共 **17 份**。
- 核验口径：HTTP 状态码 `200`；`Content-Length` = 实际下载字节数 = 本地文件字节数；下载体 SHA-256 与本地文件逐字节一致（blob SHA1 与 §5.1/§5.2 表一致）。
- 结果：**17/17 PASS，0 FAIL**；无截断、无编码转义、无远端与本地不一致。
- 核验环境：Debian/Ubuntu Linux x86_64，Python 3.12.11 `urllib`；中文路径经 `urllib.parse.quote(safe="/")` 编码。
- 台账自身 blob 随收口笔变化，按自指口径不列入指纹表。

## 6. 安全边界

- 规则只参与只读诊断 / 扫描，不自动改写任何已入库资料；本批不提供重扫、预览、清洗写回入口。
- 持久化走隔离 SQLite；损坏 / 缺表 fail-closed，不伪装空表、不静默丢用户规则。
- 不缓存跨会话可变词表，不退回模块级全局可变状态；复用 P1-B 不可变快照与规则摘要。
- 未连接正式资料库 / 正式资料目录 / 真实云端；未削弱既有授权、审计、路径守卫与写入保护。

## 7. 未解决事项（后续批次）

1. C2 已入库资料按选单只读重扫（单本 / 多选 / 批量，命中规则 + 片段留痕）。
2. C3 清洗预览与人工确认（原文 / 预览 / 命中规则 / 片段对照，逐本 / 批次确认）。
3. C4 单本 / 批量清洗写回（04 闸门 + 07 版本身份 + 审计约束下逐本真实写回）。
4. C5 原始内容保护与恢复（清洗前留痕、版本关系、规则 + 确认记录、误删恢复、幂等识别）。
5. 规则词典增删、导入 / 导出、测试实验室；误判反馈回流规则表。
6. Windows / NTFS 行为待专项实测。

## 8. 本轮是否修改业务源码 / 测试 / 数据库

- 业务源码：见 §3.1，未扩出规则持久化与管理范围。
- 测试代码：见 §3.2，仅本批新增两份隔离测试。
- 数据库：新增 `ad_rules` 表（schema 14→15）；未写正式库；未执行真实资料处理。

---

## 9. C1-R1 复核修复追加记录

### 9.1 复核问题与修复

- **范围未生效**：初版 `diagnosis_context()` 扁平合并全部启用规则，`target` 被丢弃；R1 新增 `diagnosis_target_contexts()` 按 body/head/summary 分组（all 三处生效，body/head/summary 仅对应部位），诊断编排按部位取对应分组快照。
- **链路未接通**：初版诊断预览页默认新建无仓储服务；R1 主窗口持有同一 `rule_store` 并据此构造诊断服务，诊断页复用该实例。
- **摘要口径**：`compute_rule_digest` 增加按部位分组的 `store_rules` 载荷；空 / 全停用时不写该键，P1-B 基线摘要值不变。
- **如实说明**：导入流水线（`library/ingest/`）当前不调用广告诊断服务，新书导入不自动识别，属后续批次；本批接通的是既有只读诊断预览入口。

### 9.2 R1 修改文件清单

**源码（C1-R1-1 `219b306`）**

- `src/ncm2/rules/rule_store.py`：新增 `diagnosis_target_contexts()` 部位分组快照；`_enabled_views` / `_build_context` 抽取复用；扁平 `diagnosis_context()` 保留兼容。
- `src/ncm2/rules/service.py`：按部位合并显式 extra 与词库分组，分别传入 body/head/summary/建议；摘要按部位分组记录词库规则；补 `orm` 导入。
- `src/ncm2/rules/constants.py`：`compute_rule_digest` 增加 `store_rules` 分组载荷（空则不入摘要）；新增 `_store_rules_payload`。
- `src/ncm2/ui/main_window.py`：注入 `RuleDiagnosisService`（复用同一 `rule_store`）并传给诊断预览页。

**测试（C1-R1-1 `219b306`）**

- `tests/test_ncm2_c1_target_scope.py`：部位隔离 / 分组快照 / 停用排除 / 启停改范围改内容 / 摘要回退基线 / 与显式 extra 分离，共 10 例。
- `tests/test_ncm2_c1_app_integration.py`：真实装配同一实例 / 即时变化 / 重启复读 / 缺表 fail-closed，共 5 例。

**文档（C1-R1-2 `8a6535c4`）**

- `docs/roadmap-c1-impl_规则词库持久化_复核修复报告_R1.md`
- `docs/NCM2.0_新旧功能映射表.md`：P12 / A25 范围过滤与装配接通状态回填。

### 9.3 R1 指纹明细

**源码与测试（C1-R1-1 `219b306f073fb257eb7bc4076af3302440b764a8`）**

| 文件 | blob SHA1 | 字节 | SHA-256 前 16 |
| --- | --- | --- | --- |
| `rules/constants.py` | `1ba266beb394fb18e94b3c282ffe1e130d14ac77` | 10471 | `500304b8e74ea082` |
| `rules/rule_store.py` | `822e8fca5af6e41c0e9dea5b99655fed73faa4dc` | 11002 | `c7982ecc836517e3` |
| `rules/service.py` | `f5a474dfb68ed6c01ee0e5e7c1c7b89775d4d880` | 7839 | `5985af1250d23826` |
| `ui/main_window.py` | `cd2aa1320477a68370c15adab5b47b5850897205` | 20294 | `39a265842c7c4025` |
| `test_ncm2_c1_target_scope.py` | `ec120b7291444fbd6f0f696ed089120183c0c0db` | 8132 | `3039c0defa2bf9cd` |
| `test_ncm2_c1_app_integration.py` | `ddacdd5719862a4b2bc83c5d5aaefc88a0b27fc6` | 5315 | `f818c7ef8a3eaf04` |

**文档（C1-R1-2 `8a6535c43cfa76c6c4251946c2174e520c152d1d`）**

| 文件 | blob SHA1 | 字节 | SHA-256 前 16 |
| --- | --- | --- | --- |
| `NCM2.0_新旧功能映射表.md` | `fc35d8905e746ed2c95e6ae88325fe0a629b3bab` | 48656 | `84610726fab05a86` |
| `复核修复报告_R1.md` | `76645ae5de418b14d43b2480934ab704e6d63dca` | 6770 | `9a43236db08d2fc1` |

### 9.4 R1 测试结果

| 项 | 结果 |
| --- | --- |
| R1 定向（C1 + P1B + 新增部位隔离/集成） | **114 passed** |
| 全量回归 | **1451 passed, 2 skipped, 0 failed** |
| 基线对照 | C1 关闭时 1436 passed / 2 skipped；R1 新增 15 例（10 部位隔离 + 5 装配集成），无回归 |
| 环境 | Debian/Ubuntu Linux x86_64，Python 3.12.11，pytest 9.2.0，offscreen Qt |
| Windows | **本批未运行 Windows 测试**，2 skipped 为 Windows 专用用例，Linux 结果不冒充 Windows |

### 9.5 R1 Raw 逐字节核验

按对应提交 SHA 从 `raw.githubusercontent.com` 下载核验：覆盖 §9.2 全部 6 份源码/测试（`219b306`）+ 2 份文档（`8a6535c4`）+ 本台账（最终 HEAD），共 **9 份**。口径：HTTP 200；`Content-Length` = 实际下载字节 = 本地字节；下载体 SHA-256 与本地逐字节一致。结果 **9/9 PASS，0 FAIL**，无截断、无编码转义、无远端本地不一致。台账自身 blob 随收口笔变化，按自指口径不列入指纹表。

### 9.6 R1 边界

未实施 C2 重扫、C3 预览确认、C4 清洗写回、C5 保护恢复；未做规则导入导出/实验室、简介重抽、书尾垃圾行、命名清理、byline/titleclean；未连接正式库/目录/云端；未削弱既有授权、审计、fail-closed 与写入保护。
