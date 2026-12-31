# NCM2.0 F-5a R1.1 · 递归子目录枚举 fail-closed · Raw 指纹核验记录

- 本轮性质：5a 独立复核后的第二处定点补修；`src/ncm2/` 仅改 `dependency_boundary.py`，`tests/` 仅改 `test_d_alpha_dependency_boundary.py`；未触碰 F-4a、5b、5c、4b、4c。
- 功能提交：`1ede19db0324bc4dabf39333ccdc60e3ebbf7550`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 核验口径：按功能提交 `1ede19d` 下载 Raw，与 Git blob 导出对象逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。
- 结论：4 个纳入核验文件 Raw 均为 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 纳入核验文件（提交 `1ede19d`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/security/dependency_boundary.py` | 200 | 16194 | `3755374d97c21cc6d60db44eb9ed9caa9516dc56acac4a9c09b2dbbe3d539ece` | `9c42f4265a27035f8bc446f71315a58e14159cc9` | OK |
| `tests/test_d_alpha_dependency_boundary.py` | 200 | 16101 | `40adb5f230985aa00ceafdf84cc0aa3320199d73856cf1e1086a306c537efabc` | `902f85833102385359a6eaea09c9a18224ffa2c3` | OK |
| `docs/stage2d-impl_NCM2-F-5a-R1.1_递归子目录枚举fail-closed_交付说明.md` | 200 | 7389 | `4411b600ac95b9d5f343626e7506d4fa06b6b2bd6f3762e1dff34ea2c18334e9` | `eed3e4cccc4f21f4886ce5ab4fb0dffaa5d87dd0` | OK |
| `docs/stage2d-impl_NCM2-F-5a-R1.1_递归子目录枚举fail-closed_测试记录.txt` | 200 | 3955 | `925abd09ddc750b2e18bb5a48c1e78b492b5f2f3293fb065ffa5667c6933e664` | `e046e44fe7c2a4a7d3eeefa14d1e1e3ead52600a` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 固定 SHA Raw 链接

- 扫描器：`https://raw.githubusercontent.com/loriYu/AO3Reader/1ede19db0324bc4dabf39333ccdc60e3ebbf7550/_tmp-ncm2-stage2d/ncm2/src/ncm2/security/dependency_boundary.py`
- 定向测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/1ede19db0324bc4dabf39333ccdc60e3ebbf7550/_tmp-ncm2-stage2d/ncm2/tests/test_d_alpha_dependency_boundary.py`
- 交付说明：`https://raw.githubusercontent.com/loriYu/AO3Reader/1ede19db0324bc4dabf39333ccdc60e3ebbf7550/_tmp-ncm2-stage2d%2Fncm2%2Fdocs%2Fstage2d-impl_NCM2-F-5a-R1.1_%E9%80%92%E5%BD%92%E5%AD%90%E7%9B%AE%E5%BD%95%E6%9E%9A%E4%B8%BEfail-closed_%E4%BA%A4%E4%BB%98%E8%AF%B4%E6%98%8E.md`
- 测试记录：`https://raw.githubusercontent.com/loriYu/AO3Reader/1ede19db0324bc4dabf39333ccdc60e3ebbf7550/_tmp-ncm2-stage2d%2Fncm2%2Fdocs%2Fstage2d-impl_NCM2-F-5a-R1.1_%E9%80%92%E5%BD%92%E5%AD%90%E7%9B%AE%E5%BD%95%E6%9E%9A%E4%B8%BEfail-closed_%E6%B5%8B%E8%AF%95%E8%AE%B0%E5%BD%95.txt`

## 测试读数（Linux 隔离实测）

- 5a 定向：28 passed, 0 failed（1.16s）。
- 相关回归（16 文件）：388 passed, 4 skipped, 0 failed（23.36s）。
- 全量：2536 passed, 17 skipped, 0 failed（314.71s）。

## 环境与边界

- Linux 隔离：上述读数在 Linux offscreen 隔离库 / tmp_path / 内存 Mock 内取得；扫描器纯 AST 解析，无平台相关 API。
- Windows 实机：本轮未运行，继续挂账（含 junction / reparse point），Linux 结果不替代 Windows 验收。
- 真实后端：未连接，无真实云端 / 远端验收；缤纷 S3 暂停，小蓝维持冻结边界。
- 本记录为只读留痕，不替代 ChatGPT 独立复核；复核通过前不宣布 5a 通过，不进入 5b / 4b / 4c，不宣布 F 阶段或 NCM2.0 验收完成。
