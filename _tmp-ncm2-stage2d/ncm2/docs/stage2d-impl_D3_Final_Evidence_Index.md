# D3 证据索引（D3.1e 定稿合并版）

> 远端归档仓库：`loriYu/AO3Reader`，分支 `main`，归档目录 `_tmp-ncm2-stage2d/ncm2/`。
> 本地仓库：`F:\NCM`，分支 `feat/ncm2-base`（本地链不二次推归档）。
> 本索引所有 SHA、父提交、Blob 均来自真实 Git 记录（`git rev-parse` / `git ls-tree` / `gh api` 核对）；未取得 Git 记录的内容不登记为归档证据。

## 证据类型区分（避免混淆）

- **归档证据**：远端 `main` 提交对象、Tree、Blob，可经 `gh api` 独立复核。
- **本地回填证据**：本地 `feat/ncm2-base` 提交，仅存在于本地仓库；回填内容**未推送到远端**，远端归档副本不含回填版文档。
- **测试日志证据**：归档 `docs/` 内 pytest 控制台日志文本；记录的是对应轮次在隔离环境的真实运行结果，本轮整理人员未在归档侧重跑 pytest。
- **本轮源码复核**：D3.1e 整理阶段对归档 HEAD 源码的逐行核对结论，不等同于新一轮测试运行。

## 一、归档提交链（远端 main）【归档证据：git log / gh api 核对】

| 轮次 | 归档提交 SHA | 父归档 SHA | 归档性质 | 归档日志测试统计（归档日志证据） |
| --- | --- | --- | --- | --- |
| D3 首版 | `2909c94e3dea37bf97c840c19be3f2bad5087297` | `c6b44a7f13d75701390157bda997b07e8ebb562d`（D2.1 归档） | 授权持久化模型 + 状态机首版 | 定向 40 passed；全量 349 passed, 1 skipped |
| D3.1 | `82ef5055b11c732328ab13719dd2e11122d32dae` | `2909c94e3dea37bf97c840c19be3f2bad5087297` | P0-1～P0-4 定向整改 + 迁移测试 | 定向 78 passed；全量 387 passed, 1 skipped |
| D3.1b | `52de8915f385da170a9d75ebf36b4501af825d7d` | `82ef5055b11c732328ab13719dd2e11122d32dae` | 双实例真并发补证 + 迁移边界标注 | 定向 79 passed；全量 388 passed, 1 skipped |
| D3.1c | `54a903daf375713754032cce59dd6c33daa78e61` | `52de8915f385da170a9d75ebf36b4501af825d7d` | P0-4 授权服务启动恢复生产接线 | 定向 84 passed；全量 393 passed, 1 skipped |
| D3-Final-Audit | `906059e3eba2eaf577aee77bd85dd47694c78a04` | `54a903daf375713754032cce59dd6c33daa78e61` | 最终验收准备五份材料（仅文档，未改生产代码） | 复用 D3.1c 复现记录 84 / 393；本轮未新增运行 |
| D3.1d | `9065648b5a7096991724160a34ace8282bc9fb82` | `906059e3eba2eaf577aee77bd85dd47694c78a04` | OI-1/2/3/6 最小测试补证（仅测试 + 材料，未改生产源码） | 定向 97 passed, 0 skipped；全量 406 passed, 1 skipped（407 collected） |
| D3.1e | `aa6689958f3c2553ec746a9c9c934f389d9d080d` | `9065648b5a7096991724160a34ace8282bc9fb82` | D3 最终验收材料合并定稿（仅四份 md + 本轮 diff，未改生产/测试/数据） | 复用 D3.1d 记录 97 / 406；本轮未新增运行 |

- 链校验：D3.1d 父提交 = D3-Final-Audit 归档提交 `906059e…`，与任务基线一致；D3.1e 父提交 = D3.1d 归档提交 `9065648…`。
- 归档 HEAD（D3.1e 归档时点）：`aa6689958f3c2553ec746a9c9c934f389d9d080d`；远端 `main` 与本地归档仓库 HEAD 一致（`gh api` 核对）。
- D3.1e 归档 / 本地回填链的独立收尾记录：`stage2d-impl_D3_Final_Archive_Closeout.md`。

## 二、本地提交链（feat/ncm2-base）【本地回填证据：git rev-parse 核对；未推归档】

| 轮次 | 本地主体提交 | 主体父提交 | 本地回填提交 | 回填父提交 |
| --- | --- | --- | --- | --- |
| D3 首版 | `1d97b0933d7de074225a450dc9f277800863c438` | `52c38e84a9a9ca826419b7abad7d40bf22f416bb` | `68d066b4d30d10f8884d0ca7990f5a70565e1446` | `1d97b0933d7de074225a450dc9f277800863c438` |
| D3.1 | `5cf0ef668cbb0374eee5937152006bf79ae2ce6f` | `68d066b4d30d10f8884d0ca7990f5a70565e1446` | `262f441db2f4ae9ea456dc7bb74f9a84de4f2fb2` | `5cf0ef668cbb0374eee5937152006bf79ae2ce6f` |
| D3.1b | `37f98fd70b41ea344483a4abf24443cf23b55f80` | `262f441db2f4ae9ea456dc7bb74f9a84de4f2fb2` | `9d83ee19f4b44495791afc14064f1900bf846ce0` | `37f98fd70b41ea344483a4abf24443cf23b55f80` |
| D3.1c | `348d5a0329633f0913265f509af6a3792f620eb2` | `9d83ee19f4b44495791afc14064f1900bf846ce0` | `def1fbbb7773e678c2b09c78810b0c92e8c7c48a` | `348d5a0329633f0913265f509af6a3792f620eb2` |
| D3-Final-Audit | （材料随本地回填） | `def1fbbb7773e678c2b09c78810b0c92e8c7c48a` | `73ce6e177d65f414c22d6245d387aaaf6ab9538b` | `def1fbbb7773e678c2b09c78810b0c92e8c7c48a` |
| D3.1d | `8185625110583064fe7ab86cfa149f50b7b6e3da` | `73ce6e177d65f414c22d6245d387aaaf6ab9538b` | `7e6217326ae92982f319c00e50c06224830eba80` | `8185625110583064fe7ab86cfa149f50b7b6e3da` |
| D3.1e | `9766ad49771a6cbf270de74a87797e61b3dd9ecd` | `7e6217326ae92982f319c00e50c06224830eba80` | `062344471aaee5ff0dbb8c7b0cec948ee4704c9b` | `9766ad49771a6cbf270de74a87797e61b3dd9ecd` |

- 本地回填提交仅回填本地文档中的 SHA/Blob 追溯记录，**不二次推归档**；远端归档副本内的交付说明为归档时点占位版本。
- D3.1e 本地四份 md 与远端归档 blob 逐字节一致（blob 见 §三）；本地 diff 前缀为 `ncm2/`，归档 diff 前缀为 `_tmp-ncm2-stage2d/ncm2/`，属路径口径差异，非内容分歧。

## 三、归档 HEAD 关键文件 Blob SHA【归档证据：git ls-tree / gh api 核对】

归档 HEAD `9065648…`，目录 `_tmp-ncm2-stage2d/ncm2/`：

### 生产源码（本轮 D3.1e / D3.1d 零改动）

| 文件 | Blob SHA | 说明 |
| --- | --- | --- |
| `src/ncm2/security/grant_service.py` | `54e4569c0dc10bb5267ad63bc280f62538ff195f` | 授权服务；与 D3.1c / D3-Final-Audit 一致，D3.1d、D3.1e 未改 |
| `src/ncm2/context.py` | `2dbb93781acf4f76bc5500cd4686fc9b4dd9fb88` | 受控槽位 + `attach_grant_service` |
| `src/ncm2/ui/app.py` | `ba7a8a6c995671b22e2f9220422e342334b41699` | 装配顺序 DB → 授权恢复 → protected entry → 任务恢复 |
| `src/ncm2/library/orm.py` | `28b4dde5bbc125e20e407f97e44b940f82843446` | 授权三表 ORM |
| `src/ncm2/security/errors.py` | `f8f5d136897b8285984ee75cacf4252afcca9401` | 授权异常类型 |
| `src/ncm2/security/policy.py` | `92f0149f01fb2c55cf58b098121415350e9a48fc` | 枚举 / 类别 / 白名单矩阵 |

### 测试文件

| 文件 | Blob SHA | 说明 |
| --- | --- | --- |
| `tests/test_grant_service.py` | `2e90e15021f8bd2f13d1f4785446c0586734320d` | D3.1d 追加 OI-1/2/3 |
| `tests/test_grant_startup_resilience.py` | `8a47410f4b173cf3f44ff7e22a4c279d1294fd55` | D3.1d 新增，OI-6 三例 |
| `tests/test_schema_migration.py` | `94c2969e55644e5e20bf35ccb5f78f00843be805` | Schema 5→6 伪旧库 6 例 |
| `tests/test_zzz_grant_startup_wiring.py` | `bdeb8f87cc2c2966d59de94f62b3456ee845ffd8` | 完整装配路径 5 例 |

### D3.1d 归档材料

| 文件 | Blob SHA | 大小 |
| --- | --- | --- |
| `docs/stage2d-impl_D3.1d_grant_service_pytest.txt` | `64e264424be88caabc3bfcce44384e2ffa80a4e5` | 9469 B（定向 97 passed） |
| `docs/stage2d-impl_D3.1d_full_pytest.txt` | `dfde5f1340b9783ed42fb674f4d38e4168b5a8e5` | 36847 B（全量 406 passed, 1 skipped） |
| `docs/stage2d-impl_D3.1d_rectify.diff` | `a2e8afb0ec1f2b973d4796a971be28a950a689a7` | 8079 B（仅两个测试文件，不含 `ncm2/src/`） |
| `docs/stage2d-impl_D3.1d_补证说明.md` | `2bcc90dd91d232731096c680a37d8d206b5b7434` | 7676 B（归档时点占位版 §8） |

### D3.1e 归档材料（归档提交 `aa66899…`，仅文档）

| 文件 | 远端 Blob SHA | 说明 |
| --- | --- | --- |
| `docs/stage2d-impl_D3_Final_Acceptance_Matrix.md` | `80e2e249d2552978fbed53b94947413de15bda10` | 22 项验收矩阵 + P0 复查 + D3.1d 补证状态表 |
| `docs/stage2d-impl_D3_Final_Acceptance_Report.md` | `92cff22c34dbba8fb65fd5b23aa617e185c5ae81` | 最终验收报告（结论：需要补充证据后再进入） |
| `docs/stage2d-impl_D3_Final_Evidence_Index.md` | `89fa33665555f32483c4ec3fb517ece368faa23a` | D3.1e 归档时点占位版；D3.1e 链由本表 §一/§二与 Closeout 记录补全 |
| `docs/stage2d-impl_D3_Final_Open_Issues.md` | `3b121d83b5344ba321b24d4e24a45dda59ca7ca3` | 未验证项与后续阶段归属 |
| `docs/stage2d-impl_D3_Final_Acceptance.diff` | `eeea3b228864f58b4b93b4ff4bd7be2a19d1736` | 本轮文档改动 diff（仅四份 md，不含 `ncm2/src/`、`ncm2/tests/`） |

## 四、测试日志证据（按轮次分列，不叠加）【归档日志核对】

| 轮次 | 定向（授权/迁移/装配/韧性） | 全量回归 | 归档日志文件 |
| --- | --- | --- | --- |
| D3 首版 | 40 passed | 349 passed, 1 skipped | `stage2d-impl_D3_grant_service_pytest.txt` / `stage2d-impl_D3_full_pytest.txt` |
| D3.1 | 78 passed | 387 passed, 1 skipped | `stage2d-impl_D3.1_grant_service_pytest.txt` / `stage2d-impl_D3.1_full_pytest.txt` |
| D3.1b | 79 passed | 388 passed, 1 skipped | `stage2d-impl_D3.1b_grant_service_pytest.txt` / `stage2d-impl_D3.1b_full_pytest.txt` |
| D3.1c | 84 passed（7.25s） | 393 passed, 1 skipped（22.96s） | `stage2d-impl_D3.1c_grant_service_pytest.txt` / `stage2d-impl_D3.1c_full_pytest.txt` |
| D3.1d | 97 passed, 0 skipped（7.26s） | 407 collected；406 passed, 1 skipped（22.67s） | `stage2d-impl_D3.1d_grant_service_pytest.txt` / `stage2d-impl_D3.1d_full_pytest.txt` |

- 各轮数字为对应轮次归档日志记录，**不得跨轮次相加**；D3.1d 是后续补证后的结果，取代 D3.1c 作为当前授权服务测试基线。
- 运行环境（D3.1d 日志头）：Windows-11 win32，Python 3.13.18，pytest 9.2.0（pluggy 1.7.0），解释器 `F:\NCM\rt\venv\Scripts\python.exe`，rootdir `F:\NCM\ncm2`，`QT_QPA_PLATFORM=offscreen`，隔离 `tmp_path` SQLite。
- 唯一 skipped：`tests/test_path_guard.py::test_symlink_outside_rejected`（L81 `pytest.skip`），原因：当前环境无创建符号链接特权，WinError 1314（`pytest-of-Lori/.../escape.lnk`）；与 D3 授权无关，原状保留，未删除、未弱化。
- 全量中另有 `test_preview_unchanged_marked_skipped` 一例用例名含 "skipped" 但结果为 PASSED，不计入 skipped 统计；summary 仅 SKIPPED [1]。

## 五、归档副本与本地回填版本差异（必须明确）

1. 各轮交付说明在归档推送时点，"本地主体 / 归档提交 / Blob 清单"为 `<待回填>` 占位；归档副本保留该占位版本。
2. 本地回填提交在本地 `docs/` 回填上述 SHA 与 Blob 表；按历史归档链路口径，**回填内容不二次推归档**。
3. 因此远端归档的交付说明 blob 为占位版；本地回填版 blob 与远端不同，属预期，**不代表远端已包含回填内容**。
4. 生产源码一致性：除交付说明文档外，归档 HEAD 生产源码与本地主体提交一致；本地回填提交未改动任何生产代码。
5. 本批 D3.1e 定稿文档为独立验收材料，不修改已归档生产代码；归档提交 `aa6689958f3c2553ec746a9c9c934f389d9d080d`（父 `9065648…`）、本地主体 `9766ad4…`、本地回填 `0623444…`，完整链见 `stage2d-impl_D3_Final_Archive_Closeout.md`。

## 六、既有回归基线（未在本批放宽）

- M5b 既有攻击链测试（自构网关 / 自造凭证 / 伪造票据 / 公开 API 边界 / 无工厂令牌）保持通过；D3 各轮归档文件清单均未触碰 `entry_point.py` / `issuer.py` / `permit.py` / `policy_gate.py`。
- M6 既有状态机 / 调度 / 异常恢复核心未改；授权恢复与任务恢复职责分离（Matrix #21）。
- T01–T38 属批次 D 完整测试设计范围；D3 授权服务测试通过**不代表** T01–T38 全部通过，未在本索引整体标记为通过。
