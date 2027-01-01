# NCM2.0 F-4c 前置阻断解除 · 双线现状复核 R1 · Raw 指纹核验留证记录

> 性质：独立留证（第二次提交）。本记录自身 Git blob 不回填核验；功能文档以功能提交 SHA 下 Raw 为准。
> 功能（状态文档）提交：`1c994bf2ece92bd7297b53ccd22e07b47ef996af`
> 基线 HEAD（对齐前）：`2f0e98b232fa5ec5e0669c266339fad224c3c8e1`；功能提交后 HEAD = origin/main = `1c994bf2ece92bd7297b53ccd22e07b47ef996af`。
> 环境：Linux VM；Python 3.12.11；pytest 9.2.0；QT_QPA_PLATFORM=offscreen；未连真实后端、未用真实凭据。
> 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git ls-tree` blob 及本地磁盘文件逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 物理行数 / SHA256 / Git blob SHA）；请求带 `Cache-Control: no-cache`。物理行数按字节内换行计数。Git blob SHA = `sha1("blob <size>\0" + body)`。

## 1. 功能文档指纹（功能提交 1c994bf）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | 字节 | 物理行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-4c前置阻断解除_双线现状复核_R1.md` | 200 | 17272 | 17272 | 170 | `659a60f456e02a5e50005ee8513c729963eab72a625c2c6db33a84383959de2c` | `c081b581eb1b1d8da7e8fb8f46ec82727bd7e5b4` | OK（逐字节一致） |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D-WIN批次_状态台账.md` | 200 | 9677 | 9677 | 85 | `4d97f8aaa08c65a219b027fa299b7fc5aa3a4522c668023551c1690700c7e6cc` | `bb6ce1e29f18fdff770e8ea7c177335d46470533` | OK（逐字节一致） |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-主线状态对齐_当前施工总表与未完成事项分类.md` | 200 | 18561 | 18561 | 125 | `0300d183670be5c135d7912d55f6256fae12b9491d86634d4a6d387ef27dab3b` | `c443a92556286eddf7ee0b05ba89066ae865ffd3` | OK（逐字节一致） |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-全局剩余事项核对_只读盘点报告.md` | 200 | 38052 | 38052 | 273 | `ba1bd9d1c36894c6339aae670739d3c0ea6a370e585e4458abcfb1d452bff688` | `e4d4c40fb0b8f67c87f7aeb51fbda464f7734b89` | OK（逐字节一致） |

Raw URL：
- `https://raw.githubusercontent.com/loriYu/AO3Reader/1c994bf2ece92bd7297b53ccd22e07b47ef996af/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-4c%E5%89%8D%E7%BD%AE%E9%98%BB%E6%96%AD%E8%A7%A3%E9%99%A4_%E5%8F%8C%E7%BA%BF%E7%8E%B0%E7%8A%B6%E5%A4%8D%E6%A0%B8_R1.md`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/1c994bf2ece92bd7297b53ccd22e07b47ef996af/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_D-WIN%E6%89%B9%E6%AC%A1_%E7%8A%B6%E6%80%81%E5%8F%B0%E8%B4%A6.md`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/1c994bf2ece92bd7297b53ccd22e07b47ef996af/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-%E4%B8%BB%E7%BA%BF%E7%8A%B6%E6%80%81%E5%AF%B9%E9%BD%90_%E5%BD%93%E5%89%8D%E6%96%BD%E5%B7%A5%E6%80%BB%E8%A1%A8%E4%B8%8E%E6%9C%AA%E5%AE%8C%E6%88%90%E4%BA%8B%E9%A1%B9%E5%88%86%E7%B1%BB.md`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/1c994bf2ece92bd7297b53ccd22e07b47ef996af/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-%E5%85%A8%E5%B1%80%E5%89%A9%E4%BD%99%E4%BA%8B%E9%A1%B9%E6%A0%B8%E5%AF%B9_%E5%8F%AA%E8%AF%BB%E7%9B%98%E7%82%B9%E6%8A%A5%E5%91%8A.md`

## 2. 复核结论索引（详见功能报告正文）

- **UV-10**：BLOCKED。隔离内真实门禁 / 消费层已具备（状态严格校验、版本栅栏、闸门保守拒、入口二次核验、任务授权只取快照、拒绝审计、装配 fail-closed、调用方不可覆盖）；缺失独立权威承载（R1）、身份证据（R2）、完整性锚定（R3）、外部有效期 / 撤销 / 冲突（R4 部分）、外部 ModeSource 后端与探活；待证据端到端实测、四时点重验、七类失效生产负向用例。隔离内无可自主开工包，规格 §9 不写模拟实现。
- **部署专题**：BLOCKED。隔离内数据快照备份 / 恢复 / 受控切换 / 保护副本回退、单元登记与回滚、双版本字段分离、隔离试用 spec、四档边界成文；缺失程序产物版本体系、程序文件备份与回滚、旧版共存 / 切换 / 回退、DB 版本化迁移与 downgrade、产品级安装升级回滚取证。隔离内无可自主开工包。
- **F-4c**：继续阻断（D），双线任一未解除不开工；本轮未启动 F-4c / UV-10 / 部署本体，未进入 G。
- **D-WIN 1C-R1**：经 ChatGPT 独立复核通过并关闭，台账状态同步；保留 D-WIN 独立归属，不并入 UV-6；Windows junction / reparse point、旧版 crypto 密文兼容挂账保留。
- 边界：`SCHEMA_VERSION="18"` ≠ 程序版本号；数据快照回滚 ≠ 程序文件回滚；事务回滚 ≠ 迁移回滚。

## 3. 自测读数（豆包隔离环境，非 ChatGPT 独立验证）

| 测试范围 | 命令 | 结果 | 退出码 |
| --- | --- | --- | --- |
| 全量隔离套件（基线沿用，本轮零代码改动） | `QT_QPA_PLATFORM=offscreen python3 -m pytest -q` | 2584 passed / 17 skipped / 0 failed | 0 |

- 本轮未改 `src/ncm2/`、未改 `tests/`，未新跑全量；上述读数为最近隔离全量基线沿用，HEAD 未变化、代码零改动下沿用。
- 17 skipped 为既有 Windows-only / Linux-only 平台分支，非本轮新增。

## 4. 改动范围与工作区证明

- 功能提交暂存清单：1 份新复核报告 + 3 份既有台账定点状态同步（D-WIN 1C-R1 关闭）；无源码、无测试、无配置改动。
- `git diff --stat HEAD~1 HEAD -- src tests`（完整路径前缀 `_tmp-ncm2-stage2d/ncm2/`）为空，确认 src/tests 零改动。
- 提交后 `git rev-parse HEAD` = `git rev-parse origin/main` = `1c994bf2ece92bd7297b53ccd22e07b47ef996af`，本地与远端平齐。
- 工作区未跟踪项仅为既有产物：`__pycache__/`、`dev/`、`logs/`、两份 UV-7A/7B 待独立复核 md；无已跟踪文件被修改后遗留。

## 5. 边界声明

- 本轮未连接真实 Cloudreve / WebDAV / S3，未用真实凭据，未操作正式数据库与用户资料，未做正式发布 / 安装 / 回滚操作；未引入企业级、多人、跨机器额外要求。
- 未重开 F-4a、F-5a/b/c、F-4b、审计 8.2、UV-6 A1/A2、UV-7B-IMPL、D-WIN 0/1A/1B/1C-R1 及其他已通过批次。
- 本留证为豆包隔离环境盘点记录，不构成 ChatGPT 独立复核结论；准入与否以复核方独立读取源码 / Raw 与复跑结果为准。
