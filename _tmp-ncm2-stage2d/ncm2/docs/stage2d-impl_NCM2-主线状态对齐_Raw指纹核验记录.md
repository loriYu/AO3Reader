# NCM2.0 主线状态对齐 · Raw 指纹核验留证记录

> 性质：独立留证（第二次提交）。本记录自身 Git blob 不回填核验；台账与其余被测文件以功能提交 SHA 下 Raw 为准。
> 功能（状态文档）提交：`35c9b271a1f93102ee23d5637ecd0844a47f62b7`
> 基线（对齐前）HEAD = origin/main = `6c96bfe8a475d2a37f0aa3ceeeae485f1509fa8a`；功能提交后 HEAD = origin/main = `35c9b271a1f93102ee23d5637ecd0844a47f62b7`。
> 环境：Linux VM；Python 3.12.11；pytest 9.2.0；QT_QPA_PLATFORM=offscreen；未连真实后端、未用真实凭据。
> 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git ls-tree` blob 及本地磁盘文件逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 物理行数 / SHA256 / Git blob SHA）；请求带 `Cache-Control: no-cache`。物理行数按字节内换行计数。Git blob SHA = `sha1("blob <size>\0" + body)`。

## 1. 被测台账指纹（功能提交 35c9b27）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | 字节 | 物理行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-主线状态对齐_当前施工总表与未完成事项分类.md` | 200 | 14443 | 14443 | 121 | `1ccf0e250700d26e0aeba6e3cf99b2fab57fc86d4a0ce170ae879907355e4acb` | `aa19f6e342f50f3c8d519cd4ab70e8fbb3aa7d7a` | OK（逐字节一致） |

Raw URL：
- `https://raw.githubusercontent.com/loriYu/AO3Reader/35c9b271a1f93102ee23d5637ecd0844a47f62b7/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-%E4%B8%BB%E7%BA%BF%E7%8A%B6%E6%80%81%E5%AF%B9%E9%BD%90_%E5%BD%93%E5%89%8D%E6%96%BD%E5%B7%A5%E6%80%BB%E8%A1%A8%E4%B8%8E%E6%9C%AA%E5%AE%8C%E6%88%90%E4%BA%8B%E9%A1%B9%E5%88%86%E7%B1%BB.md`

## 2. 自测读数（豆包隔离环境，非 ChatGPT 独立验证）

| 测试范围 | 命令 | 结果 | 退出码 |
| --- | --- | --- | --- |
| 全量隔离套件 | `QT_QPA_PLATFORM=offscreen python3 -m pytest -q` | 2584 passed / 17 skipped / 0 failed（195 warnings） | 0 |
| UV-6 A1 + A2 定向 | `QT_QPA_PLATFORM=offscreen python3 -m pytest tests/test_uv6_a1_watch_scanner.py tests/test_uv6_a2_retry_many.py -q` | 44 passed（A1 27 + A2 17）/ 0 failed | 0 |

- 17 skipped 为既有 Windows-only / Linux-only 平台分支，非本轮新增。
- 本轮相对基线 `6c96bfe` 仅新增一份状态台账文档；`src/ncm2/`、`tests/` 零改动（`git diff --stat` 无输出）。

## 3. 改动范围与工作区证明

- 功能提交暂存清单：仅上表台账一个新文件（121 行插入）；无源码、无测试、无配置改动。
- 提交后 `git rev-parse HEAD` = `git rev-parse origin/main` = `35c9b271a1f93102ee23d5637ecd0844a47f62b7`，本地与远端平齐。
- 工作区未跟踪项仅为既有产物：`__pycache__/`、`dev/`、`logs/`、两份 UV-7A/7B 待独立复核 md；无已跟踪文件被修改。

## 4. 口径与边界声明

- 蓝图顺序 A→B→C→D→E1→E2→E3→E4→F 保留不变；F-4a、F-5a、F-5b、F-5c、F-4b 及其他已通过批次不重开。
- F-4c 如实标注被 UV-10 生产可信链与部署专题前置阻断，本轮未施工；`SCHEMA_VERSION="18"` 仅数据库结构版本，非程序发布版本号。
- UV-6 A1/A2 标 PASS/CLOSED（隔离验证），不等同 UV-6 整体完成；剩余后台类别分未迁移 / 待实现 / 待真实环境验收三类。
- D-WIN、Windows junction/reparse point、UV-7 保留各自专题归属，未新建 UV-6 A3 或其他子项。
- 云端冻结政策继续有效：未连真实 Cloudreve / WebDAV / S3，未用真实凭据，未操作正式数据库与用户资料；未进入 G。
- 以上为豆包隔离环境自测与只读盘点结论，不得称为 ChatGPT 独立验证；独立复核以复核方独立读取源码 / Raw 与复跑结果为准。
