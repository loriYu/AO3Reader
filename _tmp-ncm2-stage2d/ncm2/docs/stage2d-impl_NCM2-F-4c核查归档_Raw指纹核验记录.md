# NCM2.0 F-4c 核查结果归档 · Raw 指纹核验留证记录

> 性质：独立留证（第二次提交）。本记录自身 Git blob 不回填核验；归档文档以功能提交 SHA 下 Raw 为准。
> 功能（状态文档）提交：`d999f07445842be7101c9166a8464b156cae3914`
> 基线 HEAD（对齐前）：`18a32d3be9eac537952a26569ff419aaa1684bba`；功能提交后 HEAD = origin/main = `d999f07445842be7101c9166a8464b156cae3914`。
> 上游依据：F-4c 前置阻断核查台账功能提交 `f4fefdb3f157d11a24d0dd4b03efea185bb177bf`、留证提交 `18a32d3be9eac537952a26569ff419aaa1684bba`（已通过独立内容复核）。
> 环境：Linux VM；Python 3.12.11；pytest 9.2.0；QT_QPA_PLATFORM=offscreen；未连真实后端、未用真实凭据。
> 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git ls-tree` blob 及本地磁盘文件逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 物理行数 / SHA256 / Git blob SHA）；请求带 `Cache-Control: no-cache`。物理行数按字节内换行计数。Git blob SHA = `sha1("blob <size>\0" + body)`。

## 1. 归档文档指纹（功能提交 d999f07）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | 字节 | 物理行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-主线状态对齐_当前施工总表与未完成事项分类.md` | 200 | 18190 | 18190 | 125 | `5e5d72b2611d8937582ebdb72fecacb6e74453d948361932c384e69a5db02341` | `48df697d76984a24d5fc288103d12a57f48e9d9b` | OK（逐字节一致） |
| `_tmp-ncm2-stage2d/ncm2/docs/audit-history/05_挂账与未决事项登记.md` | 200 | 16397 | 16397 | 123 | `a29875a63e817860b4e1babc7263fda26819b652876a6c5431066f13a587c98d` | `4801e499769947c3fbcc77c5d717f8baa7c01a4c` | OK（逐字节一致） |
| `_tmp-ncm2-stage2d/ncm2/docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 63427 | 63427 | 275 | `2e048209943b1cd5e2647bb4dd460045c712e6ed7653eb0f9c4f49b6272922fc` | `7a7068e3b3f885cb9c81c94544258a756d33b4a9` | OK（逐字节一致） |

Raw URL：
- `https://raw.githubusercontent.com/loriYu/AO3Reader/d999f07445842be7101c9166a8464b156cae3914/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-主线状态对齐_当前施工总表与未完成事项分类.md`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/d999f07445842be7101c9166a8464b156cae3914/_tmp-ncm2-stage2d/ncm2/docs/audit-history/05_挂账与未决事项登记.md`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/d999f07445842be7101c9166a8464b156cae3914/_tmp-ncm2-stage2d/ncm2/docs/NCM2.0_第二阶段专题覆盖矩阵.md`

## 2. 归档内容索引（详见各文档正文）

- **核查台账状态**：F-4c 前置阻断核查台账只读盘点 **PASS/CLOSED**；该 CLOSED **仅指盘点任务完成**，被核查对象 F-4c、UV-10、部署专题三者仍为 BLOCKED（D）。
- **UV-10 生产可信链 — BLOCKED**：已具备（隔离内真实门禁/消费层）与缺失（独立权威承载 R1、身份证据 R2、完整性锚定 R3、外部有效期/撤销/冲突 R4 部分、外部 ModeSource 后端、来源探活）分别登记；解除条件五项与待证据见 05 §7.1、核查台账 §1.4。
- **部署专题 — BLOCKED**：已具备（数据快照备份/恢复/回退、双版本字段分离、隔离试用 spec、四档边界成文）与缺失（程序产物版本体系、程序文件备份/回滚、旧版共存/切换/回退、DB 版本化迁移 downgrade、产品级安装升级回滚、Windows 干净安装实测）分别登记；解除条件五项与待证据见 05 §7.2、核查台账 §2.5。
- **F-4c — BLOCKED（D）**：两条阻断线并列、不互相前置、不合并；解除后方进入 F-4c 准入评审。
- 边界：`SCHEMA_VERSION="18"` ≠ 程序版本号；数据快照回滚 ≠ 程序文件回滚；事务回滚 ≠ 迁移回滚。

## 3. 自测读数（豆包隔离环境，非 ChatGPT 独立验证）

| 测试范围 | 命令 | 结果 | 退出码 |
| --- | --- | --- | --- |
| 全量隔离套件（基线沿用，本轮零代码改动） | `QT_QPA_PLATFORM=offscreen python3 -m pytest -q` | 2584 passed / 17 skipped / 0 failed | 0 |

- 本轮未改 `src/ncm2/`、未改 `tests/`，未新跑全量；上述读数为基线 `18a32d3` 已复跑结果，HEAD 相对基线仅多文档提交、代码零改动下沿用。
- 17 skipped 为既有 Windows-only / Linux-only 平台分支，非本轮新增。

## 4. 改动范围与工作区证明

- 功能提交暂存清单：三份文档（主线总表、05 挂账、专题矩阵）；无源码、无测试、无配置改动。
- `git diff --cached --stat` 三份合计 44 insertions / 11 deletions；`src`、`tests` 暂存 diff 为空。
- 提交后 `git rev-parse HEAD` = `git rev-parse origin/main` = `d999f07445842be7101c9166a8464b156cae3914`，本地与远端平齐。
- 工作未跟踪项仅为既有产物：`__pycache__/`、`dev/`、`logs/`、两份 UV-7A/7B 待独立复核 md；无已跟踪文件被修改。

## 5. 口径与边界声明

- 蓝图 A→B→C→D→E1→E2→E3→E4→F 顺序不变；F-4a、F-5a、F-5b、F-5c、F-4b、UV-6 A1/A2 及其他已通过批次不重开。
- 本轮未实现 UV-10、未设计或接入真实授权后端、未做程序打包/安装/回滚、未启动 F-4c、未进入 G。
- 未连真实 Cloudreve / WebDAV / S3，未用真实凭据，未操作正式数据库与用户资料。
- 隔离 Mock、内存提供者、本地 SQLite 单行状态均不计为生产可信来源；隔离内实测不等于生产环境验收。
- 以上为豆包隔离环境纯文档归档结论，不构成 ChatGPT 独立复核结论；复核以复核方独立读取源码/Raw 与复跑结果为准。
