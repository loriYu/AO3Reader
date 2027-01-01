# NCM1→NCM2 功能迁移对照总表 R1 · Raw 指纹核验留证记录

> 性质：独立留证（第二次提交）。本记录自身 Git blob 不回填核验；功能文档以功能提交 SHA 下 Raw 为准。
> 功能提交：`824828e8974040659cb107fadf48da8b96a50add`
> 基线 HEAD（对齐前）：`fc32f13821ec19c7bede6349d02bff69916d465a`；功能提交后 HEAD = origin/main = `824828e8974040659cb107fadf48da8b96a50add`。
> 环境：Linux VM；Python 3.12.11；pytest 9.2.0；QT_QPA_PLATFORM=offscreen；未连真实后端、未用真实凭据。
> 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git ls-tree` blob 及本地磁盘文件逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 物理行数 / SHA256 / Git blob SHA）；请求带 `Cache-Control: no-cache`。物理行数按字节内换行计数。Git blob SHA = `sha1("blob <size>\0" + body)`。

## 1. 功能文档指纹（功能提交 824828e）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | 字节 | 物理行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM1到NCM2功能迁移对照总表_五态盘点_R1.md` | 200 | 22716 | 22716 | 155 | `42966952b5fa804557abb8cd236496df8fe05c7d961a3a07a99cbcd7d596c898` | `268d14de751e7c5a66306c459126d5f10ad2dbd8` | OK（逐字节一致） |

Raw URL：
`https://raw.githubusercontent.com/loriYu/AO3Reader/824828e8974040659cb107fadf48da8b96a50add/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM1%E5%88%B0NCM2%E5%8A%9F%E8%83%BD%E8%BF%81%E7%A7%BB%E5%AF%B9%E7%85%A7%E6%80%BB%E8%A1%A8_%E4%BA%94%E6%80%81%E7%9B%98%E7%82%B9_R1.md`

## 2. 复核结论索引（详见功能总表正文）

- 五态口径：① 已完整迁移 / ② 已部分迁移 / ③ 尚未迁移 / ④ 有实现未达实际可用 / ⑤ 前置阻断。
- 第一优先级 TXT/ZIP 导入与书库管理：本地 TXT/ZIP 受理、文件夹递归、列表分页排序筛选、区间筛选、统计聚合、元数据编辑闭环在隔离内已落地；FTS 全文检索、拼音排序键、列布局持久化、EPUB/PDF/MOBI 解析后置。
- 第二优先级归档 / 版本 / 清洗：版本历史、规则词库、规则诊断、广告清洗闭环在位；归档压包编排、版本对比报告、查重相似度指标、多卷合并后置。
- 第三优先级自动任务 / 删除 / 备份：任务队列 / 恢复 / 批量重试（隔离内）、数据快照备份回退在位；删除工作流编排、待删队列后置；程序文件回滚、旧版共存属部署专题 / F-4c 阻断。
- 云端账户 / 对账：隔离只读链路与凭据 Vault 隔离演练在位；真实后端连通、云端删除、生产凭据维护后置；小蓝 Cloudreve/WebDAV 优先，缤纷 S3 暂停。
- 第一批核定候选：分级打星只读扫描（dry-run，不写库）；字段适配前置核实点与 apply 回填后置边界见总表 §10.2。

## 3. 自测读数（豆包隔离环境，非 ChatGPT 独立验证）

| 测试范围 | 命令 | 结果 | 退出码 |
| --- | --- | --- | --- |
| 全量隔离套件（基线沿用，本轮零代码改动） | `QT_QPA_PLATFORM=offscreen python3 -m pytest -q` | 2584 passed / 17 skipped / 0 failed | 0 |

- 本轮未改 `src/ncm2/`、未改 `tests/`，未新跑全量；上述读数为既有隔离全量基线沿用。
- 17 skipped 为既有 Windows-only / Linux-only 平台分支，非本轮新增。

## 4. 改动范围与工作区证明

- 功能提交暂存清单：1 份新五态总表文档；无源码、无测试、无配置改动。
- `git diff --stat 824828e~1 824828e -- src tests`（完整路径前缀 `_tmp-ncm2-stage2d/ncm2/`）为空，确认 src/tests 零改动。
- 提交后 `git rev-parse HEAD` = `git rev-parse origin/main` = `824828e8974040659cb107fadf48da8b96a50add`，本地与远端平齐。
- 工作区未跟踪项仅为既有产物：`__pycache__/`、`dev/`、`logs/`、两份 UV-7A/7B 待独立复核 md；无已跟踪文件被修改后遗留。

## 5. 边界声明

- 本轮未连接真实 Cloudreve/WebDAV/S3，未用真实凭据，未操作正式数据库与用户资料，未做正式发布 / 安装 / 回滚；未引入企业级、多人、跨机器额外要求。
- 已关闭批次继续有效，不重开、不返工；UV-10、部署专题、F-4c 维持 BLOCKED，未启动 F-4c 本体，未进入 G。
- ①/② 判定均为隔离环境服务层与单测口径，不等于打包验证通过或用户试用可用；真实产品可用性须以真实打包版本复测 TXT/ZIP 导入与主要 UI 功能为准。
- 本留证为豆包隔离环境盘点记录，不构成 ChatGPT 独立复核结论。
