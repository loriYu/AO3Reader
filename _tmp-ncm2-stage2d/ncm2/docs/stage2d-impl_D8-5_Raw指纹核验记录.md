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
