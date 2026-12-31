# NCM2.0 F-5a R1 · scan_tree 根目录 fail-closed · Raw 指纹核验记录

- 本轮性质：5a 独立复核后的定点修复；`src/ncm2/` 仅改 `dependency_boundary.py`，`tests/` 仅改 `test_d_alpha_dependency_boundary.py`；未触碰 F-4a、5b、5c、4b、4c。
- 功能提交：`b75be201693468412a43500b21bff43ec15145d7`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 核验口径：按功能提交 `b75be20` 下载 Raw，与 Git blob 导出对象逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。
- 结论：4 个纳入核验文件 Raw 均为 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 纳入核验文件（提交 `b75be20`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/security/dependency_boundary.py` | 200 | 14857 | `494da0ec7879438feb34ca9dbb6350030d8d79a851eb0d323878cfd3703615f8` | `4decbc838206ffe5229d2fda1ecd86af8b68c3e3` | OK |
| `tests/test_d_alpha_dependency_boundary.py` | 200 | 15122 | `05b6c1f4b76d3f69910110e14d9dd549856361bc793b0c1fad47ce0507e0e38c` | `9738cb58286a4845590632b351395860cfb1aa2a` | OK |
| `docs/stage2d-impl_NCM2-F-5a-R1_scan_tree根目录fail-closed_交付说明.md` | 200 | 7056 | `7e03af9401d6f8bec6f71a979b981af3576217ae3c4262052615d1c5c88622b3` | `93c44fcb7ebf18a727ffe4293980fb6c9b3e7468` | OK |
| `docs/stage2d-impl_NCM2-F-5a-R1_scan_tree根目录fail-closed_测试记录.txt` | 200 | 3841 | `18b8ba15408a1e80187dd2390379f07d9589b3e72072b80d28d2d86d6510b2f9` | `59e9f43df68b5fd3d06b340e7529a4a0083956cc` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 固定 SHA Raw 链接

- 扫描器：`https://raw.githubusercontent.com/loriYu/AO3Reader/b75be201693468412a43500b21bff43ec15145d7/_tmp-ncm2-stage2d/ncm2/src/ncm2/security/dependency_boundary.py`
- 定向测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/b75be201693468412a43500b21bff43ec15145d7/_tmp-ncm2-stage2d/ncm2/tests/test_d_alpha_dependency_boundary.py`
- 交付说明：`https://raw.githubusercontent.com/loriYu/AO3Reader/b75be201693468412a43500b21bff43ec15145d7/_tmp-ncm2-stage2d%2Fncm2%2Fdocs%2Fstage2d-impl_NCM2-F-5a-R1_scan_tree%E6%A0%B9%E7%9B%AE%E5%BD%95fail-closed_%E4%BA%A4%E4%BB%98%E8%AF%B4%E6%98%8E.md`
- 测试记录：`https://raw.githubusercontent.com/loriYu/AO3Reader/b75be201693468412a43500b21bff43ec15145d7/_tmp-ncm2-stage2d%2Fncm2%2Fdocs%2Fstage2d-impl_NCM2-F-5a-R1_scan_tree%E6%A0%B9%E7%9B%AE%E5%BD%95fail-closed_%E6%B5%8B%E8%AF%95%E8%AE%B0%E5%BD%95.txt`

## 测试读数（Linux 隔离实测）

- 5a 定向：27 passed, 0 failed（1.03s）。
- 相关回归（16 文件）：387 passed, 4 skipped, 0 failed（25.07s）。
- 全量：2535 passed, 17 skipped, 0 failed（314.02s）。

## 环境与边界

- Linux 隔离：上述读数在 Linux offscreen 隔离库 / tmp_path / 内存 Mock 内取得；扫描器纯 AST 解析，无平台相关 API。
- Windows 实机：本轮未运行，继续挂账（含 junction / reparse point），Linux 结果不替代 Windows 验收。
- 真实后端：未连接，无真实云端 / 远端验收；缤纷 S3 暂停，小蓝维持冻结边界。
- 本记录为只读留痕，不替代 ChatGPT 独立复核；复核通过前不宣布 5a 通过，不进入 5b / 4b / 4c，不宣布 F 阶段或 NCM2.0 验收完成。
