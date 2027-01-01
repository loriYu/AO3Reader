# NCM2.0 全局剩余事项核对 · Raw 指纹核验留证记录

> 性质：独立留证（第二次提交）。本记录自身 Git blob 不回填核验；报告正文以功能提交 SHA 下 Raw 为准。
> 功能（文档）提交：`4b521035752f6e4bcac569a85dc92cc06203186a`
> 基线 HEAD（开工前）：`f71b675be73bd7cafc393b7b5b5f18d8e3dd5f31`（= `origin/main`，平齐；已跟踪工作区干净）。
> 环境：Linux VM；Python 3.12.11；pytest 9.2.0；QT_QPA_PLATFORM=offscreen；未连真实后端、未用真实凭据、未操作正式数据库/用户资料。
> 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git ls-tree` blob 及本地磁盘文件逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 物理行数 / SHA256 / Git blob SHA）；请求带 `Cache-Control: no-cache`。物理行数按字节内换行计数。Git blob SHA = `sha1("blob <size>\0" + body)`。

## 1. 核对报告指纹（功能提交 4b52103）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | 字节 | 物理行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-全局剩余事项核对_只读盘点报告.md` | 200 | 34197 | 34197 | 252 | `b732236633a1b7d2802a6df0fcd186a0a86eb93da09fade7c26e3ff3cdd0a4c0` | `88fe7643c1723c13b49317cfa147ba16df6fb1f6` | OK（逐字节一致） |

Raw URL：
`https://raw.githubusercontent.com/loriYu/AO3Reader/4b521035752f6e4bcac569a85dc92cc06203186a/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-全局剩余事项核对_只读盘点报告.md`

## 2. 核对范围与依据文档（基线 f71b675，仅作证据定位，未改动）

| 文档 | 字节 / 行数 | SHA256（前 16） | blob（前 12） |
| --- | --- | --- | --- |
| `docs/NCM2.0_第二阶段业务实施顺序.md`（蓝图 V1.0） | 12192 / 141 | `1d50525b9f3390c5` | `36b8e8ad1edc` |
| `docs/NCM2.0_新旧功能映射表.md` | 73335 / 267 | `12463ae714ab381a` | `320317e3fc29` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 63427 / 275 | `2e048209943b1cd5` | `7a7068e3b3f8` |
| `docs/audit-history/05_挂账与未决事项登记.md` | 16397 / 123 | `a29875a63e817860` | `4801e4997699` |
| `docs/stage2d-impl_NCM2-主线状态对齐_当前施工总表与未完成事项分类.md` | 18190 / 125 | `5e5d72b2611d8937` | `48df697d7698` |

## 3. 自测说明（本轮未运行测试）

- 本轮为只读盘点，**未运行测试**，故无本轮新增测试读数。
- 基线最近隔离全量读数（沿用，非本轮复跑）：**2584 passed / 17 skipped / 0 failed**（退出码 0）；UV-6 A1+A2 定向 44 passed。17 skipped 为既有 Windows-only / Linux-only 平台分支。
- 以上为豆包隔离环境自测，不构成 ChatGPT 独立验证；独立复核以复核方独立读取源码 / Raw 与复跑结果为准。

## 4. 改动范围与工作区证明

- 功能提交暂存清单：核对报告 1 份文档；无源码、无测试、无配置改动。
- `git diff --cached --stat` 对 `src/ncm2/`、`tests/` 为空（零改动）。
- 提交后 `git rev-parse HEAD` = `git rev-parse origin/main` = `4b521035752f6e4bcac569a85dc92cc06203186a`，本地与远端平齐。
- 工作未跟踪项仅为既有产物：`__pycache__/`、`dev/`、`logs/`、两份 UV-7A/7B 待复核方案稿；无已跟踪文件被修改。

## 5. 口径与边界声明

- 蓝图 A→B→C→D→E1→E2→E3→E4→F 顺序不变；G 类不在 V1.0 九批次顺序内。
- 已关闭批次不重开：F-1、F-2、F-4a、F-5a、F-5b、F-5c、F-4b、审计 8.2、UV-6 A1、UV-6 A2、UV-7B-IMPL、D-WIN 0/1A/1B。
- 隔离 PASS/CLOSED 不等于生产验收通过；隔离 Mock / 内存提供者 / 本地 SQLite 单行不计为生产可信来源；隔离内实测不等于 NCM1.0 功能迁移完成。
- UV-10 与部署专题为并列阻断线，不互相前置、不合并；F-4c 继续 BLOCKED（D）；本轮未实现 UV-10、未接入真实授权后端、未做程序打包/安装/回滚、未启动 F-4c、未进入 G。
- 未连真实云端、未操作正式数据库与用户资料；缤纷 S3 继续冻结暂停。
- 本留证为豆包隔离环境只读盘点结论，不宣布任何批次通过，不解除任何阻断。
