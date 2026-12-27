# D8-8 资料列表区间筛选 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 开工基线：`430daacf7d1ce766298c8d81aa963a6dad3bc14c`（= `origin/main`）。
- 提交链：
  - D8-8-1 `4ec8315`（父 = `430daac`）：源码 / 测试 / 映射表 / 矩阵。
  - D8-8-2 `8db26e419eb0a71659906df926d81f8cc4e1ab3d`（父 = `4ec8315`）：交付说明 / 定向与全量结果 / Windows 未运行记录。
  - 核验时 `HEAD = origin/main = 8db26e4`。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交 `8db26e4` 下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git cat-file blob HEAD:<rel>` 的 Git blob 逐字节比对并计算 SHA-256；不一致项单独报告，不改写预期值。
- 约束遵守：未改 Writer / ORM / DB Schema / Gateway / Cloud / 任务调度器；未连正式库、正式资料目录或真实云盘；未启动其他批次或下一批。

## 二、逐文件核验结果（D8-8-1 提交 `4ec8315`，5/5 通过）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `src/ncm2/library/range_filter.py` | 200 | 2925 | 2925 | 2925 | 逐字节一致 | PASS |
| 2 | `src/ncm2/ui/pages/library_page.py` | 200 | 25738 | 25738 | 25738 | 逐字节一致 | PASS |
| 3 | `tests/test_ncm2_d88_range_filter.py` | 200 | 6778 | 6778 | 6778 | 逐字节一致 | PASS |
| 4 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 70122 | 70122 | 70122 | 逐字节一致 | PASS |
| 5 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 52951 | 52951 | 52951 | 逐字节一致 | PASS |

## 三、D8-8-1 Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/range_filter.py` | 2925 | `97c6722879f8a8de1a25eb67c86798b868aaf6ef42f5ff31255c477baea20e22` |
| `src/ncm2/ui/pages/library_page.py` | 25738 | `4558c6bd40665eafe90fa1df1e50703091a22146de477dd2338675752784715d` |
| `tests/test_ncm2_d88_range_filter.py` | 6778 | `01d3de670cb2797d45eacab40c0e21cd65d202282e8bb1befbb0749924019793` |
| `docs/NCM2.0_新旧功能映射表.md` | 70122 | `fa06b6e0836c4a6a1dfb0e09cebf29bfeb12932bd66341e80deb67636abe49c5` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 52951 | `f47f0c1f6ebfa35571cd03ca2f539de6f9692d84061318a300f432375c7ab4e8` |

## 四、逐文件核验结果（D8-8-2 提交 `8db26e4`，4/4 通过）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 6 | `docs/…D8-8…交付说明.md` | 200 | 7950 | 7950 | 7950 | 逐字节一致 | PASS |
| 7 | `docs/…D8-8…Linux定向_result.txt` | 200 | 100 | 100 | 100 | 逐字节一致 | PASS |
| 8 | `docs/…D8-8…full_regression.txt` | 200 | 3747 | 3747 | 3747 | 逐字节一致 | PASS |
| 9 | `docs/…D8-8…windows_未运行记录.txt` | 200 | 1188 | 1188 | 1188 | 逐字节一致 | PASS |

## 五、D8-8-2 Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `docs/…D8-8…交付说明.md` | 7950 | `a4dfd76259847258921f757f04e25f62432aafd68bbcc9c7094434028f2cfd34` |
| `docs/…D8-8…Linux定向_result.txt` | 100 | `ea6a875f2f83c807161127d979722fe8f75500c102b8ee93f0003c0212367b83` |
| `docs/…D8-8…full_regression.txt` | 3747 | `8e24ce8fad14728585fe09f937976398d96a76de5b2e13d0acd429327a068bb2` |
| `docs/…D8-8…windows_未运行记录.txt` | 1188 | `480c9fd4abc0daeba6e947182fea344ce38d8981456a0948e9e8ff247f869f7a` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 六、结论

- D8-8-1 5 个文件、D8-8-2 4 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本回执只代表资料列表四维度区间筛选只读能力迁入，不代表元数据写回、分类回填、FTS 全文检索或统计仪表盘卡片完成，不自行启动下一批。
