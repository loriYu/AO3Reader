# NCM2.0 E3 云端删除 · 候选分流与批量执行通道 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `ae5ec2272ccb533817bf18c291949f278b7960af`（D-WIN 1C-R1 台账回填；E3 主体 + R1/R2 已在 main）。
- 本批功能提交：`61fc994869411a7769a7ae73121b59fbdb3995e4`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：7 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致；`BAD 0`。

## 台账与源码 / 测试文件（提交 `61fc994`）

| 文件（项目内相对路径） | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/cloud/__init__.py` | 200 | 4723 | 4723 | 4723 | `408dfc9fed13` | OK |
| `src/ncm2/cloud/delete_model.py` | 200 | 12163 | 12163 | 12163 | `95b87ad8cced` | OK |
| `src/ncm2/cloud/delete_service.py` | 200 | 35414 | 35414 | 35414 | `d554580a949f` | OK |
| `src/ncm2/cloud/delete_handler.py` | 200 | 3535 | 3535 | 3535 | `07eca7d7efe9` | OK |
| `src/ncm2/ui/app.py` | 200 | 16827 | 16827 | 16827 | `9e579d467005` | OK |
| `tests/test_d7_e3_delete_handler.py` | 200 | 10920 | 10920 | 10920 | `14692a37d521` | OK |
| `docs/stage2d-impl_D7-批次E3_候选分流与批量执行_result.txt` | 200 | 13489 | 13489 | 13489 | `f34cdc3f1c0a` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 测试结果：E3 定向 53 passed / 0 failed（服务层既有 46 + 本轮新增 7）；E1/E2 回归 81 passed / 0 failed；D 批次生产门禁 40 passed / 0 failed；全量 2416 passed / 17 skipped / 0 failed。
- 本批为隔离内存替身闭环；隔离测试通过不代表真实后端验收完成。
- 未接真实云端、未使用真实凭据、未执行任何上传 / 覆盖 / 删除 / 迁移 / 清理；缤纷 S3 继续暂停，既有对象未触碰；小蓝 Cloudreve/WebDAV 维持现有隔离策略；未解除生产写门禁；未启动 E4/F；未混入 D-WIN 1C-R1。
- 挂账真实联调：真实 Cloudreve v4 / S3 删除协议、远端内部重复去重与远端损坏判定、本地回收站 / 待删区 / 待删队列语义拆分、彻底删除 / 清空 / 批量清除入口、真实网络错误分类与平台实机验收继续挂账。
- 本轮补齐项仍待 ChatGPT 独立源码复核，复核通过前不宣布生产可用。
