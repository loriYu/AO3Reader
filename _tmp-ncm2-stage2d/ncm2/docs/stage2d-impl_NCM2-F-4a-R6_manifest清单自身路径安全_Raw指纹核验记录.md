# NCM2.0 F-4a R6 manifest.json 自身路径安全 · Raw 指纹核验记录

- 复核基线：R5 功能提交 `3cb0701ea6a30e74f2f67fc5c3487ff6b44bd286`、R5 Raw 留证 `6b20ac00366af93c5495a4fda0b86e114a8a4ded`。
- 本批功能提交：`cc7d8b12b7723f7767702710c1f77fdf837675b9`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：收口 manifest.json 自身路径安全，清单读取复用统一安全入口 `_read_manifest_safe`；`_parse_manifest_raw` / `_read_manifest_raw` 委托该入口；补 5 例清单文件 symlink 到外部用例；未重写备份 / 恢复 / 回滚机制，未改审计时序与软件回滚保留正文行为；未改生产 `app.py`，未开新写入口。
- 核验口径：按功能提交 `cc7d8b1` 下载 Raw，与 Git blob 导出对象逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。
- 结论：4 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 纳入核验文件（提交 `cc7d8b1`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/core/snapshot_backup.py` | 200 | 87988 | `733a8cbeba326bc25a607081003ae5de061fbdc7c8a3e431dc4329c61cc06aa3` | `3c7cbcb1d7d8a4af0828e204a1dd3f96b3061edd` | OK |
| `tests/test_d7_f5_backup_restore_rollback.py` | 200 | 104453 | `4ca9a6f92589a9e0d0267fdc091d4664d876663be69abaada48f15688bd09a60` | `335990c7d9c414d1f0c0331fe55f57c4f897570e` | OK |
| `docs/stage2d-impl_NCM2-F-4a-R6_manifest清单自身路径安全_交付说明.md` | 200 | 8461 | `5cdffef8c560868bb01fbf42a34672cc9920e239eaf1067e12944ca946c4b7c3` | `62c2f6e42727787f429aba7e286778e34be51fd9` | OK |
| `docs/stage2d-impl_NCM2-F-4a-R6_manifest清单自身路径安全_测试记录.txt` | 200 | 2696 | `034be0cd0202b50716a1659ab4d377715d7ad52a8cdafd2469faa74cfcfb0e93` | `d6b26cd471c7929e644b7e6280807db75c993c53` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 固定 SHA Raw 链接

- 源码：`https://raw.githubusercontent.com/loriYu/AO3Reader/cc7d8b12b7723f7767702710c1f77fdf837675b9/_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py`
- 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/cc7d8b12b7723f7767702710c1f77fdf837675b9/_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py`

## 核验留痕（Linux 隔离）

- 4a 定向 f5：145 passed（原 140 + 新增 5，34.23s）。
- 相关回归（F 段 + D6 审计，9 文件）：201 passed, 2 skipped（44.24s）。
- 全量：2530 passed, 17 skipped, 0 failed（461.60s）；17 skipped 为平台分支用例，数量与基线一致。
- 被测文件行数：源码 1829 行，测试 2581 行。

## 边界与未决项（沿用挂账，不在本轮解除）

- Windows 实机：未运行；junction/重解析点、D-WIN 1C-R1 继续独立挂账；未运行环境不得标记通过；Linux 符号链接测试与 Windows 实机验证分别报告，不混报。
- 真实后端：未执行；未连真实 Cloudreve/WebDAV/S3，未用真实凭据，未做真实写删/迁移/清理；缤纷 S3 既有对象未触碰，小蓝维持隔离。
- 现有结果均为隔离 Mock / tmp_path + 符号链接探测接缝，不构成真实磁盘事故恢复、Windows 实机或生产回滚验收。
- 4b 收尾验收报告不提前生成；4c 程序版本标记 / 程序文件回滚仍被挂账①/UV-10 与部署专题阻断。

## 待复核声明

- 本批为 R6 修复提交，等待 ChatGPT 第七轮独立源码复核；复核通过前不宣布 4a 销账、不宣布 F 阶段或 NCM2.0 验收通过。
