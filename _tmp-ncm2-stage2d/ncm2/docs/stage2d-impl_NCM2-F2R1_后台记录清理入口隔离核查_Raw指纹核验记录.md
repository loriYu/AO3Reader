# NCM2.0 F-2 R1 后台记录清理入口隔离核查 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `96dd0552972f76c4db4c82537ccf9aada2d44ad3`（F-2 首版 Raw 留证；E1/E2/E3/E4 与 F-1 已关闭）。
- 本批功能提交：`4431bbce9568936f7f42de82b8bd9eee981124a4`（短 SHA `4431bbc`；main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：按独立复核意见，为 `delete_record` 成功路径补查 TaskEvent / TaskLog / TaskResult 三种子表清理，并补 persisted=False、mark_started=False 两个审计 fail-closed 独立分支（受控 stub 审计，不连真实审计外部系统）；`src/ncm2` 业务逻辑、service 与装配链、生产 `app.py` 均未改动；未开放新的写入口。
- 核验口径：按 HEAD `4431bbc` 下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验，仅确认工作区干净。
- 结论：2 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 源码 / 测试 / 台账文件（提交 `4431bbc`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `tests/test_d7_f2_delete_record_action.py` | 200 | 8900 | `42fe4f42afca535084754d0a28cd972ce10addadbe1a786a0c433a9ceb178de3` | `1ab5ed91f5ea1b5b3c92a27fb1c9426a54f00157` | OK |
| `docs/stage2d-impl_NCM2-F2_后台记录清理入口隔离核查_result.txt` | 200 | 7147 | `58d707196f78b5f042d1d301ea51624565f96843aa93d12ad1d256a0929e946c` | `cae1052b5f866985bb424e4ac44d247ce5e21ac4` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 测试结果（Linux offscreen，本批提交后复跑）：本批测试 6 passed；任务 / 后台相关回归 60 passed；全量 2442 passed / 17 skipped / 0 failed（17 skipped 均为平台分支 Windows-only / Linux-only 用例；全量较 F-2 首版基线 2440 增 2 例为本 R1 新增）。
- 成功用例删除前显式补日志，确保事件 / 日志 / 结果三种子表均有行；删除后分别查询三种子表，断言该 task_id 行数均为 0，另一条未结束任务及其子表行保留、未被触碰。
- persisted=False 与 mark_started=False 两分支：任务主记录与三种子表删除前后快照一致，不发生删除副作用；不进入启动 / 闭环环节（complete_calls=0）。
- `delete_record` 尚未在 UI / 装配链暴露；本轮仅补隔离行为测试固化门禁，未接线、未开放新写入口。
- 未接真实云端、未使用真实凭据、未执行任何上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账修复 / 清理；缤纷 S3 继续暂停，既有对象未触碰；小蓝 Cloudreve/WebDAV 维持隔离；未启动 F/G 后续发布回滚验收；未重开 E1/E2/E3/E4 与 F-1。
- 挂账真实联调：真实 Cloudreve v4 / S3 链路、真实凭据与轮换、正式库 plain 凭据受控迁移（须隔离演练通过后单独批准）、Windows 本机实测（含 junction / 重解析点实机覆盖）、旧版 crypto.py 密文兼容性、后台定时 / 监控目录 / 拆分子任务入口、跨进程线性化继续挂账。
- 本批收口结论仍待 ChatGPT 独立源码复核；复核通过前不宣布 NCM 2.0 生产可用，不进入 F 发布与回滚验收后续项。
