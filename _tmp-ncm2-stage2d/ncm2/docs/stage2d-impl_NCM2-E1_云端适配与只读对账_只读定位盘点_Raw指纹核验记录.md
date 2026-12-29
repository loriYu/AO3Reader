# NCM2-E1 云端适配与只读对账 · 只读定位盘点 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `38b0a750312b3ad95f4af63147ca7322fea467d7`（UV-7B-IMPL 收口留证记录提交）。
- 本批台账（文档）提交：`61e4b819f831d79e9c92a27b7af03b6b6aec7565`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。本记录自身 blob 不回填核验，仅确认 200 可达与工作区干净。
- 结论：2 个台账文件 Raw 均 HTTP 200，字节数与 SHA256 一致；`ALL OK: True`，BAD 0。

## 台账文档（提交 `61e4b81`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-E1_云端适配与只读对账_只读定位盘点.md` | 200 | 18820 | 18820 | 18820 | `1106740fbad7` | OK |
| `docs/stage2d-impl_NCM2-E1_云端适配与只读对账_只读定位盘点_记录.txt` | 200 | 2999 | 2999 | 2999 | `506f3080f74b` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 本轮为方案只读盘点，未改业务源码、未改测试；无生产源码 / 测试文件纳入本批提交。
- 测试基线（开工对照基准）：E1 定向 42 passed / 0 failed；相关回归 287 passed / 2 skipped / 0 failed；全量 2338 passed / 4 skipped / 0 failed。
- 未接云端、未接触 N1 正式库、正式资料目录或真实备份；缤纷 S3 继续暂停；未解除生产写门禁；未启动 E2/E3/E4；未授予 E1–E4 额外开发或执行许可。
- Windows / macOS 行为未实测，结论不冒充实机验收。
