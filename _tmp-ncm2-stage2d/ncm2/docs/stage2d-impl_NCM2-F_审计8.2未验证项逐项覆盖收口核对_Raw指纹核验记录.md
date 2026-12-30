# NCM2.0 F 段审计 8.2 未验证项逐项覆盖收口核对 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `e42229e8ba4daaeba5774947d778dfcec8c9a922`（F-2 R1.1 已关闭；E1/E2/E3/E4、F-1、F-2 经独立复核关闭）。
- 本批功能提交：`c69f05ab37585bd60d0ba9b274369b65896e961c`（短 SHA `c69f05a`；main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：纯文档收口核对——回填旧版审计 8.2 五类未验证项在现行 NCM2.0 隔离测试中的覆盖落点与挂账标记；`src/ncm2` 与 `tests/` 零改动，未新增测试用例，不重开 E1–E4 / F-1 / F-2。
- 核验口径：按 HEAD `c69f05a` 下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验，仅确认工作区干净。
- 结论：1 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 台账文件（提交 `c69f05a`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-F_审计8.2未验证项逐项覆盖收口核对_result.txt` | 200 | 14273 | `c5aa61d6ca0d88456c72d9c63c7a10c4403d50988ca88dcd73df9909464a08f2` | `d3e45628dc027df6d4668229a21206fa84b8d497` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 测试结果（Linux offscreen，本批提交后复跑）：F 段定向 110 passed；E 段 + 安全三类定向 179 passed；D5/D6/D7 批次相关回归 241 passed / 2 skipped（2 skipped 为 Windows 目录同步缺口 fail-closed 专用路径，平台分支）；全量 2442 passed / 17 skipped / 0 failed（17 skipped 均为平台分支 Windows-only / Linux-only 用例）。
- 本批未改业务源码与测试：审计 8.2 五类（隔离环境运行 / 真实云端连通 / 并发幂等 / 备份损坏恢复 / 后台自动行为）逐项映射到现行隔离测试落点；真实远端、真实损坏、未实现后台类别、跨进程线性化等仍按 UV-2/3/4/5/6/7/10 与 OI-4/OI-6b 挂账标记，未写成已验收。
- 未接真实 Cloudreve / WebDAV / S3；未使用真实凭据；未执行任何上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账修复 / 清理；缤纷 S3 既有对象未触碰；小蓝 Cloudreve/WebDAV 维持隔离；未启动 F5 发布与回滚验收；未混入 D-WIN 批次；未重开 E1–E4 / F-1 / F-2。
- 挂账继续保留：UV-1 真实历史 Schema 兼容；UV-2 真实云端连通与上传核验补缺；UV-3 真实删除远端演练；UV-4 Vault 真实凭据演练；UV-5 真实备份损坏恢复；UV-6 后台未实现入口类别；UV-7 跨进程 / 跨机器线性化；UV-8 FTS / 百万级性能；UV-9 依赖边界静态专项（隔离实现已有，待独立复核）；UV-10 生产可信链端到端；Windows 本机实测（含 junction / 重解析点实机覆盖）；旧版 crypto.py 密文兼容性；RAR / 7z / EPUB / MOBI / PDF / AZW 继续 unsupported。
- 本批收口核对结论待 ChatGPT 独立源码复核；复核通过前不宣布 F 批次或 NCM2.0 正式验收通过，不进入 F 发布与回滚验收后续项，不新增 D8 / G 类工作。
