# NCM2.0 F-5a R1.2 · 权限位测试跨平台 skip · Raw 指纹核验记录

- 本轮性质：5a 独立复核后的第三处定点补修；只改定向测试两个 POSIX 权限位用例的跨平台判定，扫描器 `dependency_boundary.py` 零改动；未触碰 F-4a、5b、5c、4b、4c。
- 功能提交：`149069f1da379ae2785821d1227c5295c048ccc6`（main，已 push）；台账修正轮：`5ff78bcb2f702546c6bb0a53062e9f431c78f20e`（仅 docs，源码 / 测试 blob 未变）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 核验口径：按功能提交 `149069f` 下载 Raw，与 Git blob 导出对象逐字节比对（HTTP 状态 / 字节数 / 行数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`；行数 = Raw blob 物理行（`wc -l` = `splitlines()` = 换行符计数），以固定 SHA Raw blob 实际内容为准。本记录自身 blob 不回填核验。
- 台账修正轮二次核验：源码 / 测试两个 `.py` 另经 curl 独立下载复核，HTTP 200、`content-length` 与 blob 字节一致、下载内容 SHA256 与 blob 匹配；行数仍为 403 / 474。独立复核在界面引用的 375 / 410 行未能在该 SHA 的 Raw 下载内容上复现，台账不采用该数值。
- 结论：4 个纳入核验文件 Raw 均为 HTTP 200，字节数、行数、SHA256、Git blob SHA 一致；`BAD 0`。扫描器 blob SHA 与 R1.1（`9c42f426…`）相同，证实本批扫描器未改动。

## 纳入核验文件（源码 / 测试取自功能提交 `149069f`；台账取自修正轮 `5ff78bcb`）

| 文件（项目内相对路径） | HTTP | 字节 | 行数 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/security/dependency_boundary.py` | 200 | 16194 | 403 | `3755374d97c21cc6d60db44eb9ed9caa9516dc56acac4a9c09b2dbbe3d539ece` | `9c42f4265a27035f8bc446f71315a58e14159cc9` | OK（零改动，blob 同 R1.1） |
| `tests/test_d_alpha_dependency_boundary.py` | 200 | 16355 | 474 | `0a1401bc32df749a563e323436225fbfce6486bcb80d3e02a155b326a129ca6c` | `b401ca3c0d6e2bab9d1f36e8bfa419ae76d6f3b7` | OK |
| `docs/stage2d-impl_NCM2-F-5a-R1.2_权限位测试跨平台skip_交付说明.md` | 200 | 6463 | 85 | `ccbd7e1f9ec231383cc9be88bbc4ac952cda6e0cfe64cc27e71126185a7ef157` | `f03b34659da221e60d1fd879c0f79d5cf7df883a` | OK |
| `docs/stage2d-impl_NCM2-F-5a-R1.2_权限位测试跨平台skip_测试记录.txt` | 200 | 4126 | 68 | `e53407aa1ecaa6f2583cb6f0a7ce9cbb1a31cafb9efd4f94f753075e8e0503dd` | `92ad68dbc325e8d9e3f763999d81d8d7023055f8` | OK |

> 源码 / 测试 blob 在台账修正轮（`5ff78bcb`）与功能提交（`149069f`）一致，零改动；两份台账指纹取自台账修正轮 `5ff78bcb`。

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。行数以 Raw blob 物理行（`wc -l` / `splitlines`）为准；复核方若在 GitHub 网页或其他代码视图看到的行号口径与本表略有出入，以本表 Raw 下载字节与 SHA256 核验值为准。

## 固定 SHA Raw 链接

- 扫描器（未改）：`https://raw.githubusercontent.com/loriYu/AO3Reader/149069f1da379ae2785821d1227c5295c048ccc6/_tmp-ncm2-stage2d/ncm2/src/ncm2/security/dependency_boundary.py`
- 定向测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/149069f1da379ae2785821d1227c5295c048ccc6/_tmp-ncm2-stage2d/ncm2/tests/test_d_alpha_dependency_boundary.py`
- 交付说明：`https://raw.githubusercontent.com/loriYu/AO3Reader/5ff78bcb2f702546c6bb0a53062e9f431c78f20e/_tmp-ncm2-stage2d%2Fncm2%2Fdocs%2Fstage2d-impl_NCM2-F-5a-R1.2_%E6%9D%83%E9%99%90%E4%BD%8D%E6%B5%8B%E8%AF%95%E8%B7%A8%E5%B9%B3%E5%8F%B0skip_%E4%BA%A4%E4%BB%98%E8%AF%B4%E6%98%8E.md`
- 测试记录：`https://raw.githubusercontent.com/loriYu/AO3Reader/5ff78bcb2f702546c6bb0a53062e9f431c78f20e/_tmp-ncm2-stage2d%2Fncm2%2Fdocs%2Fstage2d-impl_NCM2-F-5a-R1.2_%E6%9D%83%E9%99%90%E4%BD%8D%E6%B5%8B%E8%AF%95%E8%B7%A8%E5%B9%B3%E5%8F%B0skip_%E6%B5%8B%E8%AF%95%E8%AE%B0%E5%BD%95.txt`

## 测试读数（Linux 隔离实测）

- 5a 定向：28 passed, 0 failed（1.38s）。
- 相关回归（16 文件）：388 passed, 4 skipped, 0 failed（43.75s）。
- 全量：2536 passed, 17 skipped, 0 failed（674.64s）。

## 环境与边界

- Linux 隔离：上述读数在 Linux offscreen 隔离库 / tmp_path / 内存 Mock 内取得；扫描器纯 AST 解析，无平台相关 API。
- Windows 实机：本轮未运行，继续挂账（含 junction / reparse point）；测试源码层已把非 POSIX 权限位路径改为明确 skip，但 Windows 实机回归仍以真机结果为准，Linux 结果不替代。
- 真实后端：未连接，无真实云端 / 远端验收；缤纷 S3 暂停，小蓝维持冻结边界。
- 本记录为只读留痕，不替代 ChatGPT 独立复核；复核通过前不宣布 5a 通过，不进入 5b / 4b / 4c，不宣布 F 阶段或 NCM2.0 验收完成。
