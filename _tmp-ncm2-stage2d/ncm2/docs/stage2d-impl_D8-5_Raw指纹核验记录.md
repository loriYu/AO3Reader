# D8-5 下一批只读视图规划 Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`006ac9c619dfb31d35abb743a7c74a76d2751c52`（D8-4 R1 最终 HEAD）；本轮交付链 `1d85687 → bb41a8a`，连续父子。
- 本轮唯一规划交付文件为 D8-5 规划文档；台账为回填笔，核验记录文档 blob 哈希不回填台账。
- 核验环境：vm Ubuntu 22.04.5；Python 3.12.11；网络直连 `raw.githubusercontent.com`。
- 核验方法：下载 Raw → 记录 HTTP 状态码 / Content-Length / 实际字节 → 算 SHA-256 → 与 `git show <sha>:<rel>` blob 逐字节比对。
- 约束遵守：纯规划文档，未改业务源码、测试、数据库或既有提交；未接通生产可信上下文、未解除 fail-closed；未连正式库/正式资料/真实云盘；缤纷 S3 继续暂停；未进入 C2 / C3 / D11。

## 二、提交与文件对应关系

| 提交 SHA | 文件 |
|---|---|
| `1d85687fe22e46d7a8bab100cda889e5eb1e8277` | `docs/stage2d-impl_D8-5_下一批只读视图范围与依赖拆分.md` |
| `bb41a8a6e3ef4318cabdb7da35709bc0c97360b8` | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md`（台账，核验记录用，哈希不回填台账） |

## 三、逐文件核验结果（预期值，远端实测回填见第四节）

| # | 文件 | 提交 SHA | 预期字节 | 预期 SHA-256 |
|---:|---|---|---:|---|
| 1 | `docs/stage2d-impl_D8-5_下一批只读视图范围与依赖拆分.md` | `1d85687` | 21897 | `2c04a43ac029a5d54b4f147d2ce6bed67028724aac06c4f444998ea6c87ead87` |
| 2 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `bb41a8a` | 399835 | `d15e04089f282f94cf971a15560867836c4ec49bf62a216428c0b4e923b594bf` |

## 四、远端 Raw 实测回填（2/2 通过）

| # | 文件 | 提交 SHA | HTTP | Content-Length | 下载字节 | 预期字节 | 下载 SHA-256 | 预期 SHA-256 | 下载 == Git blob | 结果 |
|---:|---|---|---:|---:|---:|---:|---|---|---|---|
| 1 | `docs/stage2d-impl_D8-5_下一批只读视图范围与依赖拆分.md` | `1d85687` | 200 | 21897 | 21897 | 21897 | `2c04a43ac029a5d54b4f147d2ce6bed67028724aac06c4f444998ea6c87ead87` | `2c04a43ac029a5d54b4f147d2ce6bed67028724aac06c4f444998ea6c87ead87` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 2 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `bb41a8a` | 200 | 399835 | 399835 | 399835 | `d15e04089f282f94cf971a15560867836c4ec49bf62a216428c0b4e923b594bf` | `d15e04089f282f94cf971a15560867836c4ec49bf62a216428c0b4e923b594bf` | 逐字节一致；下载 SHA == Git blob SHA | PASS |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 五、结论

- 2 个文件：HTTP 200，`Content-Length` 与实际下载字节、预期字节三者一致；下载 SHA-256 与预期一致；下载内容与对应 Git blob 逐字节一致。无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 本轮未实施任何功能；未将 D8-5 标记为通过；状态：待 ChatGPT 独立复核及项目负责人授权。

---

# D8-5 R1 归档性能与规则顺序约束补齐 Raw 核验记录

## 六、R1 核验范围与基线

- R1 基线：`d94c838ab811423a6c2be03850dc0a1fdd96afdf`（D8-5 最终 HEAD）；R1 交付链 `e92babd → b3dd789`，连续父子。
- R1 唯一规划交付文件为 D8-5 规划文档；台账为回填笔，核验记录文档 blob 哈希不回填台账。
- 约束遵守：纯规划文档，未改 `src/ncm2/`、`tests/`、主矩阵或既有提交；未实施页面/分页接口/探针功能；未接通生产可信上下文、未解除 fail-closed；未连正式库/正式资料/真实云盘；缤纷 S3 继续暂停；未进入 C2 / C3 / D11。

## 七、R1 提交与文件对应关系

| 提交 SHA | 文件 |
|---|---|
| `e92babd3d20152ad3262f00a39becb805e8190be` | `docs/stage2d-impl_D8-5_下一批只读视图范围与依赖拆分.md` |
| `b3dd78944db8bff1652cc99ce03eb7961c8a5fb3` | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md`（台账，核验记录用，哈希不回填台账） |

## 八、R1 逐文件核验结果（预期值，远端实测回填见第九节）

| # | 文件 | 提交 SHA | 预期字节 | 预期 SHA-256 |
|---:|---|---|---:|---|
| 1 | `docs/stage2d-impl_D8-5_下一批只读视图范围与依赖拆分.md` | `e92babd` | 24575 | `3b14578aa2e167cb43fae70b3338cfac9bc601988a9ce19ef5ce2f7fce4079a4` |
| 2 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `b3dd789` | 404043 | `c995213d691a33cfb092687cdeba86a1362dc8c4d5ee1e6a5c6f2853421c66a2` |

## 九、R1 远端 Raw 实测回填（2/2 通过）

| # | 文件 | 提交 SHA | HTTP | Content-Length | 下载字节 | 预期字节 | 下载 SHA-256 | 预期 SHA-256 | 下载 == Git blob | 结果 |
|---:|---|---|---:|---:|---:|---:|---|---|---|---|
| 1 | `docs/stage2d-impl_D8-5_下一批只读视图范围与依赖拆分.md` | `e92babd` | 200 | 24575 | 24575 | 24575 | `3b14578aa2e167cb43fae70b3338cfac9bc601988a9ce19ef5ce2f7fce4079a4` | `3b14578aa2e167cb43fae70b3338cfac9bc601988a9ce19ef5ce2f7fce4079a4` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 2 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `b3dd789` | 200 | 404043 | 404043 | 404043 | `c995213d691a33cfb092687cdeba86a1362dc8c4d5ee1e6a5c6f2853421c66a2` | `c995213d691a33cfb092687cdeba86a1362dc8c4d5ee1e6a5c6f2853421c66a2` | 逐字节一致；下载 SHA == Git blob SHA | PASS |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 十、R1 结论

- 2 个文件：HTTP 200，`Content-Length` 与实际下载字节、预期字节三者一致；下载 SHA-256 与预期一致；下载内容与对应 Git blob 逐字节一致。无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 本轮未实施任何功能；未将 D8-5 标记为通过；状态：待 ChatGPT 独立复核及项目负责人授权。


## 十一、R2 核验范围与基线

- R2 基线：`c8a54ffb5790f17da24defcc14ceea993f662a62`（D8-5 R1 最终 HEAD）；R2 交付链 `8619834 → fb0a6be`，连续父子。
- R2 唯一业务规划交付文件为 D8-5 规划文档；台账为回填笔，核验记录文档 blob 哈希不回填台账。
- 约束遵守：纯规划文档，未改 `src/ncm2/`、`tests/`、主矩阵或既有提交；未实施页面/单条接口/探针功能；未接通生产可信上下文、未解除 fail-closed；未连正式库/正式资料/真实云盘；缤纷 S3 继续暂停；未进入 C2 / C3 / D11。

## 十二、R2 提交与文件对应关系

| 提交 SHA | 文件 |
|---|---|
| `8619834d3286d118ee878c84030fa0c499b6969c` | `docs/stage2d-impl_D8-5_下一批只读视图范围与依赖拆分.md` |
| `fb0a6be7e959f7fcff089b01c3b72c4651f0955d` | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md`（台账，核验记录用，哈希不回填台账） |

## 十三、R2 逐文件核验结果（预期值，远端实测回填见第十四节）

| # | 文件 | 提交 SHA | 预期字节 | 预期 SHA-256 |
|---:|---|---|---:|---|
| 1 | `docs/stage2d-impl_D8-5_下一批只读视图范围与依赖拆分.md` | `8619834` | 26121 | `88c72bcb1ec358abd8099bd29b1f5691a5e24aff09368871f728ef9be9dfc603` |
| 2 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `fb0a6be` | 408690 | `272a88d8a65285ce521adffddaf19ea8afdcf157f354c8b1e7aad8bd943678d7` |

## 十四、R2 远端 Raw 实测回填（2/2 通过）

| # | 文件 | 提交 SHA | HTTP | Content-Length | 下载字节 | 预期字节 | 下载 SHA-256 | 预期 SHA-256 | 下载 == Git blob | 结果 |
|---:|---|---|---:|---:|---:|---:|---|---|---|---|
| 1 | `docs/stage2d-impl_D8-5_下一批只读视图范围与依赖拆分.md` | `8619834` | 200 | 26121 | 26121 | 26121 | `88c72bcb1ec358abd8099bd29b1f5691a5e24aff09368871f728ef9be9dfc603` | `88c72bcb1ec358abd8099bd29b1f5691a5e24aff09368871f728ef9be9dfc603` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 2 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `fb0a6be` | 200 | 408690 | 408690 | 408690 | `272a88d8a65285ce521adffddaf19ea8afdcf157f354c8b1e7aad8bd943678d7` | `272a88d8a65285ce521adffddaf19ea8afdcf157f354c8b1e7aad8bd943678d7` | 逐字节一致；下载 SHA == Git blob SHA | PASS |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 十五、R2 结论

- 2 个文件：HTTP 200，`Content-Length` 与实际下载字节、预期字节三者一致；下载 SHA-256 与预期一致；下载内容与对应 Git blob 逐字节一致。无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 本轮未实施任何功能；未将 D8-5 或 NCM 2.0 标记为通过；状态：待 ChatGPT 独立复核及项目负责人授权。


## 十六、R1 实施核验范围与基线

- R1 实施基线：`87aeaffe28c705ac97b483bc312a70c19a3c606b`（D8-5 R2 最终 HEAD）；R1 实施交付链 `a1d2615 → 3446616 → 3bfb8f0 → 500ac4c`，连续父子。
- 本轮为 R1 功能实施落地：服务层只读分页 / 单条核验接口、归档浏览只读页、隔离测试；台账为回填笔，核验记录文档 blob 哈希不回填台账。
- 约束遵守：只做 R1，未启动 R2；未连正式库 / 正式资料 / 真实云盘；未接通生产可信上下文、未解除 fail-closed；缤纷 S3 继续暂停；未进入 C2 / C3 / D11；未做归档写入 / 删除 / 覆盖 / 回刷 / 云端动作。

## 十七、R1 实施提交与文件对应关系

| 提交 SHA | 文件 |
|---|---|
| `a1d2615` | `src/ncm2/library/archive_service.py`、`src/ncm2/library/archive_probe.py` |
| `3446616` | `src/ncm2/ui/pages/archive_page.py`、`src/ncm2/ui/pages/__init__.py`、`src/ncm2/ui/main_window.py`、`src/ncm2/ui/app.py` |
| `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | `tests/test_ui_archive_d85.py` |
| `500ac4c` | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md`（台账，核验记录用，哈希不回填台账） |

## 十八、R1 实施逐文件核验结果（预期值，远端实测回填见第十九节）

| # | 文件 | 提交 SHA | 预期字节 | 预期 SHA-256 |
|---:|---|---|---:|---|
| 1 | `src/ncm2/library/archive_service.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 29862 | `318c52491b9ee89d45af65e2ba33a9eca876825994f11ddd12c227b606b83e40` |
| 2 | `src/ncm2/library/archive_probe.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 8185 | `7665ea8cc8a80b6bd592216957076182f9cb33dcf8b53a9f380436beb41946cb` |
| 3 | `src/ncm2/ui/pages/archive_page.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 15919 | `1347acbed688719aab4a2716c8650a8452e5e0b2c39fc58fb06ac5142ff05663` |
| 4 | `src/ncm2/ui/pages/__init__.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 416 | `09b8e6aee34c67b0b55d96c065d319e49807459d49a15f210ed6c21cd9067dea` |
| 5 | `src/ncm2/ui/main_window.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 19079 | `2c1fbf5279268500e3e1e7b031ec9c612a99185114f52f2c2299ca336bf57d45` |
| 6 | `src/ncm2/ui/app.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 8198 | `6e70b2465274dc34505a122de5a9502f8b31d489e563dab7fdb9fefb9674d6ea` |
| 7 | `tests/test_ui_archive_d85.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 12190 | `6ae60beef6ed4f253787ce9d555bd0bfd323d317eecd295bea3fa3fdd8d16beb` |
| 8 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `500ac4c` | 415477 | `65d7947f4a5c230f29994e392f5db75a2e0a493e62a8622c956acf055006b11f` |

## 十九、R1 实施远端 Raw 实测回填（8/8 通过）

| # | 文件 | 提交 SHA | HTTP | Content-Length | 下载字节 | 预期字节 | 下载 SHA-256 | 预期 SHA-256 | 下载 == Git blob | 结果 |
|---:|---|---|---:|---:|---:|---:|---|---|---|---|
| 1 | `src/ncm2/library/archive_service.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 200 | 29862 | 29862 | 29862 | `318c52491b9ee89d45af65e2ba33a9eca876825994f11ddd12c227b606b83e40` | `318c52491b9ee89d45af65e2ba33a9eca876825994f11ddd12c227b606b83e40` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 2 | `src/ncm2/library/archive_probe.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 200 | 8185 | 8185 | 8185 | `7665ea8cc8a80b6bd592216957076182f9cb33dcf8b53a9f380436beb41946cb` | `7665ea8cc8a80b6bd592216957076182f9cb33dcf8b53a9f380436beb41946cb` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 3 | `src/ncm2/ui/pages/archive_page.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 200 | 15919 | 15919 | 15919 | `1347acbed688719aab4a2716c8650a8452e5e0b2c39fc58fb06ac5142ff05663` | `1347acbed688719aab4a2716c8650a8452e5e0b2c39fc58fb06ac5142ff05663` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 4 | `src/ncm2/ui/pages/__init__.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 200 | 416 | 416 | 416 | `09b8e6aee34c67b0b55d96c065d319e49807459d49a15f210ed6c21cd9067dea` | `09b8e6aee34c67b0b55d96c065d319e49807459d49a15f210ed6c21cd9067dea` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 5 | `src/ncm2/ui/main_window.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 200 | 19079 | 19079 | 19079 | `2c1fbf5279268500e3e1e7b031ec9c612a99185114f52f2c2299ca336bf57d45` | `2c1fbf5279268500e3e1e7b031ec9c612a99185114f52f2c2299ca336bf57d45` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 6 | `src/ncm2/ui/app.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 200 | 8198 | 8198 | 8198 | `6e70b2465274dc34505a122de5a9502f8b31d489e563dab7fdb9fefb9674d6ea` | `6e70b2465274dc34505a122de5a9502f8b31d489e563dab7fdb9fefb9674d6ea` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 7 | `tests/test_ui_archive_d85.py` | `3bfb8f0246d1e30c61bc6b87f2813b90288e91b7` | 200 | 12190 | 12190 | 12190 | `6ae60beef6ed4f253787ce9d555bd0bfd323d317eecd295bea3fa3fdd8d16beb` | `6ae60beef6ed4f253787ce9d555bd0bfd323d317eecd295bea3fa3fdd8d16beb` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 8 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `500ac4c` | 200 | 415477 | 415477 | 415477 | `65d7947f4a5c230f29994e392f5db75a2e0a493e62a8622c956acf055006b11f` | `65d7947f4a5c230f29994e392f5db75a2e0a493e62a8622c956acf055006b11f` | 逐字节一致；下载 SHA == Git blob SHA | PASS |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 二十、R1 实施结论

- 8 个文件：HTTP 200，`Content-Length` 与实际下载字节、预期字节三者一致；下载 SHA-256 与预期一致；下载内容与对应 Git blob 逐字节一致。无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 本轮仅实施 R1；R2 未做，未将 D8-5 或 NCM 2.0 标记为整体通过；状态：待 ChatGPT 独立复核及项目负责人确认。


## 二十一、R1.1 核验范围与基线

- R1.1 基线：`d99d13a791020d0ae7978b74c66897940b19abcd`（D8-5 R1 实施最终 HEAD）；R1.1 交付链 `f23a8e5 → 6547c5e → 9bde762`，连续父子。
- 本轮为 R1.1 两项整改：进度反馈 + 真实 QThread 集成测试；台账为回填笔，核验记录文档 blob 哈希不回填台账。
- 约束遵守：只修 R1 当前问题，未改分页与核验范围；未连正式库 / 正式资料 / 真实云盘；未接通生产可信上下文、未解除 fail-closed；缤纷 S3 继续暂停；未进入 R2 / C2 / C3 / D11；未做归档写入 / 删除 / 覆盖 / 回刷 / 云端动作。

## 二十二、R1.1 提交与文件对应关系

| 提交 SHA | 文件 |
|---|---|
| `f23a8e5160addb6f26571bad67bc110aac1fccf1` | `src/ncm2/library/archive_probe.py`、`src/ncm2/ui/pages/archive_page.py` |
| `6547c5e44212a3b2343a2ef9f58080a7ebec5556` | `tests/test_ui_archive_d85.py` |
| `9bde7621bdaf97c45110efec0afcf7f01df4d48e` | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md`（台账，核验记录用，哈希不回填台账） |

## 二十三、R1.1 逐文件核验结果（预期值，远端实测回填见第二十四节）

| # | 文件 | 提交 SHA | 预期字节 | 预期 SHA-256 |
|---:|---|---|---:|---|
| 1 | `src/ncm2/library/archive_probe.py` | `6547c5e44212a3b2343a2ef9f58080a7ebec5556` | 8885 | `6c3164a9d2c8c42aeebe9efb8e3e595049443993a19e44660786941e9cd43807` |
| 2 | `src/ncm2/ui/pages/archive_page.py` | `6547c5e44212a3b2343a2ef9f58080a7ebec5556` | 17410 | `bf975f9ca57cd4be6759bd44be5d336eefcb9372042fcefc62e2ac6ce68e97a9` |
| 3 | `tests/test_ui_archive_d85.py` | `6547c5e44212a3b2343a2ef9f58080a7ebec5556` | 17085 | `12be26cdf99e9d023061072a52efac747bbbfd60f515142971434323c951e9d3` |
| 4 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `9bde7621bdaf97c45110efec0afcf7f01df4d48e` | 420523 | `95b7fc6b839b24a08ab1590c382bb914e288dbe74d03642400919a90d1005386` |

## 二十四、R1.1 远端 Raw 实测回填（4/4 通过）

| # | 文件 | 提交 SHA | HTTP | Content-Length | 下载字节 | 预期字节 | 下载 SHA-256 | 预期 SHA-256 | 下载 == Git blob | 结果 |
|---:|---|---|---:|---:|---:|---:|---|---|---|---|
| 1 | `src/ncm2/library/archive_probe.py` | `6547c5e44212a3b2343a2ef9f58080a7ebec5556` | 200 | 8885 | 8885 | 8885 | `6c3164a9d2c8c42aeebe9efb8e3e595049443993a19e44660786941e9cd43807` | `6c3164a9d2c8c42aeebe9efb8e3e595049443993a19e44660786941e9cd43807` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 2 | `src/ncm2/ui/pages/archive_page.py` | `6547c5e44212a3b2343a2ef9f58080a7ebec5556` | 200 | 17410 | 17410 | 17410 | `bf975f9ca57cd4be6759bd44be5d336eefcb9372042fcefc62e2ac6ce68e97a9` | `bf975f9ca57cd4be6759bd44be5d336eefcb9372042fcefc62e2ac6ce68e97a9` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 3 | `tests/test_ui_archive_d85.py` | `6547c5e44212a3b2343a2ef9f58080a7ebec5556` | 200 | 17085 | 17085 | 17085 | `12be26cdf99e9d023061072a52efac747bbbfd60f515142971434323c951e9d3` | `12be26cdf99e9d023061072a52efac747bbbfd60f515142971434323c951e9d3` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 4 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `9bde7621bdaf97c45110efec0afcf7f01df4d48e` | 200 | 420523 | 420523 | 420523 | `95b7fc6b839b24a08ab1590c382bb914e288dbe74d03642400919a90d1005386` | `95b7fc6b839b24a08ab1590c382bb914e288dbe74d03642400919a90d1005386` | 逐字节一致；下载 SHA == Git blob SHA | PASS |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 二十五、R1.1 结论

- 4 个文件：HTTP 200，`Content-Length` 与实际下载字节、预期字节三者一致；下载 SHA-256 与预期一致；下载内容与对应 Git blob 逐字节一致。无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 本轮仅修 R1.1 两项问题；R2 未做，未将 D8-5 或 NCM 2.0 标记为整体通过；状态：待 ChatGPT 独立复核及项目负责人确认。

## 二十六、R1.1 最终文档 blob 复核（台账补链笔后）

源码 / 测试自 `6547c5e` 后未再改动，HEAD blob 与第二十三节预期值逐字节一致（8885 / 17410 / 17085）。台账经笔 6 补链与口径对齐后最终 blob 如下，已对远端 Raw 复核通过：

| 文件 | 锚定提交 | 字节 | SHA-256 | 远端 Raw |
|---|---|---:|---|---|
| `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `40b51f915a980b85cfb2b8349f69277c665667b7` | 420661 | `609f83edab70cf24464e0c7c5a27ba181bb6cf3f75954d832aff8fb13abc3bfe` | HTTP 200 / Content-Length 420661 / 下载 420661 / SHA 一致 / 逐字节一致，PASS |
| `docs/stage2d-impl_D8-5_Raw指纹核验记录.md`（本节新增前） | `073e8f1f270fb80c1ee462a5b58168a1e66338e6` | 19185 | `ecebbc86f5f854044ab6f55fa6cc47a050d489ed91431016addab8c05f94462f` | HTTP 200 / Content-Length 19185 / 下载 19185 / SHA 一致 / 逐字节一致，PASS |

- 核验记录自身 blob 不回填核验记录；上表核验记录行为本节新增前的历史锚定值。
- 最终 HEAD：`40b51f915a980b85cfb2b8349f69277c665667b7`；提交链 `d99d13a → f23a8e5 → 6547c5e → 9bde762 → 85f31b2 → 073e8f1 → c970559 → 40b51f9`，连续父子。


## 二十七、R1.2 核验范围与基线

- R1.2 基线：`c00700ad3fc2019816d1295ba13c102c1ec03870`（D8-5 R1.1 最终 HEAD）。
- 本轮仅修正真实 QThread 集成测试证据：屏障 + 定时器回调断言运行态；未改业务源码、分页、进度功能、核验范围与只读边界；未连正式库 / 正式资料 / 真实云盘；未接通挂账①，未解除 fail-closed；缤纷 S3 继续暂停；未进入 R2 / C2 / C3 / D11。

## 二十八、R1.2 逐文件核验结果（预期值，远端实测回填见第二十九节）

| # | 文件 | 提交 SHA | 预期字节 | 预期 SHA-256 |
|---:|---|---|---:|---|
| 1 | `tests/test_ui_archive_d85.py` | `4d1b694b0e11f627a4e789518be50199cf757ebb` | 20000 | `02f9a5ab761c05f1bef4e0ce99dfd3e3ea3ec6bc3a8e87cf1b00b51c6a94c750` |
| 2 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `bb83a309832145b8fd8e35f4d86fea7455026d61` | 424671 | `93b7ad7daa5a8d57a31ab33f685fc43f85a6659cf423f91fe82b973599d69fdb` |

## 二十九、R1.2 远端 Raw 实测回填（2/2 通过）

| # | 文件 | 提交 SHA | HTTP | Content-Length | 下载字节 | 预期字节 | 下载 SHA-256 | 预期 SHA-256 | 下载 == Git blob | 结果 |
|---:|---|---|---:|---:|---:|---:|---|---|---|---|
| 1 | `tests/test_ui_archive_d85.py` | `4d1b694b0e11f627a4e789518be50199cf757ebb` | 200 | 20000 | 20000 | 20000 | `02f9a5ab761c05f1bef4e0ce99dfd3e3ea3ec6bc3a8e87cf1b00b51c6a94c750` | `02f9a5ab761c05f1bef4e0ce99dfd3e3ea3ec6bc3a8e87cf1b00b51c6a94c750` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 2 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `bb83a309832145b8fd8e35f4d86fea7455026d61` | 200 | 424671 | 424671 | 424671 | `93b7ad7daa5a8d57a31ab33f685fc43f85a6659cf423f91fe82b973599d69fdb` | `93b7ad7daa5a8d57a31ab33f685fc43f85a6659cf423f91fe82b973599d69fdb` | 逐字节一致；下载 SHA == Git blob SHA | PASS |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 三十、R1.2 结论

- 2 个文件：HTTP 200，`Content-Length` 与实际下载字节、预期字节三者一致；下载 SHA-256 与预期一致；下载内容与对应 Git blob 逐字节一致。无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 本轮仅修 R1.2 测试证据；R2 未做，未将 D8-5 或 NCM 2.0 标记为整体通过；状态：待 ChatGPT 独立复核及项目负责人确认。

## 三十一、R1.2 最终文档 blob 复核（台账补链笔后）

测试文件锚定 `4d1b694b`，HEAD blob 与第二十八节预期值逐字节一致（20000）。台账经笔 5 补链后最终 blob 如下，已对远端 Raw 复核通过：

| 文件 | 锚定提交 | 字节 | SHA-256 | 远端 Raw |
|---|---|---:|---|---|
| `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `b691633c515270314d448fec06e0cc591064bc9a` | 424818 | `298a1cd52efff0c5bf962ed78c9d3fff65bed5116b2af870d475168b36d09e1c` | HTTP 200 / Content-Length 424818 / 下载 424818 / SHA 一致 / 逐字节一致，PASS |
| `docs/stage2d-impl_D8-5_Raw指纹核验记录.md`（本节新增前） | `f28de792e6c96dba05870ea703a5a49eb9410fab` | 22932 | `61334c3dbb0e0c0a9655f181c4256f516c951ec87929b8c84b3bcf18f2eb5795` | HTTP 200 / Content-Length 22932 / 下载 22932 / SHA 一致 / 逐字节一致，PASS |

- 核验记录自身 blob 不回填核验记录；上表核验记录行为本节新增前的历史锚定值。
- 最终 HEAD：`b691633c515270314d448fec06e0cc591064bc9a`；提交链 `c00700a → 4d1b694 → bb83a30 → 3a60f03 → f28de79 → b691633`，连续父子。


## 三十二、R1.3 核验范围与基线

- R1.3 基线：`3691725857bad06d0f3858aaf24c3a559a6fa3a1`（D8-5 R1.2 最终 HEAD）。
- 本轮仅消除 QThread 屏障测试启动竞态：`entered` 到达标记 + 主线程等待到达；未改业务源码、分页、进度功能、核验范围与只读边界；未连正式库 / 正式资料 / 真实云盘；未接通挂账①，未解除 fail-closed；缤纷 S3 继续暂停；未进入 R2 / C2 / C3 / D11。

## 三十三、R1.3 逐文件核验结果（预期值，远端实测回填见第三十四节）

| # | 文件 | 提交 SHA | 预期字节 | 预期 SHA-256 |
|---:|---|---|---:|---|
| 1 | `tests/test_ui_archive_d85.py` | `3fa4dcde762fa51b9d66178ada3f8a8e71956d08` | 21568 | `85072293e17989b323526aa6b0e73cd240791a85e56c487f314bbd0b36964152` |
| 2 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `2dc82c0ea017cfc6e6076e35b45a61e887dca0cd` | 428730 | `b2473afe7ca68a2cbf269b72acf5a53e353876f4217633e01666d6e9bce85848` |

## 三十四、R1.3 远端 Raw 实测回填（2/2 通过）

| # | 文件 | 提交 SHA | HTTP | Content-Length | 下载字节 | 预期字节 | 下载 SHA-256 | 预期 SHA-256 | 下载 == Git blob | 结果 |
|---:|---|---|---:|---:|---:|---:|---|---|---|---|
| 1 | `tests/test_ui_archive_d85.py` | `3fa4dcde762fa51b9d66178ada3f8a8e71956d08` | 200 | 21568 | 21568 | 21568 | `85072293e17989b323526aa6b0e73cd240791a85e56c487f314bbd0b36964152` | `85072293e17989b323526aa6b0e73cd240791a85e56c487f314bbd0b36964152` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 2 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `2dc82c0ea017cfc6e6076e35b45a61e887dca0cd` | 200 | 428730 | 428730 | 428730 | `b2473afe7ca68a2cbf269b72acf5a53e353876f4217633e01666d6e9bce85848` | `b2473afe7ca68a2cbf269b72acf5a53e353876f4217633e01666d6e9bce85848` | 逐字节一致；下载 SHA == Git blob SHA | PASS |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 三十五、R1.3 结论

- 2 个文件：HTTP 200，`Content-Length` 与实际下载字节、预期字节三者一致；下载 SHA-256 与预期一致；下载内容与对应 Git blob 逐字节一致。无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 本轮仅修 R1.3 测试启动竞态；R2 未做，未将 D8-5 或 NCM 2.0 标记为整体通过；状态：待 ChatGPT 独立复核及项目负责人确认。

## 三十六、R1.3 最终文档 blob 复核（台账补链笔后）

测试文件锚定 `3fa4dcde`，HEAD blob 与第三十三节预期值逐字节一致（21568）。台账经笔 5 补链后最终 blob 如下，已对远端 Raw 复核通过：

| 文件 | 锚定提交 | 字节 | SHA-256 | 远端 Raw |
|---|---|---:|---|---|
| `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `3bdd5e6b9b48db8c522e1d9ec01045762b4f0923` | 428877 | `5bf05dc652428ebaed124391cead561f562d8d3ee2a154516a8e5c54d7e1d922` | HTTP 200 / Content-Length 428877 / 下载 428877 / SHA 一致 / 逐字节一致，PASS |
| `docs/stage2d-impl_D8-5_Raw指纹核验记录.md`（本节新增前） | `daec10164961ec0d2cddf360f6f3b9c10d57fe05` | 26626 | `1d50a7a2d4c5a06e3a2964d657a968d72157e1117b4e58ce26d9ae06cff07252` | HTTP 200 / Content-Length 26626 / 下载 26626 / SHA 一致 / 逐字节一致，PASS |

- 核验记录自身 blob 不回填核验记录；上表核验记录行为本节新增前的历史锚定值。
- 最终 HEAD：`3bdd5e6b9b48db8c522e1d9ec01045762b4f0923`；提交链 `3691725 → 3fa4dcd → 2dc82c0 → 3a98223 → daec101 → 3bdd5e6`，连续父子。

## 三十七、R1.3.1 核验范围与基线

- R1.3.1 基线：`8a3bb3e5e88871248e54746b8887886bd1073f36`（D8-5 R1.3 最终 HEAD）。
- 本轮仅在异常线程用例补 `thread_present`、`worker_on_background` 两条显式断言；未改业务源码、分页、进度功能、核验范围、屏障顺序与只读边界；未连正式库 / 正式资料 / 真实云盘；未接通挂账①，未解除 fail-closed；缤纷 S3 继续暂停；未进入 R2 / C2 / C3 / D11。

## 三十八、R1.3.1 提交与文件对应关系

| 提交 SHA | 文件 |
|---|---|
| `7c677776c4e06b0616795e150e123fcaa206ee90` | `tests/test_ui_archive_d85.py` |
| `a6cbeda137e28af2d874381273dd01ae4fed6982` | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` |

## 三十九、R1.3.1 逐文件核验结果（预期值，远端实测回填见第四十节）

| # | 文件 | 提交 SHA | 预期字节 | 预期 SHA-256 |
|---:|---|---|---:|---|
| 1 | `tests/test_ui_archive_d85.py` | `7c677776c4e06b0616795e150e123fcaa206ee90` | 21674 | `08f8723452177320bdd88301db39b7fff23689439d03993a16be023ee368a670` |
| 2 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `a6cbeda137e28af2d874381273dd01ae4fed6982` | 432426 | `ab7f981714a02aadb6d8b2a5f17f4bb45ad592f78378bb4e49b9569125a9375d` |

## 四十、R1.3.1 远端 Raw 实测回填（待远端实测回填）

| # | 文件 | 提交 SHA | HTTP | Content-Length | 下载字节 | 预期字节 | 下载 SHA-256 | 预期 SHA-256 | 下载 == Git blob | 结果 |
|---:|---|---|---:|---:|---:|---:|---|---|---|---|
| 1 | `tests/test_ui_archive_d85.py` | `7c677776c4e06b0616795e150e123fcaa206ee90` | 200 | 21674 | 21674 | 21674 | `08f8723452177320bdd88301db39b7fff23689439d03993a16be023ee368a670` | `08f8723452177320bdd88301db39b7fff23689439d03993a16be023ee368a670` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 2 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `a6cbeda137e28af2d874381273dd01ae4fed6982` | 200 | 432426 | 432426 | 432426 | `ab7f981714a02aadb6d8b2a5f17f4bb45ad592f78378bb4e49b9569125a9375d` | `ab7f981714a02aadb6d8b2a5f17f4bb45ad592f78378bb4e49b9569125a9375d` | 逐字节一致；下载 SHA == Git blob SHA | PASS |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 四十一、R1.3.1 结论

- 2 个文件：HTTP 200，`Content-Length` 与实际下载字节、预期字节三者一致；下载 SHA-256 与预期一致；下载内容与对应 Git blob 逐字节一致。无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 本轮仅补 R1.3.1 异常线程测试两条显式断言；R2 未做，未将 D8-5 或 NCM 2.0 标记为整体通过；状态：待 ChatGPT 独立复核及项目负责人确认。

## 四十二、R1.3.1 最终文档 blob 复核（台账补链笔后）

测试文件锚定 `7c677776`，HEAD blob 与第三十九节预期值逐字节一致（21674）。台账经笔 5 补链后最终 blob 如下，已对远端 Raw 复核通过：

| 文件 | 锚定提交 | 字节 | SHA-256 | 远端 Raw |
|---|---|---:|---|---|
| `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `995be884698b210c209a6a4745cd96e3d5e1ae49` | 432618 | `ab68b746ff2e4a48740009725c954101780c376d8955905a68d5ba03fe301c8a` | HTTP 200 / Content-Length 432618 / 下载 432618 / SHA 一致 / 逐字节一致，PASS |
| `docs/stage2d-impl_D8-5_Raw指纹核验记录.md`（本节新增前） | `7b530c291233f088b22ecd1e826a2f9d4451f554` | 30648 | `a6b76978b784ad894a7b772ecbe588355bf8407b5e0316f714ad432d16aa6f96` | HTTP 200 / Content-Length 30648 / 下载 30648 / SHA 一致 / 逐字节一致，PASS |

- 核验记录自身 blob 不回填核验记录；上表核验记录行为本节新增前的历史锚定值。
- 最终 HEAD：`995be884698b210c209a6a4745cd96e3d5e1ae49`；提交链 `8a3bb3e5 → 7c677776 → a6cbeda1 → 6e51ebc8 → 7b530c29 → 995be884`，连续父子。

## 四十三、D8-5 R1 批次关闭台账收尾笔 blob 复核（远端实测回填）

D8-5 R1 经 ChatGPT 独立复核通过、批次关闭；台账新增 6.49 收尾小节，收尾笔及其台账 blob 远端 Raw 实测结果：

| # | 文件 | 提交 SHA | HTTP | Content-Length | 下载字节 | 预期字节 | 下载 SHA-256 | 预期 SHA-256 | 下载 == Git blob | 结果 |
|---:|---|---|---|---:|---:|---:|---|---|---|---|
| 1 | `docs/stage2d-impl_G0-隔离收口_现状核查与缺口核定.md` | `311fb4d00e39460321440c6aaef6e5d1376a4398` | 200 | 435702 | 435702 | 435702 | `9c230216ae0e5be09ea345ccb52a0ca7d7d4c6325429dd79e7eb1bcf69af0aae` | `9c230216ae0e5be09ea345ccb52a0ca7d7d4c6325429dd79e7eb1bcf69af0aae` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 2 | `docs/stage2d-impl_D8-5_Raw指纹核验记录.md`（本节新增前） | `66cf97dd925d40570fc2b61caf426916becd7e80` | 200 | 31823 | 31823 | 31823 | `9ee5f2b28a1a9b901ad7ee9681a5aa77e559be4f9313c9fc52c23e404b83de29` | `9ee5f2b28a1a9b901ad7ee9681a5aa77e559be4f9313c9fc52c23e404b83de29` | 逐字节一致；下载 SHA == Git blob SHA | PASS |

- 核验记录自身 blob 不回填核验记录；上表核验记录行为本节新增前的历史锚定值。
- 2 个文件：HTTP 200，`Content-Length` 与实际下载字节、预期字节三者一致；下载 SHA-256 与预期一致；下载内容与对应 Git blob 逐字节一致，无不一致项。
- 复核通过时点最终 HEAD：`66cf97dd925d40570fc2b61caf426916becd7e80`；台账收尾笔 `311fb4d00e39460321440c6aaef6e5d1376a4398` 父为 `66cf97dd…`，连续父子。
