# NCM2.0 F-4b · 发布验收报告（隔离开发阶段汇总）

> 本报告为 F 批次收尾的**可追溯汇总产物**，对应蓝图矩阵 10 待开发 4 中的"验收报告"。本轮为 F-5c R2 合并 main 后的证据对齐更新：`src/`、`tests/` 零改动，仅在 `docs/` 下更新本报告及配套留证台账；不补做功能、不重开已通过批次。

## 0. 性质与适用边界（先读，不越界解读）

- 本报告是**隔离开发阶段**的 F 批次集成验收汇总：验证环境为 Linux 隔离 SQLite + `tmp_path` 虚构资料 + `QT_QPA_PLATFORM=offscreen` UI + 注入 Mock / 内存替身传输层，专用假凭据，不连真实后端。
- **本报告不是 NCM2.0 正式发布验收**，**不是用户最终可用性验收**，也不构成生产上线许可、正式库迁移许可或对外发布许可。
- 环境挂账项（见 §5）尚未解除：真实云端连通、真实凭据 Vault、真实远端删除演练、真实磁盘损坏 / 库锁定中断恢复、Windows 实机重解析点、跨进程线性化等均未做真实环境验收。隔离 Mock 结果不得表述为真实后端、真实介质或生产验收通过。
- 本报告不启动 F-4c，不进入 G 类最终销账，不重开任何已通过批次。

## 1. 基线与环境

| 项 | 值 |
| --- | --- |
| 施工前基线 HEAD | `667f1476f0aa9176d655ae1e6701db7798e1ccba`（= `origin/main`，平齐；F-5c R2 留证提交） |
| 运行环境 | Linux VM；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；cryptography 51.0.1；QT_QPA_PLATFORM=offscreen |
| 身份 | `whoami=user`，非 root；无 Windows 实机；未连接任何真实云端 / 正式库 / 正式资料目录 |
| 本轮定向 / 相邻复测读数 | **659 passed / 0 failed**（三批隔离复测，明细见 §1.1）；隔离 SQLite + `tmp_path` 虚构资料 + Mock/内存替身传输层 |
| 全量测试读数 | 本轮**未重跑全量**；历史全量读数 **2540 passed / 17 skipped / 0 failed** 记于旧基线 `b295ad9`，仅作对照，**不申报为当前基线全量通过**；隔离无头 VM 全量可能静默提前退出，取证以定向 + 相邻回归为准 |
| 本轮改动范围 | 仅 `docs/`；`src/ncm2/`、`tests/` 零改动（`git diff --stat HEAD src/ tests/` 为空） |

### 1.1 本轮定向 / 相邻复测明细（基线 `667f147`，隔离环境）

| 批次 | 测试文件 | 结果 |
| --- | --- | --- |
| 第一批（E1/E2/E3 + F-5a/F-5b/F-5c） | E1 五文件、E2 两文件、E3 两文件、`test_d_alpha_dependency_boundary.py`、`test_g0_d5_10_write_bypass_four_check.py`、`test_entry_point.py`、`test_gateway.py`、`test_permit.py`、`test_writer_metadata.py` | **308 passed**（66.60s），0 failed |
| 第二批（E4 全套 + F-1/F-2/F-4a） | E4 十四文件、`test_d7_f_trial_e4_assembly.py`、`test_d7_f2_delete_record_action.py`、`test_d7_f5_backup_restore_rollback.py` | **310 passed**（57.70s），0 failed |
| 第三批（集成链 / 并发幂等 / 后台入口） | `test_d7_f1_local_ingest_chain.py`、`test_d7_f2_permission_task_chain.py`、`test_d7_f3_cloud_isolation_chain.py`、`test_d7_f_batch_integration.py`、`test_d7_f4_concurrency_idempotency.py`、`test_b2_task_action.py` | **41 passed**（11.06s），0 failed |

- 三批合计 **659 passed / 0 failed**；warnings 仅为既有 SQLAlchemy 弃用告警，非失败。
- 上述均为隔离 Mock / `tmp_path` + 符号链接探测接缝结果，不构成真实云端、真实介质、Windows 实机或生产验收。

## 2. 蓝图原始定位（不重新规划）

| 出处 | 原始表述 |
| --- | --- |
| 覆盖矩阵 10 待开发 4（L253） | 发布与回滚流程：备份、可回退、验收报告、版本标记 |
| 覆盖矩阵 10 前置 / 验收（L256） | 前置：各业务专题落地；05 云端适配；08 备份。验收：未验证项逐项有测试覆盖；回滚可退；发布验收报告可追溯 |
| 业务顺序 F 批次范围（L114） | 10：端到端隔离环境测试；云端沙箱连通；并发/幂等/备份损坏可恢复性；九类后台入口行为核查；发布与回滚流程（备份/可回退/验收报告/版本标记） |
| 业务顺序 F 前置（L110） | 前置依赖：E1–E4 落地 |
| 业务顺序 F 验收（L117） | 未验证项闭环；回滚可退；发布验收报告可追溯；旧版 v0.4.207 保留正常使用能力 |

**F-4b 与相邻子项分工**：
- **4a 备份 / 可回退 / 发布单元登记**：已由 F-4a 关闭（见 §3、§4 项 4a）。
- **4b 验收报告（本报告）**：汇总已有隔离证据，建立 SHA / 测试文件 / 台账可追溯关系。
- **4c 程序版本标记体系 / 程序文件版本回滚 / 旧版共存**：**尚未完成，阻断中**（见 §6），不在本报告内虚构能力。

## 3. 已汇总批次清单与可追溯索引

> 提交 SHA 为该批次功能提交 / 对应 Raw 留证提交的短 SHA；测试文件用例数为本报告编制前在当前 HEAD 下实际 `grep -c "def test_"` 统计。台账为 `docs/` 下对应验收对照 / Raw 留证文件。

### 3.1 E 批次（云端只读 / 上传 / 删除 / 凭据与清洗）

| 批次 | 隔离内范围 | 功能提交 / 留证提交 | 测试文件（用例数） | 验收台账（docs/） | 状态 |
| --- | --- | --- | --- | --- | --- |
| E1 云端只读适配 / 对账 | Cloudreve v4 / S3 列表分页元数据、权限与不存在区分、哈希/ETag、冲突不确定、分页中断恢复、对账七类结果、超时限流畸形响应、日志脱敏、本地库无写入 | R2 `cde1b24`/`a9e884a`；R3 `79f4364`/`58c09cb`；R4 `905247a`/`32aa7f0`；完成度核对 `12e798d`/`c6d0d93` | `test_d7_e1_cloud_reconcile.py`(27)、`test_d7_e1_r1_cloud_read_assembly.py`(11)、`test_d7_e1_r2_http_readonly.py`(11)、`test_d7_e1_r3_credential_scheme.py`(14)、`test_d7_e1_r4_loopback_host.py`(4) | E1 R2/R3/R4 实现交付与 Raw 留证记录、完成度核对台账 | 隔离闭环；真实远端挂账 UV-2 |
| E2 上传补缺 | scheduler 接入、PathGuard 受控读取器、远端同名预检与冲突/覆盖确认、上传后核验、有限重试、失败/超限副本导出、进度与取消；覆盖前远端身份降级 fail-closed | 隔离闭环 `a89ea62`/`390db23`；R1 `44215a8`/`187313b`；盘点 `97becff`/`e335f12` | `test_d7_e2_upload_service.py`(26)、`test_d7_e2_r2_overwrite_scheduler.py`(17) | E2 隔离闭环、R1 复核、盘点 Raw 留证台账 | 隔离闭环；真实后端往返核验挂账 UV-2 |
| E3 删除工作流 | 只读对账分流远端孤立对象 + cloud-delete handler 逐条闭环；授权/确认/复核仍走服务层 fail-closed | `61fc994`/`494f4c4` | `test_d7_e3_delete_service.py`(44)、`test_d7_e3_delete_handler.py`(7) | E3 Raw 指纹核验记录 | 隔离闭环；真实远端删除演练挂账 UV-3 |
| E4 凭据 Vault 与清洗闭环 | Vault 加解密/锁定/条目模型、迁移装配接缝与库一致性、身份五级、清洗闭环、复核留痕、脱敏外显；服务层主线收口 | 收口 `3d331cf`/`3ad0af1`；口径更正 `f69e0f0`；R1 `fe2d927`/`c717a75`；R1.1 `de6d167`/`a2d7705`；R1.2 `2854dd7`/`1aa30e6` | `test_d7_e4_clean_service.py`(14)、`test_d7_e4_crypto_vault.py`(21)、`test_d7_e4_identity.py`(18)、`test_d7_e4_redact_ext.py`(11)、`test_d7_e4_review_service.py`(11)、`test_d7_e4_vault_migration.py`(5)、`test_d7_e4r1_1_review_persist_redact.py`(7)、`test_d7_e4r1_2_remote_link_reverify.py`(12)、`test_d7_e4r1_3_remote_version_authority.py`(11)、`test_d7_e4r1_clean_identity.py`(6)、`test_d7_e4r1_redact_wiring.py`(4)、`test_d7_e4r1_review_gate.py`(6)、`test_d7_e4r1_vault_migration_assembly.py`(14)、`test_d7_e4r1_vault_unlock.py`(13) | E4 收口核对、Raw 留证、R1/R1.1/R1.2 台账 | 隔离闭环；真实凭据库与加密后端挂账 UV-4 |

### 3.2 F 批次（集成链 / 后台记录清理 / 快照备份回滚 / 安全三类测试）

| 批次 | 隔离内范围 | 功能提交 / 留证提交 | 测试文件（用例数） | 验收台账（docs/） | 状态 |
| --- | --- | --- | --- | --- | --- |
| F-1 试用链 E4 接线 | 隔离试用链装配 E4 服务（Vault/迁移/清洗/复核）经既有 context 接缝接入 trial_app；生产 `app.py` 不变，Vault 未解锁，不接云端写入口 | `eaea7d9`/`e0a70f6` | `test_d7_f_trial_e4_assembly.py`(6) | F-1 Raw 留证台账 | 隔离闭环 |
| F-2 后台记录清理入口 | `delete_record` 隔离行为核查：未结束拒绝、审计缺失 fail-closed、闭环留痕、子表清理、mark_started 计数断言；未开放新写入口 | `e7ab0ad`/`96dd055`；R1 `4431bbc`/`700f516`；R1.1 `1081dbe`/`e42229e` | `test_d7_f2_delete_record_action.py`(6) | F-2 各轮 Raw 留证台账 | 隔离闭环 |
| F-4a 隔离快照备份 / 回滚 / 发布登记 | 数据快照（DB 一致性快照 + Library 正文 + 版本/结构标识记录）备份、可回退、发布单元登记；R1–R7 路径安全收口（根目录归属、单组件 ID、根运行时边界、子目录边界、中间目录逐级校验、manifest 自身路径安全、身份核对） | 复核材料 `f870cd5`/`e6cc6c7`；R1 `52f7cb2`/`cf5945b`；R2 `e738a3d`/`1bf81fe`；R3 `9825071`/`40b32e0`；R4 `8e9fee3`/`bd2e505`；R5 `3cb0701`/`6b20ac0`；R6 `cc7d8b1`/`86fc344`；R7 `cdb5010`/`1bbc0d1` | `test_d7_f5_backup_restore_rollback.py`(83) | F-4a R1–R7 验收矩阵与剩余项盘点、各轮 Raw 留证台账 | 隔离闭环；真实介质回滚挂账 UV-5 |
| F-5a 依赖边界静态检查 | AST 静态扫描业务消费层对受保护适配器的直依赖；根目录/不可访问/枚举异常 fail-closed；权限位测试跨平台能力判断 skip | 对照 `6fbe5ff`/`dcaede8`；R1 `b75be20`/`5e546bf`；R1.1 `1ede19d`/`974af3b`；R1.2 `149069f`/`f2b2398`；台账修正 `5ff78bc`/`ef6874a` | `test_d_alpha_dependency_boundary.py`(26) | F-5a 各轮验收对照与 Raw 留证台账 | 已通过（隔离） |
| F-5b 绕过路径测试 | 不经入口触达适配器写/删/替换的运行时旁路负向四查；伪造授权绑定拒绝事件非空并核对 action/target/grant_id/reason；原始真实授权未消费未翻转 | 对照 `87d0596`/`ce68401`；R1 `5e9d024`/`3e318d9` | `test_g0_d5_10_write_bypass_four_check.py`(5) | F-5b 各轮 Raw 留证台账 | 已通过（隔离） |
| F-5c 适配器拒绝测试 | 入口/适配器两层：无许可、要素不符、失效、复用/并发、伪造或不匹配凭证 fail-closed 拒绝；已装配适配器 None 凭证 / 伪造票据直调拒绝；目标状态不变、无成功记录 | 对照 `d4c801c`/`c205713`；R1 `b4f28cb`/`b295ad9`；R2 `adcfd74`/`667f147` | `test_entry_point.py`(51)、`test_gateway.py`(9)、`test_permit.py`(13)、`test_writer_metadata.py`(21) | F-5c 验收对照、测试记录、R2 补测留证、Raw 留证台账 | 已通过（隔离） |

### 3.3 集成链与审计 8.2 收口

| 项 | 范围 | 提交 | 测试文件（用例数） | 台账 | 状态 |
| --- | --- | --- | --- | --- | --- |
| F 本地导入链 / 权限任务链 / 云端隔离链 / 集成 E2E | 本地 TXT→ZIP→文件夹→任务→库记录→列表→详情；权限任务链；云端隔离链隔离边界 | 随 F-1/F-2/F-3 系列 | `test_d7_f1_local_ingest_chain.py`(8)、`test_d7_f2_permission_task_chain.py`(11)、`test_d7_f3_cloud_isolation_chain.py`(4)、`test_d7_f_batch_integration.py`(6) | 对应批次台账 | 隔离闭环 |
| 审计 8.2 未验证项逐项覆盖 | 五项旧版未验证项逐项映射现行隔离测试落点与挂账标记；不新增用例；隔离 Mock 不代表真实后端验收 | `c69f05a`/`83e8ba0` | （收口核对，不新增测试文件） | `stage2d-impl_NCM2-F_审计8.2未验证项逐项覆盖收口核对_*.md` / `.txt` | 隔离内已逐项覆盖或明确标记 |

## 4. 矩阵 10 逐项状态裁定

状态分三档：**已通过（隔离内实测通过）** / **隔离完成·真实环境待验证** / **尚未完成或阻断**。Mock 与"源码不存在"均不计为真实环境通过。

| 矩阵 10 项 | 蓝图要求 | 状态档 | 隔离内证据 | 真实环境 / 剩余挂账 |
| --- | --- | --- | --- | --- |
| 1 端到端测试计划；8.2 未验证项逐项有测试或标记 | L250 | **已通过（隔离内）** | `test_d7_f_batch_integration.py`(6) + 本地导入/权限任务/云端隔离链；审计 8.2 收口 `c69f05a` 五项逐项覆盖或标记 | 真实环境 E2E 未验，随 UV-2/3/4 挂账 |
| 2a 云端沙箱连通（只读优先） | L251 | **隔离完成·真实环境待验证** | E1 对账 27 例 + R1–R4 装配/只读/凭据协议/回环 40 例（合计 67 例，与 §3.1 五个测试文件一致）；端点均为 `*.example.test` / 注入 mock transport | 真实远端连通与往返核验挂 UV-2 |
| 2b 并发 / 幂等 | L251 | **隔离完成·真实环境待验证** | `test_d7_f4_concurrency_idempotency.py`(3)：单行幂等重排、同授权并发原子消费、终态不重放 | 跨进程 / 跨机器线性化挂 OI-4 / UV-7 |
| 2c 备份损坏可恢复性 | L251 | **隔离完成·真实环境待验证** | `test_d7_f5_backup_restore_rollback.py`(83)：隔离 tmp_path + 隔离库故障注入与回退 | 真实介质（坏道/坏块/文件系统错误/库锁/断电强杀）端到端恢复挂 UV-5 / OI-6b |
| 3 后台九类入口行为核查 | L252 | **部分已核查；部分尚未完成** | 已核查：启动恢复 reconcile、取消 request_cancel、人工重排 requeue_for_review、待核验清单、失败/终态不重放（`test_b2_task_action.py`、`test_d7_f2_delete_record_action.py`、f4 终态不重放） | 定时周期、自动重试、监控目录、拆分子任务、手动重跑编排源码无命中，尚未完成，挂 UV-6 |
| 4a 备份、可回退、发布单元登记 | L253 | **已通过（隔离内，F-4a 关闭）** | `test_d7_f5_backup_restore_rollback.py`(83)；R1–R7 路径安全收口，R7 复核通过 | 真实发布介质登记与回滚随 UV-5 / 部署专题挂账 |
| 4b 验收报告（可追溯汇总） | L253 / L256 | **本报告交付** | 本报告 §3 索引、§4 裁定、§5 挂账、§6 版本边界 | 正式发布验收报告需待环境挂账解除后另出 |
| 4c 版本标记 / 程序文件回滚 / 旧版共存 | L253 | **尚未完成·阻断** | 无程序发布标记体系、无程序文件回滚、无旧版共存实现 | 挂 UV-10 / 挂账①（生产可信权威来源）+ 部署专题前置未解除 |
| 5 安全三类测试补齐（与 04 交叉）；基础层全绿 | L254 | **已通过（隔离内）** | 5a `test_d_alpha_dependency_boundary.py`(26)；5b `test_g0_d5_10_write_bypass_four_check.py`(5)；5c `test_entry_point.py`(51)+`test_gateway.py`(9)+`test_permit.py`(13)+`test_writer_metadata.py`(21)；本轮定向复测 659/0 全绿（§1.1） | 无新增挂账 |

## 5. 环境挂账项逐项保留（不销账，不在本报告内视为通过）

| 编号 | 未完成项 | 当前隔离内证据 | 缺失证据 | 解除依赖 / 准入条件 |
| --- | --- | --- | --- | --- |
| UV-2 | 云端连通、上传-回读-核验-补缺真实远端沙箱 | E2 隔离 Mock 演练 | 真实远端连通与往返核验 | 真实后端接入、真实凭据、远端沙箱开放 |
| UV-3 | 删除工作流真实远端演练（移入→恢复→彻底删除、补偿、留痕） | E3 隔离 Mock 演练 | 真实远端删除与补偿 | 同 UV-2 |
| UV-4 | 凭据 Vault 加密存取 / 锁定解锁 / 迁移真实演练 | E4 隔离 Mock 演练 | 真实凭据库与加密后端 | 同 UV-2 |
| UV-5 / OI-6b | 真实备份损坏可恢复性、真实磁盘损坏 / 库锁定中断端到端演练 | 隔离内故障注入验证失败关闭路径；保护副本保留与回退有隔离证据 | 真实介质下端到端可恢复证据 | 部署 / 恢复专题批准入；真实环境演练 |
| UV-1 / OI-5 | 真实历史 Schema 列 / 约束 / 索引与现行逐列一致；正式库只读读取与迁移 | 隔离现行 SQLite 库 | 真实旧库 DDL / 快照对照 | 取得真实旧库样本 |
| OI-4 / UV-7 | 跨进程 / 跨机器分布式调度并发与线性化 | 进程内队列 / 会话串行验证 | 跨进程竞争与线性化证据 | 跨进程可信分发（UV-7B 专题）落地后补测 |
| UV-8 | FTS 搜索、百万级数据分页 / 排序 / 统计 / 配对 / 合并事务性能 | 隔离少量虚构资料 | 大库压测数据与耗时 | 大库样本 + 性能专题 |
| UV-6 | 后台九类入口行为（定时检查 / 失败重试 / 续跑 / 监控目录 / 拆分子任务 / 手动重跑等） | 已暴露入口已核查（见 §4 项 3） | 后台入口行为核查清单与自动编排实现 | 后台入口实现 + 行为清单 |
| UV-10 / 挂账① | 生产可信链端到端（真实 HOME/OFFICE 模式来源）验收 | 隔离上下文；生产路径 fail-closed | 生产统一上下文提供者接线证据 | 生产上下文提供者开放并通过 D5 授权链复核 |
| D-WIN 1C-R1 | Windows junction / reparse point 实机防护；装配门禁时序与 Linux SS 兜底一致性 | Linux symlink 隔离测试（不可替代 Windows 结论） | Windows 实机 junction / 重解析点行为证据 | Windows 实机环境准入；旧版 crypto 密文兼容另挂账 |
| 格式安全 | RAR / 7z / EPUB / MOBI / PDF / AZW | 未通过安全验证 | 各格式解析安全验证 | 各格式安全验证通过前继续 unsupported |

## 6. F-4c 状态与版本号边界（明确，不得越界）

- **F-4c 尚未完成，处于阻断状态**：程序版本标记体系、程序文件版本回滚、旧版共存可用均未实现，本报告不虚构上述能力。
- **数据库 Schema 版本号 ≠ 程序发布版本体系**：`src/ncm2/db/database.py` 中 `SCHEMA_VERSION = "19"` 仅为数据库结构 / 迁移版本（当前值含 S3-R1 B-2 新增 `zip_password_entries` 密码库表的 `create_all` 建表标识），用于库内结构一致性判断，**不是**程序发布版本号、构建版本或发布标记；不得把该 Schema 版本号冒充程序发布版本体系，也不得据此宣称具备程序文件回滚或旧版共存能力。
- 4a 边界内可安全回滚的是**数据快照**（DB 一致性快照 + Library 正文 + 版本/结构标识记录）；程序文件版本由 Git / 发布管理承担，不属 4a/4b 范围。

## 7. 可追溯关系说明

- 本报告每条结论可经 §3 索引回溯到：固定基线 SHA → 功能 / 留证提交 SHA → 测试文件（用例数）→ `docs/` 对应验收台账。
- 测试读数以 §1 / §1.1 本轮定向 + 相邻复测为准；历史全量读数仅作对照（见 §1），各批次定向 / 回归读数见对应台账记录，本报告不另造读数。
- 报告自身的固定 SHA、Raw 指纹（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）见配套 Raw 留证台账。

## 8. 本轮边界与未决项

- 仅修改 `docs/`；`src/`、`tests/` 零改动；未连接真实云端，未操作正式数据库或正式资料。
- 未启动 F-4c；未进入 G 类最终销账；未重开 F-4a / F-5a / F-5b / F-5c / E1–E4 / F-1 / F-2。
- 缤纷云 S3 继续暂停；Cloudreve / WebDAV 继续冻结；UV-10 生产可信链未解除前，生产写继续 fail-closed。
- 待 ChatGPT 独立复核；复核通过前不宣布 F 阶段或 NCM2.0 验收通过。
