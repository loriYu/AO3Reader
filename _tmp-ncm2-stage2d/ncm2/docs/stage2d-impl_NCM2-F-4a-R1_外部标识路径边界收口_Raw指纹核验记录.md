# NCM2.0 F-4a R1 外部标识路径边界收口 · Raw 指纹核验记录

- 复核基线（首轮 FAIL）：`f870cd59151384684330e70fe6412212809d4b5b`。
- 本批功能提交：`52f7cb272b5bf527ccdd0a1d29c8041b49f0cb54`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：修复外部标识（backup_id / version_id / source_backup_id / previous_version_id）路径边界缺陷，补 37 例定向用例；未重写备份/恢复/回滚机制，未改审计时序与软件回滚保留正文行为；未改生产 `app.py`，未开新写入口。
- 核验口径：按功能提交 `52f7cb2` 下载 Raw，与 Git blob 导出对象逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。
- 结论：4 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 纳入核验文件（提交 `52f7cb27`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/core/snapshot_backup.py` | 200 | 81338 | `5c220c793dc82f62b3b2f5d042f6d866e08433d2d58b7c15c0364f727faed313` | `488e98ef69c51ab4400b5aae9f5085435b2e3ad7` | OK |
| `tests/test_d7_f5_backup_restore_rollback.py` | 200 | 81177 | `0ee9603071c7cba99772b08f2966a12d0ff7c92a11d9006a4210aa7556d72a4f` | `1e4a4ac672a0141d7fc884b5405d0933020c1583` | OK |
| `docs/stage2d-impl_NCM2-F-4a-R1_外部标识路径边界收口_交付说明.md` | 200 | 7372 | `deebdbb743ac1e5cf5004b299f5851c5c307ca8756f1f8be4f697672fd5a2d88` | `a7cb297d57f862cac44f03e807e2f0e43783c293` | OK |
| `docs/stage2d-impl_NCM2-F-4a-R1_外部标识路径边界收口_测试记录.txt` | 200 | 1543 | `877876aa413542be2dc99bc0b5ee9a9061dc082de48927a2ec6886e2ad7b6b44` | `d8a7872f71c5bdbc754e6305a39ce3613548aa37` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 固定 SHA Raw 链接

- 源码：`https://raw.githubusercontent.com/loriYu/AO3Reader/52f7cb272b5bf527ccdd0a1d29c8041b49f0cb54/_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py`
- 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/52f7cb272b5bf527ccdd0a1d29c8041b49f0cb54/_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py`

## 核验留痕（Linux 隔离）

- 4a 定向 f5：94 passed（原 57 + 新增 37，21.75s）。
- 相关回归（F 段 + D6 审计，10 文件）：68 passed, 2 skipped（12.85s）。
- 全量：2479 passed, 17 skipped, 0 failed（420.36s）；17 skipped 为平台分支用例，数量与基线一致。
- 被测文件行数：源码 1717 行，测试 2056 行。

## 边界与未决项（沿用挂账，不在本轮解除）

- Windows 实机：未运行；junction/重解析点、D-WIN 1C-R1 继续独立挂账。
- 真实后端：未执行；未连真实 Cloudreve/WebDAV/S3，未用真实凭据，未做真实写删/迁移/清理；缤纷 S3 既有对象未触碰，小蓝维持隔离。
- 现有结果均为隔离 Mock / tmp_path，不构成真实磁盘事故恢复、Windows 实机或生产回滚验收。
- 4b 收尾验收报告不提前生成；4c 程序版本标记 / 程序文件回滚仍被挂账①/UV-10 与部署专题阻断。

## 待复核声明

- 本批为 R1 修复提交，等待 ChatGPT 第二轮独立源码复核；复核通过前不宣布 4a 销账、不宣布 F 阶段或 NCM2.0 验收通过。
