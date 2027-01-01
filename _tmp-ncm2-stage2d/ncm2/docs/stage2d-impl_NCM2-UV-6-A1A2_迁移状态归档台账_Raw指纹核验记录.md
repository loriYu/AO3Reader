# NCM2.0 UV-6 A1/A2 迁移状态归档台账 · Raw 指纹核验记录

- 归档性质：**纯文档归档**。本轮未改 `src/ncm2/`、未改 `tests/`、未改既有逐轮 Raw 留证；仅更新归档台账与既有迁移矩阵 / 挂账台账对应登记。
- 功能文档提交：`d45ae3fa42794fb4b49ec49a8e19b9cdc8300215`（main，已 push；本地 HEAD 与 `origin/main` 一致）。
- 归档基线：提交前 HEAD `a70aa0d623f78e9bf32e9470ad2dac288bc95404`（= `origin/main`，开工前平齐）。
- 核验口径：按功能提交 SHA 下载 GitHub Raw，与 `git show`/`git ls-tree` blob 及本地磁盘文件逐字节比对（HTTP 状态 / Content-Length / 实际字节 / 物理行数 / SHA256 / Git blob SHA）；请求带 `Cache-Control: no-cache`。物理行数按字节内换行计数。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。

## 一、交付文档指纹（功能提交 `d45ae3f`）

| 文件（git 跟踪完整相对路径） | HTTP | Content-Length | 字节 | 物理行数 | SHA256 | Git blob SHA | 比对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-UV-6-A1A2_迁移状态归档台账.md` | 200 | 10145 | 10145 | 67 | `0c829c9f2b2374b8180e2a71b02831ea2685d56e994c3746cb49b6f48ca9bc44` | `9d444251aef81b033b8af16f5e72e973240e3700` | OK（逐字节一致） |
| `_tmp-ncm2-stage2d/ncm2/docs/NCM2.0_新旧功能映射表.md` | 200 | 73335 | 73335 | 267 | `12463ae714ab381a6eaa14448e17469c5e32e183569dd298d22d4555f3b2f9f7` | `320317e3fc29ca21d98660e46b69e438b6ddd990` | OK（逐字节一致） |
| `_tmp-ncm2-stage2d/ncm2/docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 62779 | 62779 | 275 | `d38003bfa0ad1e44310be9bde4bb323f0b55b305eed6931201b93ee60e353007` | `b7ef8c1b0b9cda298d6a5ff18f4efc67cb5c9431` | OK（逐字节一致） |
| `_tmp-ncm2-stage2d/ncm2/docs/audit-history/05_挂账与未决事项登记.md` | 200 | 11053 | 11053 | 94 | `379582f775041a27cde4f6bc9c949585c3fa7ff821a4d49df8ee30dc5d21712c` | `f8fca2da44faac73356cda4b2461d58753473fe9` | OK（逐字节一致） |

Raw 地址（功能提交 `d45ae3f`）：

- `https://raw.githubusercontent.com/loriYu/AO3Reader/d45ae3fa42794fb4b49ec49a8e19b9cdc8300215/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-UV-6-A1A2_迁移状态归档台账.md`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/d45ae3fa42794fb4b49ec49a8e19b9cdc8300215/_tmp-ncm2-stage2d/ncm2/docs/NCM2.0_新旧功能映射表.md`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/d45ae3fa42794fb4b49ec49a8e19b9cdc8300215/_tmp-ncm2-stage2d/ncm2/docs/NCM2.0_第二阶段专题覆盖矩阵.md`
- `https://raw.githubusercontent.com/loriYu/AO3Reader/d45ae3fa42794fb4b49ec49a8e19b9cdc8300215/_tmp-ncm2-stage2d/ncm2/docs/audit-history/05_挂账与未决事项登记.md`

## 二、归档矩阵前后差异

| 文档 | 改前 | 改后 |
| --- | --- | --- |
| 归档台账（新建） | 无 | 登记 A1 / A2 隔离内 PASS/CLOSED、落地要点、固定提交链、证据文件指纹、自测读数、四类挂账保留项与本轮边界 |
| 映射表 H15（监控目录自动导入） | 落点「无 watcher」；S5 | 落点补 A1 单次扫描纯逻辑已落地（隔离内）；无常驻 watcher；档位维持 S5，常驻监听 / 自动落盘触发未迁入 |
| 映射表 B03（失败自动重试） | 落点「业务重试策略未接」；S2 | 落点补单任务 `retry_failed` 与人工触发批量 `retry_many` 编排已落地（A2，隔离内）；自动重试调度器未接；档位维持 S2；定版批量合并链路挂账 |
| 映射表 B04（监控目录触发导入） | 落点「无 watcher」；S5 | 落点补 A1 单次扫描纯逻辑；无常驻 watcher；档位维持 S5 |
| 专题覆盖矩阵 §10 待开发 3 | 仅一句「后台九类入口行为核查」 | 补 A1/A2 隔离内 PASS/CLOSED 归档段及仍挂账类别，指向台账 |
| 挂账台账 UV-6 行 | 仅列后台九类未决项 | 补隔离内已迁 A1/A2 与继续挂账类别（定时 / 自动调度 / 续跑 / watcher / 子任务拆分 / 定版合并 / 真实环境 / Windows） |

## 三、既有证据文件指纹（归档基线 HEAD，未改动）

| 文件 | 字节 | 行数 | SHA256 | Git blob SHA |
| --- | --- | --- | --- | --- |
| `src/ncm2/library/ingest/watch_scanner.py` | 12804 | 309 | `c839caaae5b2f39de4f10cbdb14c9d24e93c7f956db450ecc5a27dbd3292d7fc` | `b9a6e96ba5cc0da93d7737544cf98684ae9b6d52` |
| `tests/test_uv6_a1_watch_scanner.py` | 23536 | 654 | `7984935e0286e0e8b20261815bc794af0a0e281260b768bc62add82bb3d65435` | `e833ed30a7e816e4c7383ffe3852be4765953e38` |
| `src/ncm2/tasks/action_service.py` | 20418 | 450 | `1bcadce0d56f8739d91d98df829b96d08c13127f15f09b0fc3df672e096e5fb9` | `b7aeef77eaa17739a1242a037bf4ce0ed958513e` |
| `tests/test_uv6_a2_retry_many.py` | 20465 | 568 | `ce3ad202f8223085cab8c4918de33509a394565f8708fd26f535c0c81dd5ec80` | `b1a7bbc9af7c7ee38cbbea0f7ddd426cf5aff8ca` |

`git diff a70aa0d…d45ae3f -- src/ tests/` 为空（生产源码与测试零改动）。

## 四、自测读数（豆包隔离环境，非 ChatGPT 独立验证）

| 范围 | 命令 | 结果 | 退出码 |
| --- | --- | --- | --- |
| A1 + A2 测试文件 | `QT_QPA_PLATFORM=offscreen python3 -m pytest tests/test_uv6_a1_watch_scanner.py tests/test_uv6_a2_retry_many.py -q` | 44 passed（A1 27 + A2 17），0 failed | 0 |
| 全量测试 | `QT_QPA_PLATFORM=offscreen python3 -m pytest tests/ -q` | 2584 passed / 17 skipped / 0 failed | 0 |

> 以上为豆包隔离环境自测读数，不得称为 ChatGPT 独立验证；独立复核以复核方独立读取源码 / Raw 与复跑结果为准。

## 五、边界与挂账保留

- 纯文档归档：未改生产源码、既有测试与既有逐轮留证；不重开 A1 / A2 及其他已通过批次。
- 未新增功能 / 任务类型 / handler；未启动 A3、F-4c / G；未连云端、未操作正式资料库或用户数据、未执行真实导入。
- 挂账不销账：定版批量合并语义、常驻 watcher、定时 / 自动重试调度、续跑、子任务拆分、真实环境与 Windows 实机验证仍保留；隔离 PASS 不等于生产验收通过。
