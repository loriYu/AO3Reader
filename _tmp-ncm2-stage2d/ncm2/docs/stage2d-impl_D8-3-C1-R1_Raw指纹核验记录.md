# D8-3 / C1 R1 未知状态与最近任务确定化 Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`227cc6b39fc6f6e2f2fe4752ecea8f86d7a221c6`（C1 交付 HEAD）；R1 交付链 `a3d0caa → fac4559 → 1aafdf8 → e619e31`，连续父子。
- 核验时点 origin/main HEAD：`e619e3108b12f2f3d6695c7b706e9cad25fca408`（= 本地 HEAD；笔 4 台账回填）。
- 预期字节数与 SHA-256 以台账章节 6.38.4 为准。
- 核验环境：vm Ubuntu 22.04.5；Python 3.12.11；网络直连 `raw.githubusercontent.com`。
- 核验方法：
  1. 按任务书指定的对应提交 SHA 下载 Raw 文件；
  2. 记录 HTTP 状态码、响应 `Content-Length`、实际下载字节数；
  3. 对下载文件计算 SHA-256；
  4. 与台账预期字节数、SHA-256 比较；
  5. 用 `git show <对应SHA>:<文件路径>` 导出 Git blob，与下载文件逐字节比对；
  6. 逐项记录结果；不一致项单独报告，不改写预期值。
- 约束遵守：未修改任何源码、测试或既有提交；未新增业务功能；未连接正式数据库、正式资料或真实云盘；未进入 C2 / C3 / D11。

## 二、提交与文件对应关系

| 提交 SHA | 文件 |
|---|---|
| `a3d0caa0f40192f8f7c0bde40024f65d20760225` | `src/ncm2/ui/pages/import_page.py` |
| `fac4559dafceff17ade974f95c6ec3b969ae8955` | `tests/test_ui_import_d83.py` |
| `1aafdf88eb603dd0a0340d7c8cbf152eff955041` | 交付说明、Linux 定向日志、全量回归日志、Windows 未运行记录 |

## 三、逐文件核验结果（6/6 通过）

| # | 文件 | 提交 SHA | HTTP | Content-Length | 下载字节 | 预期字节 | 下载 SHA-256 | 预期 SHA-256 | 下载 == Git blob | 结果 |
|---:|---|---|---:|---:|---:|---:|---|---|---|---|
| 1 | `src/ncm2/ui/pages/import_page.py` | `a3d0caa` | 200 | 14857 | 14857 | 14857 | `dc0627976bc136f39482f622587d92e78132648f4a9b461db858ab45ff955278` | `dc0627976bc136f39482f622587d92e78132648f4a9b461db858ab45ff955278` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 2 | `tests/test_ui_import_d83.py` | `fac4559` | 200 | 17087 | 17087 | 17087 | `13a238275d6f2a006ece329f22e3b0435b2563dda5d27180108e70a59b126fea` | `13a238275d6f2a006ece329f22e3b0435b2563dda5d27180108e70a59b126fea` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 3 | `docs/stage2d-impl_D8-3-C1-R1_未知状态与最近任务确定化_交付说明.md` | `1aafdf8` | 200 | 6231 | 6231 | 6231 | `d1a0af42ae2e557fb14cb207679beefd8457d35fe02bbcc398f37edc65ee00b8` | `d1a0af42ae2e557fb14cb207679beefd8457d35fe02bbcc398f37edc65ee00b8` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 4 | `docs/stage2d-impl_D8-3-C1-R1_未知状态与最近任务确定化_Linux定向_result.txt` | `1aafdf8` | 200 | 14523 | 14523 | 14523 | `fa641d21b926e9df8103d28fb143dc40d44fabf3ff5b8014e34b99aae728fb98` | `fa641d21b926e9df8103d28fb143dc40d44fabf3ff5b8014e34b99aae728fb98` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 5 | `docs/stage2d-impl_D8-3-C1-R1_未知状态与最近任务确定化_full_regression.txt` | `1aafdf8` | 200 | 2683 | 2683 | 2683 | `ac8c5c512641f94ca58395bbffe9521b8f3c3457e193bdd5fcefb9890f7bad67` | `ac8c5c512641f94ca58395bbffe9521b8f3c3457e193bdd5fcefb9890f7bad67` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 6 | `docs/stage2d-impl_D8-3-C1-R1_未知状态与最近任务确定化_windows_未运行记录.txt` | `1aafdf8` | 200 | 3649 | 3649 | 3649 | `a59156f4df7bbda365b7e376b54bf69c8e529745b1905e777d68e80d6b1511fd` | `a59156f4df7bbda365b7e376b54bf69c8e529745b1905e777d68e80d6b1511fd` | 逐字节一致；下载 SHA == Git blob SHA | PASS |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 四、当前 HEAD 下的追加复核

`e619e31` 为台账回填笔，未改动上述 6 个交付文件；在当前 HEAD `e619e31` 下重新 `git show` 这 6 个 blob，字节数与 SHA-256 与台账 6.38.4 预期值全部一致。

## 五、结论

- 6 个交付文件：HTTP 200，`Content-Length` 与实际下载字节、预期字节三者一致；下载 SHA-256 与台账预期 SHA-256 一致；下载内容与对应 Git blob 逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核，不宣布本批 / D8-3 整体通过，不自行销账挂账①，不进入 C2 / C3 / D11。
