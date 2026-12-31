# NCM2.0 F-4a R3 Backup 根目录运行时边界收口 · Raw 指纹核验记录

- 复核基线：R2 功能提交 `e738a3df1770dbc3247bd31dc00b1d8a92866711`、R2 Raw 留证 `1bf81fef67dc9f152c99080b5acad80e74ece7e4`。
- 本批功能提交：`9825071ac7f046be16858a2615109b0e20660a8a`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：补齐 Backup 根目录在 `_backup()` 写入路径与 `list_backups()` 枚举路径上的运行时归属复核；最终备份目录走统一安全解析；补 2 例运行时根阻断用例；未重写备份/恢复/回滚机制，未改审计时序与软件回滚保留正文行为；未改生产 `app.py`，未开新写入口。
- 核验口径：按功能提交 `9825071` 下载 Raw，与 Git blob 导出对象逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。
- 结论：4 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 纳入核验文件（提交 `9825071a`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/core/snapshot_backup.py` | 200 | 84225 | `ba43408979865942c86f65c2a8b5e26c600185ab43cb466d2bce943d1dfedb84` | `d43a03a9aca0e46063fd09273c5a68f5ab955d96` | OK |
| `tests/test_d7_f5_backup_restore_rollback.py` | 200 | 89977 | `59dedbbcea1245c9033a2773b3844cd995991e7d8f60c9569cf69afecdf39062` | `2620cf257e52c13ee3bccdfad424b5eead1f1564` | OK |
| `docs/stage2d-impl_NCM2-F-4a-R3_Backup根目录运行时边界收口_交付说明.md` | 200 | 7425 | `90694cbd46af7b0ff3799f099acd12596d42335dabf2a79f0b942f7ae84690ce` | `2c376eddc28f8700edeea5708feff3d6eb74c2c3` | OK |
| `docs/stage2d-impl_NCM2-F-4a-R3_Backup根目录运行时边界收口_测试记录.txt` | 200 | 1830 | `0c56a3def8b8301e136f5658675c8976cf8bf385ec6d48f56a8d56376bb25ad0` | `0013287a31d7efa8554706268def3a4d78011a0d` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 固定 SHA Raw 链接

- 源码：`https://raw.githubusercontent.com/loriYu/AO3Reader/9825071ac7f046be16858a2615109b0e20660a8a/_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py`
- 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/9825071ac7f046be16858a2615109b0e20660a8a/_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py`

## 核验留痕（Linux 隔离）

- 4a 定向 f5：134 passed（原 132 + 新增 2，32.94s）。
- 相关回归（F 段 + D6 审计，9 文件）：190 passed, 2 skipped（41.90s）。
- 全量：2519 passed, 17 skipped, 0 failed（690.96s）；17 skipped 为平台分支用例，数量与基线一致。
- 被测文件行数：源码 1764 行，测试 2255 行。

## 边界与未决项（沿用挂账，不在本轮解除）

- Windows 实机：未运行；junction/重解析点、D-WIN 1C-R1 继续独立挂账；未运行环境不得标记通过。
- 真实后端：未执行；未连真实 Cloudreve/WebDAV/S3，未用真实凭据，未做真实写删/迁移/清理；缤纷 S3 既有对象未触碰，小蓝维持隔离。
- 现有结果均为隔离 Mock / tmp_path + 符号链接探测接缝，不构成真实磁盘事故恢复、Windows 实机或生产回滚验收。
- 4b 收尾验收报告不提前生成；4c 程序版本标记 / 程序文件回滚仍被挂账①/UV-10 与部署专题阻断。

## 待复核声明

- 本批为 R3 修复提交，等待 ChatGPT 第四轮独立源码复核；复核通过前不宣布 4a 销账、不宣布 F 阶段或 NCM2.0 验收通过。
