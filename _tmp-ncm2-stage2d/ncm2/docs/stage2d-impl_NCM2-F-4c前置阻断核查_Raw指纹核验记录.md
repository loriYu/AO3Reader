# NCM2.0 F-4c 前置阻断核查 · Raw 指纹核验留证记录

> 性质：独立留证（第二次提交）。本记录自身 Git blob 不回填核验；核查台账以功能提交 SHA 下 Raw 为准。
> 功能（状态文档）提交：`f4fefdb3f157d11a24d0dd4b03efea185bb177bf`
> 基线 HEAD（对齐前）：`d109b2ef311721969343271fbfbf24580cbf55e7`；功能提交后 HEAD = origin/main = `f4fefdb3f157d11a24d0dd4b03efea185bb177bf`。
> 环境：Linux VM；Python 3.12.11；pytest 9.2.0；QT_QPA_PLATFORM=offscreen；未连真实后端、未用真实凭据。
> 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git ls-tree` blob 及本地磁盘文件逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 物理行数 / SHA256 / Git blob SHA）；请求带 `Cache-Control: no-cache`。物理行数按字节内换行计数。Git blob SHA = `sha1("blob <size>\0" + body)`。

## 1. 核查台账指纹（功能提交 f4fefdb）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | 字节 | 物理行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-4c前置阻断核查_UV10与部署专题.md` | 200 | 19953 | 19953 | 206 | `622757fa3299233f501185354725dd80972861990cbace36239789873b9698b0` | `f2204b0e1620945e014ed6c484cc5188dbb46a32` | OK（逐字节一致） |

Raw URL：
- `https://raw.githubusercontent.com/loriYu/AO3Reader/f4fefdb3f157d11a24d0dd4b03efea185bb177bf/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-4c%E5%89%8D%E7%BD%AE%E9%98%BB%E6%96%AD%E6%A0%B8%E6%9F%A5_UV10%E4%B8%8E%E9%83%A8%E7%BD%B2%E4%B8%93%E9%A2%98.md`

## 2. 核查结论索引（详见台账正文）

- **UV-10**：已具备（隔离内真实门禁/消费层：状态严格校验、版本栅栏、闸门保守拒、入口二次核验、任务授权只取快照、拒绝审计、装配 fail-closed、调用方不可覆盖）；缺失（独立权威存储、身份证据、完整性锚定、外部有效期/撤销/冲突、外部 ModeSource 后端、来源探活）；待证据（准生产/生产端到端、四时点重验、七类失效场景负向用例）。
- **部署专题**：已具备（数据快照备份/恢复/受控切换/保护副本回退、数据快照单元登记与回滚、双版本字段分离记录、隔离试用 spec、四档边界成文）；缺失（程序产物版本体系、程序文件备份/回滚、旧版共存/切换/回退、DB 版本化迁移与 downgrade、产品级安装/升级/回滚、Windows 干净安装实测）；待证据（真实介质损坏恢复 UV-5、产品级取证、正式库迁移回滚演练）。
- **F-4c 裁定**：继续阻断（D），不满足准入；最小缺口与对应证据见台账 §4.3。
- 边界：`SCHEMA_VERSION="18"` ≠ 程序版本号；数据快照回滚 ≠ 程序文件回滚；事务回滚 ≠ 迁移回滚。

## 3. 自测读数（豆包隔离环境，非 ChatGPT 独立验证）

| 测试范围 | 命令 | 结果 | 退出码 |
| --- | --- | --- | --- |
| 全量隔离套件（基线沿用，本轮零代码改动） | `QT_QPA_PLATFORM=offscreen python3 -m pytest -q` | 2584 passed / 17 skipped / 0 failed | 0 |

- 本轮未改 `src/ncm2/`、未改 `tests/`，未新跑全量；上述读数为基线 `d109b2e` 已复跑结果，HEAD 未变化、代码零改动下沿用。
- 17 skipped 为既有 Windows-only / Linux-only 平台分支，非本轮新增。

## 4. 改动范围与工作区证明

- 功能提交暂存清单：仅台账一个新文件（206 行插入）；无源码、无测试、无配置改动。
- `git diff --stat HEAD -- src tests`（完整路径前缀 `_tmp-ncm2-stage2d/ncm2/`）为空，确认 src/tests 零改动。
- 提交后 `git rev-parse HEAD` = `git rev-parse origin/main` = `f4fefdb3f157d11a24d0dd4b03efea185bb177bf`，本地与远端平齐。
- 工作区未跟踪项仅为既有产物：`__pycache__/`、`dev/`、`logs/`、两份 UV-7A/7B 待独立复核 md；无已跟踪文件被修改。

## 5. 口径与边界声明

- 本轮为只读盘点，未启动 F-4c；未进入 G；未重开 F-4a、F-5a、F-5b、F-5c、F-4b、UV-6 A1/A2 及其他已通过批次。
- 未连真实 Cloudreve / WebDAV / S3，未用真实凭据，未操作正式数据库与用户资料，未做正式发布/安装/回滚操作。
- 隔离 Mock、内存提供者、本地 SQLite 单行状态均不计为生产可信来源；隔离内实测不等于生产环境验收。
- 以上为豆包隔离环境只读盘点结论，不构成 ChatGPT 独立复核结论；准入与否以复核方独立读取源码/Raw 与复跑结果为准。
