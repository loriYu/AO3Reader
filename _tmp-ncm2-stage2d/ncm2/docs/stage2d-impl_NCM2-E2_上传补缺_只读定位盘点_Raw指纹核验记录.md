# NCM2.0 E2 上传补缺只读定位盘点 · Raw 指纹核验记录

- 基线 HEAD：`c6d0d93c658387a508d7fa60433a625ca6f14f0c`（E1 完成度核对 Raw 留证提交）。
- 本批文档提交：`97becffe5696bbb4d165c0c6ca131d7ec61dfe8f`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：2 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致；`ALL OK: True`，BAD 0。

## 台账与报告文件（提交 `97becff`）

| 文件（项目内相对路径） | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-E2_上传补缺_只读定位盘点.md` | 200 | 20892 | 20892 | 20892 | `aa4f0be9fe6a` | OK |
| `docs/stage2d-impl_NCM2-E2_上传补缺_只读定位盘点_记录.txt` | 200 | 4919 | 4919 | 4919 | `9a2d329d749e` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 本轮为只读定位盘点，未改源码 / 测试 / DB 结构；测试读数：E2 定向 30 passed / 0 failed；相关回归 567 passed / 2 skipped / 1 failed（既有并发时序用例，单独复跑通过，全量未复现）；全量 2383 passed / 4 skipped / 0 failed。
- 口径区分：隔离单元反例 ≠ 内存 mock 回归 ≠ 隔离 HTTP 协议层 ≠ 真实后端验收；本轮未做真实后端验收。
- 未接真实云端、未使用真实凭据、未执行任何写操作；缤纷 S3 继续暂停；小蓝 S4 暂停守卫保持生效；未解除生产写门禁；未启动 E3/E4。
- E2 主要缺口：真实上传传输、调度对接、冲突确认、重试与进度取消；真实后端协议与联调归后置准入；开工前需先定调度形态与覆盖补传是否复用 ConfirmService 两项口径。
