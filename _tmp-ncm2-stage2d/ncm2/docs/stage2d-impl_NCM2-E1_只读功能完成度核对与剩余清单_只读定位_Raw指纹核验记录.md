# NCM2.0 E1 只读功能完成度核对与剩余清单 · Raw 指纹核验记录

- 基线 HEAD：`32aa7f04726793fed1ef293efb4e4097884e1060`（E1 R4 Raw 指纹核验记录提交）。
- 本批文档提交：`12e798deb587f024718e8c8476748f79349a63ab`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：2 个纳入核验文件 Raw 均 HTTP 200，字节数与 SHA256 一致；`ALL OK: True`，BAD 0。

## 台账与报告文件（提交 `12e798d`）

| 文件（项目内相对路径） | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-E1_只读功能完成度核对与剩余清单_只读定位.md` | 200 | 23293 | 23293 | 23293 | `f6d17406fc2b` | OK |
| `docs/stage2d-impl_NCM2-E1_只读功能完成度核对与剩余清单_只读定位_记录.txt` | 200 | 4201 | 4201 | 4201 | `3611c343d549` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 本轮为只读定位盘点，未改源码 / 测试 / DB 结构；测试读数：E1 定向 87 passed / 0 failed；相关回归 542 passed / 2 skipped / 0 failed；全量 2383 passed / 4 skipped / 0 failed。
- 口径区分：隔离单元反例 ≠ 内存 mock 回归 ≠ 隔离 HTTP 协议层 ≠ 真实后端验收；本轮未做真实后端验收。
- 未接真实云端、未使用真实凭据、未执行任何写操作；缤纷 S3 继续暂停；小蓝 S4 暂停守卫保持生效；未解除生产写门禁；未启动 E2/E3/E4。
- 真实后端联调项（Cloudreve 接口、S3 SigV4 签名与 XML、Vault happy path、真实网络分类、远端哈希能力、能力位探测）继续挂账，单独准入后启动；Vault 挂载归 E4。
