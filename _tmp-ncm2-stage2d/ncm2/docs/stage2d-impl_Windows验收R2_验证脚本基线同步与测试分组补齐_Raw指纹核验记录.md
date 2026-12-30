# NCM2.0 Windows 实机验收准备 R2 · 验证脚本基线同步与测试分组补齐 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `187313be4e2c7be64955b1cfcf20fa1ad0ad11e9`（E2 R1 Raw 留证提交，本地与 origin/main 平齐）。
- 本批功能提交：`3d375283f45aa22ed81a75372cfa23ee382a3b05`（main，已 push）；交付报告 / 记录台账提交：`e62d56f96f913e5060d1a009b46a6f65edda581d`（main，已 push）。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：4 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致；`BAD 0`。

## 台账与脚本 / 文档文件（功能提交 `3d37528`，文档提交 `e62d56f`）

| 文件（项目内相对路径） | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `scripts/Run-WindowsVerify.ps1` | 200 | 32877 | 32877 | 32877 | `377da3cf6633` | OK |
| `scripts/check_windows_script_static.py` | 200 | 21444 | 21444 | 21444 | `85ec79050c52` | OK |
| `docs/stage2d-impl_Windows验收R2_验证脚本基线同步与测试分组补齐.md` | 200 | 13902 | 13902 | 13902 | `6664e79745be` | OK |
| `docs/stage2d-impl_Windows验收R2_验证脚本基线同步与测试分组补齐_记录.txt` | 200 | 4924 | 4924 | 4924 | `982b995cb609` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 静态检查（`check_windows_script_static.py`，Windows 普通用户会话）：退出码 0，全部 [PASS]；A1 基线 `187313be…` 通过；A2 分组 158/158，缺失 `[]`、多余 `[]`；三脚本 AST 0 parse errors。
- 隔离行为回归（`test_windows_verify_isolation.ps1`）：`PASS=253 FAIL=0 SKIP=9`，回归退出码 0。W1 两个 [FAIL] 为故障注入替身预期用例（T3 恢复失败、T4 清理失败），非真实回归失败。
- 分组：G0 32 / G1 88 / G2 6 / G3 4 / G4 30，唯一 158；跨组重叠 2；G5 全量兜底。
- 本批只改验收工具链脚本，未改业务源码；静态 / 隔离回归结果不冒充 Windows / NTFS 实机业务验收；本机业务依赖 venv 与完整业务 pytest 尚未跑过。
- Symlink：本机无特权，如实 SKIP（未 mock）；Junction 真实创建并拒绝通过。DPAPI 后端 `IMPLEMENTED_LIVE_UNVERIFIED`，未实机验收，不得标记通过。
- 未连真实云端、未使用真实凭据、未触碰 N1 正式库 / 正式资料、未触碰 `F:\NCM\data_ncm2` 与 trial 库；未执行上传 / 覆盖 / 删除 / 迁移 / 清理；缤纷 S3 暂停；小蓝 S4 暂停守卫保持；生产写门禁未解除；未启动 E3 / E4。
- 挂账：本机业务依赖 venv 建装与完整业务 pytest Windows/NTFS 实跑；DPAPI 实机密封 / 解封复测；symlink 特权环境实测；真实后端联调；docs 历史台账与冻结附件包旧基线回填。
