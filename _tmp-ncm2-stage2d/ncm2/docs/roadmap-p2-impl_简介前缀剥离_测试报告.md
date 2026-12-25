# NCM2 P2 简介前缀剥离 —— 测试报告

> 批次：NCM2-P2-IMPL
> 环境：Debian/Ubuntu Linux x86_64（内核 6.6.95-amd64），Python 3.12.11，pytest 9.2.0，`QT_QPA_PLATFORM=offscreen`，`PYTHONPATH=src`
> 测试目录：`_tmp-ncm2-stage2d/ncm2/`

## 1. 测试命令

```bash
cd _tmp-ncm2-stage2d/ncm2
QT_QPA_PLATFORM=offscreen PYTHONPATH=src pytest tests/test_ncm2_p1b_rules_data.py \
  tests/test_ncm2_p1b_engine.py tests/test_ncm2_p1b_ad_diagnosis.py \
  tests/test_ncm2_p1b_suggestion.py tests/test_ncm2_p1b_service.py \
  tests/test_ncm2_p1b_ui.py -q
```

全量：

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=src pytest tests/ -q
```

## 2. 结果汇总（真实结果，未冒充 Windows）

| 项 | 结果 |
| --- | --- |
| P1-B 定向六文件 | **127 passed**（`test_ncm2_p1b_ad_diagnosis.py` 68 例，其中本批新增 37 例；其余五文件沿用 P1-B 回归） |
| 全量回归 | **1411 passed, 1 failed, 2 skipped** |
| 全量唯一失败 | `tests/test_archive_service.py::test_concurrent_archive_same_target_at_most_one_wins`（并发归档「同目标至多一方胜出」竞态用例） |
| 失败排查 | 归档链路源码不 import 本批诊断模块（`ad_diagnosis`/`adlexicon`），与前缀剥离无调用链；单独复跑该用例 **passed**，复跑整个 `test_archive_service.py` **35 passed**。判定为既有并发竞态偶发（flaky），非本批回归。 |
| 2 skipped | Windows 专用用例，Linux 环境如实跳过。 |

### Windows 测试状态

**本批未运行 Windows 测试**。当前为 Linux x86_64 隔离环境，无 Windows/NTFS 运行条件；上述结果均为 Linux offscreen 结果，不冒充 Windows 结果。Windows 行为待 Windows 专项环境实测。

## 3. 本批测试覆盖（对照任务书第四节）

| # | 要求覆盖项 | 对应用例 | 结果 |
| --- | --- | --- | --- |
| 1 | 15 条规则逐条正向匹配 | `test_prefix_strip_positive_by_rule`（参数化 15 例） | 通过 |
| 2 | 每条规则对应反向样例 | `test_prefix_strip_negative_samples_not_stripped`（参数化 11 例） | 通过 |
| 3 | 前缀剥离后 changed 正确性 | `test_diagnose_summary_prefix_only_no_ad`、`test_diagnose_summary_protects_title_author_plot` | 通过 |
| 4 | 只有前缀、没有广告词的简介 | `test_diagnose_summary_prefix_only_no_ad` | 通过 |
| 5 | 前缀加广告词的简介 | `test_diagnose_summary_prefix_plus_ad` | 通过 |
| 6 | 前缀位于简介中间而非开头 | `test_diagnose_summary_prefix_in_middle_not_stripped` | 通过 |
| 7 | 空简介和短简介 | `test_diagnose_summary_empty_and_short_with_prefix`（既有空简介早退用例沿用） | 通过 |
| 8 | 连续重复前缀 | `test_prefix_strip_repeated_prefix` | 通过 |
| 9 | 剥离后内容为空 | `test_prefix_strip_can_leave_empty` | 通过 |
| 10 | 未匹配前缀 | `test_prefix_strip_untouched_plain_text` | 通过 |
| 11 | 正常书名/作者/剧情/符号误剥保护 | `test_diagnose_summary_protects_title_author_plot`、反向样例集 | 通过 |
| 12 | NCM1 与 NCM2 对照 | `test_prefix_matches_ncm1_snapshot_when_present`（快照存在时逐条比对 pattern/flags/剥离输出；无快照则 skip） | 通过 |
| 13 | P1-B 全部既有回归 | 定向六文件 127 例 | 通过 |
| 14 | 并发诊断与规则上下文隔离 | `test_diagnose_summary_prefix_concurrent_isolation`（沿用 P1-B `test_extra_keywords_concurrent_isolation` 快照隔离） | 通过 |

## 4. 对照测试口径

- 参照基准：NCM1 固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4` 本地快照 `adclean.py`，不凭文档手写预期。
- 本地取证：`exec` 快照 L70–L111 片段（仅依赖 `re`，剥离 `.completion_scan`/`.adlexicon`/`.parsers.txt` 相对导入），在真实实现上跑正向/反向样例固化预期；再与 NCM2 `strip_meta_prefix` 逐样例比对，28 个样例 0 不一致，15 条 `pattern` 与 `flags` 逐条一致。
- 快照不随测试包分发：随包回归用例内联 NCM1 真实跑出的预期值；快照存在时由动态对应用例重复逐字比对。

## 5. 未覆盖 / 待后续

- 书尾垃圾行、命名清理、byline/titleclean、规则持久化、重扫与清洗写回均不属本批，无对应测试。
- Windows/NTFS 行为未实测。
