# NCM2.0 F-4a R7 验收矩阵与剩余项盘点（只读）

> 本轮性质：**回到 F-4a 原定验收矩阵，只整理尚未完成的验收项、已具备证据、缺失证据及其依赖；不重开 R1–R6 已通过的静态路径问题，不施工、不改 `src/ncm2`、不改 `tests/`、不新增用例。**
> 复核状态：R6 manifest 清单自身路径安全已经 ChatGPT 第七轮独立源码复核通过；R1–R6 路径安全成果保留。本矩阵不自行宣布 4a 销账、不宣布 F 阶段或 NCM2.0 验收通过，后续结论以 ChatGPT 独立复核为准。
> 基线 HEAD = `origin/main` = `86fc344625009592d84e5cac5f830cb253894639`（R6 留证提交），本地与远端平齐。

## 0. 范围与安全边界（本轮遵守）

- 不重开 R1–R6 已通过的静态路径问题；不在本轮扩大 manifest 路径修复范围。
- Windows junction/reparse point 继续独立挂账，不用 Linux symlink 测试代替。
- 真实后端、真实数据写删迁移继续禁止；不连真实 Cloudreve/WebDAV/S3，不用真实凭据。
- 不触碰缤纷 S3 既有对象，不启用缤纷 S3；小蓝维持隔离。
- 不提前生成 4b 收尾验收报告；不提前开展 4c 程序版本标记及程序文件回滚。
- 只整理 F-4a 当前剩余验收项，不擅自扩大到 4b / 4c / 其他子项。

## 1. F-4a 原定验收项状态矩阵

口径：**隔离证据已有** = Linux 隔离（独立 SQLite + tmp_path 虚构资料 + 隔离审计）实测通过，证据位置见 §2 与附录 A；**环境阻断未测** = 隔离内不可验证，需真实环境 / 专题准入；**范围外** = 不属 4a，本轮不启动。

| # | 原定验收项（F5 隔离快照备份 / 发布登记 / 数据回滚） | 现状 | 状态 | 缺失证据 / 依赖 |
|---|---|---|---|---|
| ① | 备份清单、自哈希、逐文件哈希与回读校验 | 清单模型 + 自哈希规范化 JSON SHA-256 + 条目 rel/size/sha256 暂存全量回读，通过后原子提交；篡改 / 缺文件 / 哈希不符 / 穿越拒绝 | 隔离证据已有（静态路径维度 R1–R6 已收口） | 真实磁盘损坏 / 坏道 / 文件系统错误下哈希校验有效性（UV-5 / OI-6b） |
| ② | DB 与 Library 快照一致性及边界 | SQLite backup API 合并 WAL + checkpoint；book_files ↔ 正文 rel/sha256/size 双向配对核对；孤儿正文扫描；软件/完整单元 data_scope 区分 | 隔离证据已有 | 百万级 / 大库扫描与配对开销（UV-8）；跨进程 / 跨机器并发一致性（OI-4 / UV-7）；真实历史 Schema 列/约束/索引一致性（UV-1 / OI-5） |
| ③ | 备份前审计门禁与失败处理 | audit=None / 意图未持久化 / 登记异常 / STARTED 未持久化 / 结果事件未持久化 / 闭环 PENDING_REPAIR·MISSING 均在副作用前 fail-closed；成功 recorded + EXEC_SUCCESS，失败 failed + EXEC_FAILURE，意图关联事件 | 隔离证据已有 | 生产可信上下文（真实 HOME/OFFICE 模式来源）未接通（挂账① / UV-10）；审计 journal 真实磁盘持久化与跨进程可靠性属 G1 / 部署专题 |
| ④ | 恢复前校验、保护副本、分阶段受控切换 | 暂存展开校验 → 保护副本 + 切换前摘要 → STARTED → 分阶段切换（none / db_replaced / lib_replaced）→ reopen 核对；DB 替换前失败重开当前库；切换后失败从保护副本回退 | 隔离证据已有（路径维度 R1–R6 已收口） | 真实磁盘损坏、库文件被锁、断电 / 进程强杀中断端到端可恢复性（OI-6b / UV-5）；故障现为 monkeypatch 注入 |
| ⑤ | 中断 / 回滚失败时保护副本保留 | 回退采用复制不移动；任一回退步骤失败保护目录保留完整 DB + Library；保护副本仅在 success / rollback_ok / recovered 且校验通过后清理；DB 可独立打开 | 隔离证据已有 | 保护副本自身在真实磁盘损坏 / 跨卷故障下可用性；跨盘 / 异地保护副本（部署 / 恢复专题，UV-5） |
| ⑥ | 发布单元登记、失败留痕、回滚目标身份与完整性 | register_release 审计门禁前置、STARTED 前不复制文件、失败清理半成品骨架；mark_release_failed 仅留痕；rollback_release 目标存在性 / 清单损坏 / 哈希不符 / schema 不兼容 fail-closed；清单身份与目录名核对 | 隔离证据已有（路径维度 R1–R6 已收口） | 真实发布介质（安装包 / 版本仓库 / CDN）登记与回滚；版本号仅作清单记录字段，不构成程序发布标记体系（见 4c） |
| ⑦ | 软件单元回滚不得覆盖用户 Library 正文 | 软件独立回滚只合并软件状态白名单表；用户资料表、授权 / 审计 / 任务记录表保留当前；新增元数据 / 更新正文 / 已删正文不被回退；孤儿正文 fail-closed | 隔离证据已有 | 未来新增软件运行状态表需显式加入白名单（维护点，非缺陷）；跨大库合并事务耗时与锁竞争（UV-8） |
| ⑧ | 明确数据快照回滚 ≠ 程序文件回滚 | 模块边界声明：回滚只作用于本地 DB 数据与 Library 正文；不存在程序文件替换 / 降级 / 恢复；单元类型常量与 restore_body 区分 | 边界已厘清（隔离内无程序回滚用例，符合边界） | 程序版本标记体系、程序文件回滚、旧版共存可用（4c，范围外） |

## 2. R1–R6 静态路径安全成果（第七轮复核已通过，不重开）

| 轮次 | 收口内容 | 功能提交 | 留证提交 |
|---|---|---|---|
| R1 | 外部标识路径边界：五入口目录根约束、清单身份一致性、失败清理根内兜底；补定向用例 | `52f7cb272b5bf527ccdd0a1d29c8041b49f0cb54` | `cf5945b7059a87c7eb59ecd1bac71fbad39ec1ba` |
| R2 | Backup / Releases 根目录自身归属复核；外部 ID 单组件校验（拒绝分隔符 / 穿越段 / 盘符 UNC / 点名 / NUL） | `e738a3df1770dbc3247bd31dc00b1d8a92866711` | `1bf81fef67dc9f152c99080b5acad80e74ece7e4` |
| R3 | Backup 根目录运行时边界：审计 / 暂存 / 目录读写 / 删除前复核根归属；统一安全路径解析 | `9825071ac7f046be16858a2615109b0e20660a8a` | `40b32e0b61650a9316c76bfa906b49fe892b258d` |
| R4 | list_backups 子目录 symlink 拒绝、安全路径解析、目录 / 清单身份核对、只读跳过 | `8e9fee341e9928ddd334a550d11e3790032fc2d9` | `bd2e505c44bc6fd179280d0496c24cf48c93569d` |
| R5 | 条目 / DB 父目录与中间层组件逐级 symlink 与逃逸校验；list_backups 身份核对先于正文 / DB 校验 | `3cb0701ea6a30e74f2f67fc5c3487ff6b44bd286` | `6b20ac00366af93c5495a4fda0b86e114a8a4ded` |
| R6 | manifest.json 自身复用统一安全清单读取入口 `_read_manifest_safe`；`_parse_manifest_raw` / `_read_manifest_raw` 不再绕过 | `cc7d8b12b7723f7767702710c1f77fdf837675b9` | `86fc344625009592d84e5cac5f830cb253894639` |

## 3. 剩余未完成验收项与依赖（不销账，按编号沿用挂账）

| 编号 | 未完成项 | 当前隔离内证据 | 缺失证据 | 解除依赖 / 准入条件 |
|---|---|---|---|---|
| UV-5 / OI-6b | 真实备份损坏可恢复性、真实磁盘损坏 / 库锁定中断端到端演练 | 隔离内故障注入验证失败关闭路径；保护副本保留与回退有隔离证据 | 真实介质（坏道 / 坏块 / 文件系统错误 / 库锁 / 断电强杀）下的端到端可恢复证据 | 部署 / 恢复专题批准入；真实环境演练 |
| UV-2 | 云端连通、上传-回读-核验-补缺真实远端沙箱 | E2 隔离 Mock 演练 | 真实远端连通与往返核验 | 真实后端接入、真实凭据、远端沙箱开放 |
| UV-3 | 删除工作流真实远端演练（移入→恢复→彻底删除、补偿、留痕） | E3 隔离 Mock 演练 | 真实远端删除与补偿 | 同上 |
| UV-4 | 凭据 Vault 加密存取 / 锁定解锁 / 迁移真实演练 | E4 隔离 Mock 演练 | 真实凭据库与加密后端 | 同上 |
| UV-1 / OI-5 | 真实历史 Schema 列 / 约束 / 索引与现行逐列一致；正式库只读读取与迁移 | 隔离现行 SQLite 库 | 真实旧库 DDL / 快照对照 | 取得真实旧库样本 |
| OI-4 / UV-7 | 跨进程 / 跨机器分布式调度并发与线性化 | 进程内队列 / 会话串行验证 | 跨进程竞争与线性化证据 | 跨进程可信分发（UV-7B 专题）落地后补测 |
| UV-8 | FTS 搜索、百万级数据分页 / 排序 / 统计 / 配对 / 合并事务性能 | 隔离少量虚构资料 | 大库压测数据与耗时 | 大库样本 + 性能专题 |
| UV-6 | 后台九类入口行为（定时检查 / 失败重试 / 续跑 / 监控目录 / 拆分子任务 / 手动重跑等） | 无 | 后台入口行为核查 | 后台入口实现 + 行为清单 |
| UV-10 / 挂账① | 生产可信链端到端（真实 HOME/OFFICE 模式来源）验收 | 隔离上下文；生产路径 fail-closed | 生产统一上下文提供者接线证据 | 生产上下文提供者开放并通过 D5 授权链复核 |
| D-WIN 1C-R1 | Windows junction / reparse point 实机防护；装配门禁时序与 Linux SS 兜底一致性 | Linux symlink 隔离测试（不可替代 Windows 结论） | Windows 实机 junction / 重解析点行为证据 | Windows 实机环境准入；旧版 crypto 密文兼容另挂账 |
| 格式安全 | RAR / 7z / EPUB / MOBI / PDF / AZW | 未通过安全验证 | 格式解析安全验证 | 各格式安全验证通过前继续 unsupported |

## 4. 明确范围外（本轮不启动、不虚构能力）

- **4b（F 收尾发布验收报告）**：可追溯汇总产物，须等隔离项全部闭环且复核通过后再汇总；本轮不提前生成。
- **4c（程序版本标记体系 / 程序文件版本回滚 / 旧版共存）**：D 阻断，挂账①/UV-10 生产可信权威来源 + 部署专题前置未解除；本轮不启动、不虚构程序回滚能力。
- 4a 边界内可安全回滚的是**数据快照**（DB 一致性快照 + Library 正文 + 版本 / 结构标识记录）；程序文件版本由 Git / 发布管理承担。

## 5. 当前测试读数（R6 基线，Linux 隔离实测）

| 范围 | 结果 |
|---|---|
| 4a 定向 f5（`tests/test_d7_f5_backup_restore_rollback.py`） | **145 passed**（34.23s），0 failed |
| 相关回归（F 段 + D6 审计，9 文件） | **201 passed, 2 skipped**（44.24s），0 failed |
| 全量（`pytest -q` 全仓） | **2530 passed, 17 skipped, 0 failed**（461.60s） |

- 17 skipped 均为平台分支 Windows-only / Linux-only 用例；Linux VM 复跑，无失败无错误。
- 隔离形态：独立 SQLite + tmp_path 虚构资料 + 隔离审计服务；断言以数据库与文件系统最终状态为准。
- 以上均为隔离 Mock / tmp_path + 符号链接探测接缝，不构成真实云端备份恢复、真实磁盘事故恢复、Windows 实机或生产回滚验收。

## 附录 A · 证据索引

### A.1 源码与测试文件（固定 HEAD `86fc344`）

| 文件（项目内相对路径） | 行数 | 说明 |
|---|---|---|
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py` | 1829 行 | `LocalSnapshotBackup`：备份 / 恢复 / 软件回滚 / 发布登记 / 回滚 / 路径与清单安全 |
| `_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py` | 2581 行 | 4a 定向隔离集成测试，83 个 `def test_`（7 处 parametrize 展开为 145 例） |

### A.2 关键方法位置（R6 后行号，以源码为准）

| 职责 | 方法 | 行号 |
|---|---|---|
| 备份编排 | `_backup` | L307 |
| 恢复编排 | `_restore_snapshot` | L446 |
| 分阶段切换 | `_switch_in_phase` | L569 |
| 发布登记 | `register_release` | L693 |
| 失败留痕 | `mark_release_failed` | L764 |
| 发布回滚 | `rollback_release` | L776 |
| 清单安全读取入口 | `_read_manifest_safe` | L952 |
| 清单完整性校验 | `_verify_manifest` | L994 |
| 展开校验 | `_expand_and_verify` | L1030 |
| 保护副本 | `_make_protect_copy` | L1054 |
| 软件回滚核对 | `_check_software_rollback` | L1131 |
| 配对核对 | `_verify_pairing` | L1224 |
| 保护副本回退 | `_rollback_from_protect` | L1449 |
| 单组件 ID 校验 | `_safe_id` | L1559 |
| 条目逐级路径安全 | `_safe_entry_path` | L1582 |
| 根目录归属复核 | `_ensure_root_within_paths_root` | L1607 |
| 根内安全路径解析 | `_resolve_within` | L1621 |
| 清单身份核对 | `_verify_unit_identity` | L1650 |
| 审计前置 / begin / STARTED / 闭环 | `_require_audit` / `_begin_audit` / `_mark_started` / `_complete_audit` | L1671 / L1689 / L1706 / L1714 |

### A.3 各轮台账（docs/，相对前缀 `_tmp-ncm2-stage2d/ncm2/`）

- R1：`stage2d-impl_NCM2-F-4a-R1_外部标识路径边界收口_{交付说明,测试记录,Raw指纹核验记录}.md/.txt`
- R2：`stage2d-impl_NCM2-F-4a-R2_根目录归属与单组件ID边界收口_*`
- R3：`stage2d-impl_NCM2-F-4a-R3_Backup根目录运行时边界收口_*`
- R4：`stage2d-impl_NCM2-F-4a-R4_list_backups子目录边界与身份校验_*`
- R5：`stage2d-impl_NCM2-F-4a-R5_清单条目中间目录逐级路径边界_*`
- R6：`stage2d-impl_NCM2-F-4a-R6_manifest清单自身路径安全_*`
- 原始复核映射：`stage2d-impl_NCM2-F-4a_F5隔离快照备份回滚与发布登记_独立复核材料.md`

### A.4 环境区分（如实挂账）

- **Linux 隔离**：本轮读数见 §5；符号链接用例在本 VM 真实创建，未 SKIP。
- **Windows 实机**：未运行；junction / 重解析点、D-WIN 1C-R1 继续独立挂账；不以 Linux 结果混报。
- **真实后端**：未执行；未连真实 Cloudreve/WebDAV/S3，未用真实凭据，未做真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账修复 / 清理。

## 6. 待复核声明

- 本矩阵为只读盘点与证据索引，不替代 ChatGPT 独立源码复核；R1–R6 静态路径安全已通过第七轮复核，4a 主体隔离能力在 Linux 隔离下证据已具备。
- 复核通过前不宣布 4a 销账、不宣布 F 阶段或 NCM2.0 验收通过；剩余环境阻断项与范围外项按 §3 / §4 挂账保留，不在本轮扩大范围。
