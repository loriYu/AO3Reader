# NCM2.0 F-4a R5 清单条目中间目录逐级路径边界 · Raw 指纹核验记录

- 复核基线：R4 功能提交 `8e9fee341e9928ddd334a550d11e3790032fc2d9`、R4 Raw 留证 `bd2e505c44bc6fd179280d0496c24cf48c93569d`。
- 本批功能提交：`3cb0701ea6a30e74f2f67fc5c3487ff6b44bd286`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：补齐清单条目父目录 / 中间层组件的符号链接与路径逃逸逐级校验，DB 父目录同样逐级验证；list_backups 身份核对先于正文文件 / DB 校验；补 4 例定向用例；未重写备份 / 恢复 / 回滚机制，未改审计时序与软件回滚保留正文行为；未改生产 `app.py`，未开新写入口。
- 核验口径：按功能提交 `3cb0701` 下载 Raw，与 Git blob 导出对象逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。
- 结论：4 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 纳入核验文件（提交 `3cb0701`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/core/snapshot_backup.py` | 200 | 87496 | `d25d097c55314f0308b00cdcb035176e019d757ed6294dcc9e9b71b532b42449` | `349ed2ee2b0e2c6fd97595e09cb1d0b30ca0c289` | OK |
| `tests/test_d7_f5_backup_restore_rollback.py` | 200 | 98349 | `a372af8d2032fef49fa3ef64546bee83e94cbcbf571076d822358b8afe293e4d` | `a4d4c7c9129f63f6290171ea85f9bbc8189bb752` | OK |
| `docs/stage2d-impl_NCM2-F-4a-R5_清单条目中间目录逐级路径边界_交付说明.md` | 200 | 9174 | `2ae71924cd5bebd810253f0cbfcc7808eb1e524a98027d83e738777b7a088a21` | `4790cfd43afde380040c32ff3118ce025986d1b5` | OK |
| `docs/stage2d-impl_NCM2-F-4a-R5_清单条目中间目录逐级路径边界_测试记录.txt` | 200 | 2426 | `01ac7557fe03764a9b0f2a7860e2b60e2a77b4534d920455e073f38c95801131` | `7f2ce6d9fdea2b9e3cc31c016291af848c69945e` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 固定 SHA Raw 链接

- 源码：`https://raw.githubusercontent.com/loriYu/AO3Reader/3cb0701ea6a30e74f2f67fc5c3487ff6b44bd286/_tmp-ncm2-stage2d/ncm2/src/ncm2/core/snapshot_backup.py`
- 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/3cb0701ea6a30e74f2f67fc5c3487ff6b44bd286/_tmp-ncm2-stage2d/ncm2/tests/test_d7_f5_backup_restore_rollback.py`

## 核验留痕（Linux 隔离）

- 4a 定向 f5：140 passed（原 136 + 新增 4，35.85s）。
- 相关回归（F 段 + D6 审计，9 文件）：196 passed, 2 skipped（47.46s）。
- 全量：2525 passed, 17 skipped, 0 failed（703.48s）；17 skipped 为平台分支用例，数量与基线一致。
- 被测文件行数：源码 1823 行，测试 2444 行。

## 边界与未决项（沿用挂账，不在本轮解除）

- Windows 实机：未运行；junction/重解析点、D-WIN 1C-R1 继续独立挂账；未运行环境不得标记通过。
- 真实后端：未执行；未连真实 Cloudreve/WebDAV/S3，未用真实凭据，未做真实写删/迁移/清理；缤纷 S3 既有对象未触碰，小蓝维持隔离。
- 现有结果均为隔离 Mock / tmp_path + 符号链接探测接缝，不构成真实磁盘事故恢复、Windows 实机或生产回滚验收。
- 4b 收尾验收报告不提前生成；4c 程序版本标记 / 程序文件回滚仍被挂账①/UV-10 与部署专题阻断。

## 待复核声明

- 本批为 R5 修复提交，等待 ChatGPT 第六轮独立源码复核；复核通过前不宣布 4a 销账、不宣布 F 阶段或 NCM2.0 验收通过。
