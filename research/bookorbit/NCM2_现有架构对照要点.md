# NCM 2.0 现有架构对照要点（BookOrbit 调研配套材料）

> 本文件是《NCM2.0_BookOrbit专项调研报告.md》的对照附件，只做“把调研结论落到 NCM 2.0 现有模块”的索引，不重复报告正文论证。
> NCM 侧代码位置均为本仓库 `_tmp-ncm2-stage2d/ncm2`（隔离库原型），本批**只读引用，未修改**。

## 1. NCM 2.0 现状基线（对照用）

| 能力 | NCM 2.0 现有落点 | 成熟度 | 与 BookOrbit 的差异 |
|---|---|---|---|
| 任务状态机 | `src/ncm2/tasks/status.py`（九态：pending/queued/running/succeeded/failed/cancel_requested/cancelled/recovering/interrupted，含合法转换表与“终态不可重入”） | 已实现 | BookOrbit 是“各类型自定状态 + 前端聚合”，无统一状态机 |
| 任务持久化 | `tasks/models.py`（`tasks` / `task_events` / `task_logs` / `task_results`） | 已实现 | BookOrbit 无统一 jobs 表，恢复能力因类型而异 |
| 可靠审计 | `security/audit_service.py`（审计不可用即阻断） | 已实现 | BookOrbit 审计为 best-effort，队列满直接丢弃 |
| 单次许可 | `security/permit.py`（ONCE / max_uses=1、字段不可变、HMAC 完整性凭证、消费即失效） | 已实现 | BookOrbit 无许可概念，HTTP 请求直接执行 |
| 统一执行入口 | `security/entry_point.py`（副作用前复核模式/权限/授权/身份/前置条件） | 已实现 | BookOrbit 无对应边界 |
| 待整理 | `library/pending_service.py`（`needs_confirm`、候选决议、不自动合并/覆盖/定版） | 已实现（原型） | BookOrbit Dock 有行级停放原因与闸门顺序，NCM 靠推导 |
| 判重 | `library/ingest/dedupe.py`（SHA256 命中→duplicate；题名+作者→candidate） | 已实现 | 缺“强键”中间档与索引化模糊匹配 |
| 版本 | `library/ingest/versioning.py`（`book_versions`，`book_id+sha256+size` 唯一、仅一条 current、旧版置 historical、不确定记 uncertain） | 已实现 | BookOrbit 无内容版本历史，只有写回哈希历史 |
| 归档导入 | `library/ingest/archive/`（ZIP 解压有、RAR 占位） | 部分实现 | BookOrbit 只支持 cbz/cbr/cb7 单书压缩包，无 TXT/ZIP/RAR 批量导入 |
| 数据表 | `library/orm.py`（`books` / `book_files` / `book_versions` / `candidates` / `book_distinct_pairs` / `book_archive_entries` / `tasks` 等） | 已实现（子集） | BookOrbit `books`+`book_files` 无独立 work/edition 实体 |

## 2. 兼容性矩阵（对照任务书 12 项）

| # | NCM 2.0 要求 | BookOrbit | 判断 |
|---|---|---|---|
| 1 | 本地优先，默认不自动上传 | 本地库目录 + 无云端上传 | 兼容（思想一致），但不可引入服务端架构 |
| 2 | 云端统一小蓝，暂不启用缤纷云 | 无云端层 | 无对应，不冲突 |
| 3 | 高风险操作必须授权 | 有权限、无逐次授权 | 不兼容，须两层闸门改造 |
| 4 | 危险操作可靠审计，不可用继续阻断 | 队列满丢审计、失败只记日志 | 不兼容，必须拒绝 |
| 5 | ONCE / max_uses=1 | 无单次许可；API Key 为长寿命 | 不兼容 |
| 6 | ProtectedOperationEntry 必须执行 | 无统一执行入口 | 不兼容 |
| 7 | 迁移保留 SHA256/位置/状态/云端关联/任务/配置 | 只迁叠加数据，不建书目、不迁哈希 | 仅骨架可用 |
| 8 | TXT/文件夹/ZIP/RAR 导入 | 17 种电子书/音频格式，无 TXT、无通用 ZIP/RAR | 能力缺口，不可依赖 |
| 9 | 不用封面墙/阅读统计作核心界面 | 封面墙 + 阅读目标/连续天数/洞察 | 不兼容（形态相反） |
| 10 | 文字列表/信息表格为主 | 有查询/条件集合/批量接口，主界面为封面网格 | 部分兼容，只借数据层 |
| 11 | 保留隐私保护原则 | 隐私=可见性（Demo/内容过滤） | 需改造，隐私只改呈现 |
| 12 | HOME/OFFICE 双模式 | 无模式概念 | 不兼容 |

## 3. 建议索引（A/B/C/D，详见报告 §7）

| 级别 | 编号 | 建议 | NCM 落点 |
|---|---|---|---|
| A | A1 | 停放原因码 + 详情（8 值枚举、可筛选、可批量恢复） | `pending_service.py` + `candidates` 增字段；`ui/pages/pending_page.py` |
| A | A2 | 入库前预检顺序固定（目标→库接受→重复→权限→路径冲突） | Pending 确认前的校验链 + 预览清单 |
| A | A3 | 合并/退役引用重映射规则表 + 守卫测试 | `book_files` / `book_versions` / `candidates` / `book_archive_entries` / `tasks` 的合并流程 |
| A | A4 | 字段挑选规则（锁定不覆盖、目标非空优先、空值才补、携带列成组搬） | 候选决议 / 版本定版 / 合并 |
| A | A5 | 判重三层键 + “仅强键可自动判定” | `ingest/dedupe.py` 增强键档（书名+作者+完结+章节数+字节数） |
| A | A6 | Smart Scopes 式持久化条件集合（查询时求值 + 白名单校验） | 资料列表/表格视图的保存视图 |
| A | A7 | 迁移计划工件（快照哈希+配置哈希+计划哈希+干跑+unresolved 人工决议+阶段幂等+失败续跑） | NCM 1.0→2.0 迁移 |
| A | A8 | 写回原子替换 + 指纹回写 + 哈希历史 | 清洗替换正本 / 元数据写回 |
| B | B1–B9 | 自定义字段、字段锁定、按字段族批量、持久化暂停、未完成上限、Jobs 视图语义、忽略目录、API Key 模型、库级操作闸门 | 见报告 §7.2 |
| C | C1–C5 | 自动归档阈值、在线元数据 provider、Editions 轻模型、KOReader/OPDS、有声书/漫画 | 仅研究 |
| D | D1–D7 | 审计 best-effort、只迁叠加数据的迁移、HTTP 直执行、服务端 Postgres 主体、封面墙/阅读统计、长寿命 token 承担高风险、合并无外部快照 | 不采用 |

## 4. 三条最高优先差距（建议先做设计，不做开发）

1. **合并会悄悄丢引用**：NCM 尚无“`book_files` 退役/合并时各表引用怎么办”的规则表；BookOrbit 用 `BOOK_FILE_RETIRE_RULES` + 守卫测试把这件事钉死。对应 A3。
2. **重洗会覆盖人工修正**：NCM 有 `metadata_op_records` 可撤销，但缺“锁定字段永不覆盖 + 空值才补”的确定性规则。对应 A4（+ B2 字段锁）。
3. **“为什么停在待整理”不可解释**：NCM 靠推导原因，BookOrbit 用 8 值枚举 + 详情落库。对应 A1（+ A2 预检）。

## 5. 未验证摘要

- 未运行 BookOrbit 实例、未执行其测试套件（详见报告 §10.1）。
- 未核对在线元数据 provider 的字段级合并、批量编辑事务边界、scanner 重扫是否记哈希历史（报告 §10.1 第 3、5、6 条）。
- NCM 侧引用均为隔离库原型；RAR 仍为占位、`file_locations` 等完整台账尚未建（报告 §10.2）。
