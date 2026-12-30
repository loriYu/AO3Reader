# NCM2.0 D-WIN 批次1A · Windows 测试平台分支修正 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `6ae260c2b70a5310556b123afb7f07077515832a`（本地与 origin/main 平齐）；固定业务基线 `187313be4e2c7be64955b1cfcf20fa1ad0ad11e9`（commit 对象存在）。
- 本批功能提交：`7a5f872ade1c2606407cd825a412a440f7aacdff`（main，已 push）；push 后 `origin/main` = `7a5f872…`（本地 HEAD 与远端平齐，无未推送差异）。
- 核验口径：按 commit SHA 固定 URL 下载 Raw，与本地工作区文件 `cmp` 逐字节比对（实际字节 / SHA256 前 12 位）；不按分支名取 URL（规避 CDN 缓存滞后）。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：10 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致，`cmp` 逐字节 IDENTICAL；`BAD 0`。

## 测试文件（功能提交 `7a5f872`）

| 文件（项目内相对路径） | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | blob SHA | 比对 |
|---|---|---|---|---|---|---|
| `tests/symlink_seam.py` | 200 | 1991 | 1991 | `ea65fd6e253b` | `668ea2c3fe9f992d364f7bdb85c80b9490ce6f2c` | OK |
| `tests/test_b2b2_identify_service.py` | 200 | 23483 | 23483 | `a02dd1e768a5` | `db765e77d77ac185ef8a3bbb47738c5578a77cea` | OK |
| `tests/test_config_trial_isolation.py` | 200 | 10957 | 10957 | `830d8c776633` | `69a6ef29e18e5d7afeef84a2a286e2dadaf9cafb` | OK |
| `tests/test_d6_audit_service.py` | 200 | 20060 | 20060 | `5aff862afa7f` | `128c79ea01d4bb3695d1ce663cbee4654c799f7d` | OK |
| `tests/test_d7_f5_backup_restore_rollback.py` | 200 | 73894 | 73894 | `67ba0e8a62f2` | `31062fa4e93b3e91e580e2b3f71c86450152eab5` | OK |
| `tests/test_detail_preview_ui.py` | 200 | 12742 | 12742 | `0cd8652c71ad` | `18532fc285fa03894a45bdd96fb69caf2aa15c8c` | OK |
| `tests/test_ingest_pipeline.py` | 200 | 21391 | 21391 | `e602afe596c6` | `eb9f194942bf84a1bf1c4a2d2cb2382a7569ee16` | OK |
| `tests/test_source_policy_wide.py` | 200 | 7801 | 7801 | `8dc618c6e616` | `6bbe83e01ce8160148f32c6eefbe676d7964051f` | OK |
| `tests/test_ui_trial_import_loop.py` | 200 | 15132 | 15132 | `899ee6f336ea` | `45f3eee66dcad011c404303f4aacad87a6d0f247` | OK |
| `tests/test_uv7a_cross_process.py` | 200 | 26232 | 26232 | `c090478f0c1a` | `8a8c00f5d854acac549524ad5160c8f81784fb1b` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 本批改动范围与留痕

- 只改 `tests/`；`src/`、验收脚本 `scripts/` 未动；业务安全策略、授权、审计持久化、PathGuard、fail-closed 规则未改。
- 新增公共接缝 `tests/symlink_seam.py::create_symlink_or_skip`：实测创建符号链接能力；特权不足（WinError 1314 / EPERM / EACCES）`pytest.skip` 并记录 winerror/errno 原因；`FileExistsError`、非法参数等非权限错误不吞，照常上抛；有权限时真实创建链接后继续守卫断言。
- A 簇 11 例 symlink 用例接入 seam；守卫拒绝 / 允许断言原样保留，未把未执行用例记 PASS。
- B 簇 uv7a 跨进程 fixture/worker：POSIX 0o600 独占断言仅非 Windows 平台生效；秘密文件仍随机生成、写出、可读、内容匹配校验保留；未整体 skip 权限检查。Windows ACL/DACL 源码适配留独立批次。
- C 簇 5 例审计用例：win32 分支断言 journal 不可用时 fail-closed（`persisted=False / medium=unavailable / intent_id="" / mark_started=False`），不伪造持久化成功、不用内存日志替代持久审计；Linux 原断言保留。
- D 簇 file:// URL：断言改用 `QUrl.fromLocalFile(...).toString()` 规范化后比较；未改动 `QUrl.fromLocalFile` 业务逻辑。
- 定向执行环境为 Linux（Python 3.12 / pytest 9.2 / offscreen）：Linux 分支路径回归通过；win32 分支行为靠静态对照与既有同构先例确认，Windows 本机 AST 与实测需在 Windows 环境复核。
- 未连真实云端、未使用真实凭据、未触碰 N1 正式库 / 正式资料、既有隔离库 `F:\NCM\data_ncm2` 与真实 trial 库；未打开 / 读取 / 复制 / 覆盖 / 删除既有 `ncm2_signing.bin` 与 trial db；未清理历史失败现场；未启动 E3 / E4。
- 未在本批处理：B 簇 FileFallback ACL 源码适配（1B）；E 簇 signing Store DID NOT RAISE 与 UNVERIFIED 守门口径（1C）；C 簇 Windows 兜底载体取舍（1C 决策）。
