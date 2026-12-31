# NCM2.0 F-4a R4 list_backups 子目录边界与身份校验 · Raw 指纹核验记录

- 复核基线：R3 功能提交 `9825071ac7f046be16858a2615109b0e20660a8a`、R3 Raw 留证 `40b32e0b61650a9316c76bfa906b49fe892b258d`。
- 本批功能提交：`8e9fee341e9928ddd334a550d11e3790032fc2d9`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：补齐 list_backups() 遍历子目录的符号链接拒绝、安全路径解析与目录/清单身份核对；非法条目只读跳过；补 2 例定向用例；未重写备份/恢复/回滚机制，未改审计时序与软件回滚保留正文行为；未改生产 `app.py`，未开新写入口。
- 核验口径：按功能提交 `8e9fee34` 下载 Raw，与 Git blob 导出对象逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。
- 结论：4 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 纳入核验文件（提交 `8e9fee34`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/core/snapshot_backup.py` | 200 | 85084 | `6c0de255f6768ebe445d6bbb20886ae940a558655ff753f0c00245118c961156` | `f9cf697a51005e9bba3ea7373426facb50fe5d8c` | OK |
| `tests/test_d7_f5_backup_restore_rollback.py` | 200 | 92896 | `bd2b9a44c4ed65e3fb36bd54072bb9c98cfbd6e4e6bcf2d09a0102eec8f5aefb` | `66ca61890de81dd20d14d3e919c6b53515d8dead` | OK |
| `docs/stage2d-impl_NCM2-F-4a-R4_list_backups子目录边界与身份校验_交付说明.md` | 200 | 7500 | `2909ca9b4d7f5c078f701039b89321be346e265580054752e855233c9c50483f` | `eb65ac0e521e089fe1d59027208ba92a01f99f0c` | OK |
| `docs/stage2d-impl_NCM2-F-4a-R4_list_backups子目录边界与身份校验_测试记录.txt` | 200 | 1907 | `990e20dd4192aff2191c41a1d16846be3cdfdee288b455b4afee66b0a402ae46` | `a816f54a8dc1c2d6d0099e420b2d49c6b55fa6f4` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 固定 SHA Raw 链接

- 源码：`https://raw.githubusercontent.com/loriYu/AO3Reader/8e9fee341e9928ddd334a550d11e3790032fc2d9/_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py`
- 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/8e9fee341e9928ddd334a550d11e3790032fc2d9/_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py`

## 核验留痕（Linux 隔离）

- 4a 定向 f5：136 passed（原 134 + 新增 2，36.32s）。
- 相关回归（F 段 + D6 审计，9 文件）：192 passed, 2 skipped（46.74s）。
- 全量：2521 passed, 17 skipped, 0 failed（686.44s）；17 skipped 为平台分支用例，数量与基线一致。
- 被测文件行数：源码 1779 行，测试 2317 行。

## 边界与未决项（沿用挂账，不在本轮解除）

- Windows 实机：未运行；junction/重解析点、D-WIN 1C-R1 继续独立挂账；未运行环境不得标记通过。
- 真实后端：未执行；未连真实 Cloudreve/WebDAV/S3，未用真实凭据，未做真实写删/迁移/清理；缤纷 S3 既有对象未触碰，小蓝维持隔离。
- 现有结果均为隔离 Mock / tmp_path + 符号链接探测接缝，不构成真实磁盘事故恢复、Windows 实机或生产回滚验收。
- 4b 收尾验收报告不提前生成；4c 程序版本标记 / 程序文件回滚仍被挂账①/UV-10 与部署专题阻断。

## 待复核声明

- 本批为 R4 修复提交，等待 ChatGPT 第五轮独立源码复核；复核通过前不宣布 4a 销账、不宣布 F 阶段或 NCM2.0 验收通过。
