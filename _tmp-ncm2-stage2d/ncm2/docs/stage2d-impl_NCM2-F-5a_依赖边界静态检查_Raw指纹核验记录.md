# NCM2.0 F-5a · 依赖边界静态检查 · Raw 指纹核验记录

- 本轮性质：5a 隔离实现复核，`src/ncm2/`、`tests/` 零改动；仅新增验收对照说明与测试记录。
- 功能提交：`6fbe5ffea40c7678a64da74e08ba58b0b03a7e1c`（main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 核验口径：按功能提交 `6fbe5ff` 下载 Raw，与 Git blob 导出对象逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验。
- 结论：4 个纳入核验文件 Raw 均为 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 纳入核验文件（提交 `6fbe5ff`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `src/ncm2/security/dependency_boundary.py` | 200 | 12533 | `501985358e88dcf57398665c2a82a73ba00f8099679fd8f215c248e189bec59b` | `c743fa61887837cff2915cdf07b0b0181e1f9425` | OK |
| `tests/test_d_alpha_dependency_boundary.py` | 200 | 12337 | `434db79ab089609723f11b98f3cfba2a52e546e5cd161d5ffba25f4ac581df6e` | `55cd7c31db3e937d119d4253b8ca41c02b5ef436` | OK |
| `docs/stage2d-impl_NCM2-F-5a_依赖边界静态检查_验收对照.md` | 200 | 11509 | `c2d6889d95c698eb84c87f1f8a0bf12806c641917ecb985d81905d1ada1d1458` | `11bbd4a71b22a6bf690359d9fe0d5359bd6ef8ab` | OK |
| `docs/stage2d-impl_NCM2-F-5a_依赖边界静态检查_测试记录.txt` | 200 | 3964 | `9075eedfd0c438f1e21ffaca2cf68ff160dc4ea2cb969e25aa298eee78b20581` | `fc09d9dddf5fc68eed74af16c1896da2a2caefec` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 固定 SHA Raw 链接

- 扫描器：`https://raw.githubusercontent.com/loriYu/AO3Reader/6fbe5ffea40c7678a64da74e08ba58b0b03a7e1c/_tmp-ncm2-stage2d/ncm2/src/ncm2/security/dependency_boundary.py`
- 定向测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/6fbe5ffea40c7678a64da74e08ba58b0b03a7e1c/_tmp-ncm2-stage2d/ncm2/tests/test_d_alpha_dependency_boundary.py`
- 验收对照：`https://raw.githubusercontent.com/loriYu/AO3Reader/6fbe5ffea40c7678a64da74e08ba58b0b03a7e1c/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-5a_%E4%BE%9D%E8%B5%96%E8%BE%B9%E7%95%8C%E9%9D%99%E6%80%81%E6%A3%80%E6%9F%A5_%E9%AA%8C%E6%94%B6%E5%AF%B9%E7%85%A7.md`
- 测试记录：`https://raw.githubusercontent.com/loriYu/AO3Reader/6fbe5ffea40c7678a64da74e08ba58b0b03a7e1c/_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_NCM2-F-5a_%E4%BE%9D%E8%B5%96%E8%BE%B9%E7%95%8C%E9%9D%99%E6%80%81%E6%A3%80%E6%9F%A5_%E6%B5%8B%E8%AF%95%E8%AE%B0%E5%BD%95.txt`

## 测试读数（Linux 隔离实测）

- 5a 定向：22 passed, 0 failed（1.21s）。
- 相关回归（16 文件）：382 passed, 4 skipped, 0 failed（34.01s）。
- 全量：2530 passed, 17 skipped, 0 failed（458.48s）。

## 环境与边界

- Linux 隔离：上述读数在 Linux offscreen 隔离库 / tmp_path / 内存 Mock 内取得；扫描器纯 AST 解析，无平台相关 API。
- Windows 实机：本轮未运行，继续挂账（含 junction / reparse point），Linux 结果不替代 Windows 验收。
- 真实后端：未连接，无真实云端 / 远端验收；缤纷 S3 暂停，小蓝维持冻结边界。
- 本记录为只读留痕，不替代 ChatGPT 独立复核；复核通过前不宣布 5a 通过，不进入 5b / 4b / 4c，不宣布 F 阶段或 NCM2.0 验收完成。
