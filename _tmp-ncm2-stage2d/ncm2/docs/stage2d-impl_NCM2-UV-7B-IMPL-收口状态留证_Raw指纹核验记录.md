# NCM2-UV-7B-IMPL 收口状态留证 · Raw 指纹核验记录

- 父提交（R6 Raw 留证）：`725a3e1d3d752d1bd1d44ba521dbd1da4646347f`。
- 本批文档提交：`fc1024845740622fea923d3bde5737cd967f0df1`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<tracked>` 导出的 Git blob 逐字节比对（HTTP 状态 / 实际字节 / SHA256 前 12 位）；中文路径 RFC 3986 百分号编码，请求头 `Cache-Control: no-cache`。
- 远端跟踪路径前缀：`_tmp-ncm2-stage2d/ncm2/`（下表“文件”列为项目内相对路径，Raw URL 实际带此前缀）。
- 结论：下列 1 个文件 Raw HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`fc10248`），无未推送差异。

## 文档（提交 `fc10248`）

| 文件 | HTTP | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-UV-7B-IMPL-收口状态留证与后续事项挂账.md` | 200 | 6978 | 6978 | `3976691fe382` | OK |

## 固定 SHA 链接（main 分支，提交 `fc10248`）

- 远端仓库：`https://github.com/loriYu/AO3Reader`，分支 `main`。
- 源码 Raw 前缀：`https://raw.githubusercontent.com/loriYu/AO3Reader/main/_tmp-ncm2-stage2d/ncm2/`（中文文件名需百分号编码）。

## 范围留痕

- 本批仅新增收口状态留证文档；源码零改动，未改 `context.py`、`ui/app.py`、`security/` 及任何业务服务。
- UV-7B-IMPL R1–R6 已通过 ChatGPT 独立复核关闭；UV-7 实机验收缺口（Windows DPAPI / D-WIN C1–C4、Linux Secret Service、macOS Keychain 未实现）、UV-10 生产权威授权来源、跨机器 / 多端同步、网络分区一致性、悬挂 issued 回收、跨进程模式状态实时刷新继续挂账。
- 未连 N1 正式库 / 正式目录 / 真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 暂停；未启动 E1–E4 真实写链路；未解除生产写门禁。
- 下一项既定专题定位为 E1 云端适配与只读对账（真实只读传输前先做只读定位盘点），本轮未开工。
