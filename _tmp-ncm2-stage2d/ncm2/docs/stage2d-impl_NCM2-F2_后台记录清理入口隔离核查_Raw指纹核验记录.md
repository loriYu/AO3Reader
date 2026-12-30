# NCM2.0 F-2 后台记录清理入口隔离核查 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `e0a70f677e3bae6208d2393f5ffa8b38e886f097`（F-1 Raw 留证；E1/E2/E3/E4 与 F-1 已关闭）。
- 本批功能提交：`e7ab0ad990c4dd9a805ad11d34b648327350a38e`（短 SHA `e7ab0ad`；main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：对既有 `TaskActionService.delete_record` 单条记录清理入口补齐隔离行为测试（未结束拒绝 / 审计缺失 fail-closed / 闭环留痕）；`src` 业务逻辑、service 与装配链、生产 `app.py` 均未改动；未开放新的写入口。
- 核验口径：按 HEAD `e7ab0ad` 下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验，仅确认工作区干净。
- 结论：2 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 源码 / 测试 / 台账文件（提交 `e7ab0ad`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `tests/test_d7_f2_delete_record_action.py` | 200 | 4525 | `638e0eb2b5b4ba409089ceed17f332ad99d894d2774e809bb83458738bde7f3f` | `124d42704f8f2ac9caa9beb63cdb8355a43e18cb` | OK |
| `docs/stage2d-impl_NCM2-F2_后台记录清理入口隔离核查_result.txt` | 200 | 6420 | `4ea9f224c314244ec29bad2d19521cbdcb40297f98427aa7387335ca6285256a` | `1cddbc27e54e8017a8df7e3c4b774984df2be745` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 测试结果（Linux offscreen，本批提交后复跑）：本批新测试 4 passed；任务 / 后台相关回归 58 passed；全量 2440 passed / 17 skipped / 0 failed（17 skipped 均为平台分支 Windows-only / Linux-only 用例；全量较基线 2436 增 4 例为本批新测试）。
- 补充核对：UV-9 依赖边界静态扫描器 `src/ncm2/security/dependency_boundary.py` + `tests/test_d_alpha_dependency_boundary.py` 20 例、绕过路径四查 `tests/test_g0_d5_10_write_bypass_four_check.py` 5 例，合计 27 passed；该项隔离实现已有，待独立复核，未自行销账。
- `delete_record` 尚未在 UI / 装配链暴露；本轮仅补隔离行为测试固化门禁，未接线、未开放新写入口。
- 未接真实云端、未使用真实凭据、未执行任何上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账修复 / 清理；缤纷 S3 继续暂停，既有对象未触碰；小蓝 Cloudreve/WebDAV 维持隔离；未启动 F/G 后续发布回滚验收；未重开 E1/E2/E3/E4 与 F-1。
- 挂账真实联调：真实 Cloudreve v4 / S3 链路、真实凭据与轮换、正式库 plain 凭据受控迁移（须隔离演练通过后单独批准）、Windows 本机实测（含 junction / 重解析点实机覆盖）、旧版 crypto.py 密文兼容性、后台定时 / 监控目录 / 拆分子任务入口、跨进程线性化继续挂账。
- 本批收口结论仍待 ChatGPT 独立源码复核；复核通过前不宣布 NCM 2.0 生产可用，不进入 F 发布与回滚验收后续项。
