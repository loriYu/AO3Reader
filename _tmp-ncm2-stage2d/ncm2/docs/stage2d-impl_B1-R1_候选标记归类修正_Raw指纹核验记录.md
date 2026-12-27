# B1-R1 候选标记归类修正 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- R1 基线：`a59f850d1dd7a879135c1563a4792643e207ccbe`（= `origin/main`，B1 收口笔）。
- R1 提交：`581c44c2d522b00ae953c375c30fbf846b51440b`（父 = `a59f850`）。
- R1 收口笔：`f6610d40db65d394eec5626d4548d413ba0d5efe`（父 = `581c44c`，交付说明回填 SHA 与本记录，无业务改动）。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交 `581c44c` 下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git show 581c44c:<文件>` 的 Git blob 逐字节比对并计算 SHA-256；不一致项单独报告，不改写预期值。
- 约束遵守：未改完结扫描服务、任务调度器、UI 扫描链路、Writer/ORM/DB Schema/Gateway/Cloud；未连正式库、正式资料目录或真实云盘；未启动其他批次或下一批。

## 二、逐文件核验结果（6/6 通过，提交 `581c44c`）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `src/ncm2/library/reasons.py` | 200 | 9704 | 9704 | 9704 | 逐字节一致 | PASS |
| 2 | `tests/test_reasons_b1.py` | 200 | 6204 | 6204 | 6204 | 逐字节一致 | PASS |
| 3 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 69080 | 69080 | 69080 | 逐字节一致 | PASS |
| 4 | `docs/…B1…交付说明.md`（R1 回填前版本） | 200 | 13435 | 13435 | 13435 | 逐字节一致 | PASS |
| 5 | `docs/…B1-R1…Linux定向_result.txt` | 200 | 1150 | 1150 | 1150 | 逐字节一致 | PASS |
| 6 | `docs/…B1-R1…full_regression.txt` | 200 | 836 | 836 | 836 | 逐字节一致 | PASS |

## 三、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/reasons.py` | 9704 | `4ee215fd56f95fdb26bdf8818fd50f8f2e570740d3f879966361855c5a6d19ff` |
| `tests/test_reasons_b1.py` | 6204 | `e8b43119b23f5751eeca0827482da2a1be0a5205bfaf0f7bac2b16cc79552f3c` |
| `docs/NCM2.0_新旧功能映射表.md` | 69080 | `d2b17ae3fffed43ffac2c7cb681145cbacdcf2f60c08d87408c9a770a66a23b6` |
| `docs/…B1…交付说明.md`（R1 回填前版本） | 13435 | `bacffeedcc723f0a044831157fe9d38ac981331702f7e715c988e55733e77fec` |
| `docs/…B1-R1…Linux定向_result.txt` | 1150 | `89caa322c2f0bb7b25b17b8a662f4cd3e08aa4f95da4d2a7cc5e3070d52ffc62` |
| `docs/…B1-R1…full_regression.txt` | 836 | `b2044012c44961194cb1959c6b546ff5e16b3eb7a009cbcfaed088db1b2baa28` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 四、结论

- 6 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 交付说明回填 R1 提交 SHA 后的终版（收口笔 `f6610d4`）已按收口提交 Git blob 核验：13467 字节，SHA-256 `bec9b949e7e66ae093abd513f883b3a220bc37956158ba5425158fe3e77b8a0f`，逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本回执只代表 B1-R1 候选标记过度归类修正复核关闭，不代表分类回填 / 完结自动写回完成，不自行启动下一批。
