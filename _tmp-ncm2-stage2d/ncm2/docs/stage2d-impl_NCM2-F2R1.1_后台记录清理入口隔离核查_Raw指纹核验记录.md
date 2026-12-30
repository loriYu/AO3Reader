# NCM2.0 F-2 R1.1 后台记录清理入口隔离核查 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `4431bbce9568936f7f42de82b8bd9eee981124a4`（F-2 R1 功能提交；E1/E2/E3/E4 与 F-1 已关闭）。
- 本批功能提交：`1081dbe587f04856203f8796359f4386cb2cba62`（短 SHA `1081dbe`；main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：仅在 `_FakeAudit` 增加 `mark_started_calls` 计数，并在两个审计 fail-closed 分支补断言（persisted=False 为 0、mark_started 失败为 1）；原 6 例测试全部保留；`src/ncm2` 业务逻辑、service 与装配链、生产 `app.py` 均未改动；未开放新的写入口。
- 核验口径：按 HEAD `1081dbe` 下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验，仅确认工作区干净。
- 结论：纳入核验的 1 个测试文件 Raw HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。本批台账 result.txt 未改动，沿用上一笔 F-2 R1 留证记录，不重复回填核验。

## 测试文件（提交 `1081dbe`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `tests/test_d7_f2_delete_record_action.py` | 200 | 9055 | `bad2cc1b851b7c564613843203400b2a16be5239e00afc9ff65902851f070f22` | `9b33631f881e6a5d35d282fc5279e39a46cbddf7` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 测试结果（Linux offscreen，本批提交后复跑）：本批测试 6 passed；任务 / 后台相关回归 60 passed；全量 2442 passed / 17 skipped / 0 failed（无新增用例，与 F-2 R1 基线一致；17 skipped 均为平台分支 Windows-only / Linux-only 用例）。
- 计数断言口径：persisted=False 分支 begin_calls=1、mark_started_calls=0、complete_calls=0；mark_started=False 分支 begin_calls=1、mark_started_calls=1、complete_calls=0；两分支主记录与事件 / 日志 / 结果三种子表删除前后快照保持原样。
- `delete_record` 尚未在 UI / 装配链暴露；本轮仅补隔离行为测试固化门禁，未接线、未开放新写入口。
- 未接真实云端、未使用真实凭据、未执行任何上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账修复 / 清理；缤纷 S3 继续暂停，既有对象未触碰；小蓝 Cloudreve/WebDAV 维持隔离；未启动 F/G 后续发布回滚验收；未重开 E1/E2/E3/E4 与 F-1。
- 挂账真实联调：真实 Cloudreve v4 / S3 链路、真实凭据与轮换、正式库 plain 凭据受控迁移（须隔离演练通过后单独批准）、Windows 本机实测（含 junction / 重解析点实机覆盖）、旧版 crypto.py 密文兼容性、后台定时 / 监控目录 / 拆分子任务入口、跨进程线性化继续挂账。
- 本批收口结论仍待 ChatGPT 独立源码复核；复核通过前不宣布 NCM 2.0 生产可用，不进入 F 发布与回滚验收后续项。
