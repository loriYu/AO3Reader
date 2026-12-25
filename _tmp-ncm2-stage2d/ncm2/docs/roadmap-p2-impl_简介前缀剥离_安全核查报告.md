# NCM2 P2 简介前缀剥离 —— 安全核查报告

> 批次：NCM2-P2-IMPL
> 核查对象：`src/ncm2/rules/ad_diagnosis.py`（本批改动）、`tests/test_ncm2_p1b_ad_diagnosis.py`（本批新增用例）

## 1. 只读诊断边界

| 核查项 | 结论 |
| --- | --- |
| 文件写回 | 未写任何资料文件；`diagnose_summary` 仅返回建议文本与判定字段，不落盘 |
| 数据库 | 未修改数据库结构；未连接正式资料库；未执行 `UPDATE/DELETE/INSERT` |
| 云端 | 未上传/下载/删除/覆盖/迁移任何资料；未访问云端存储 |
| 规则持久化 | 未新增规则表、`rules.json` 或规则 CRUD；额外广告词/正则仍经诊断快照上下文临时传入 |
| 网络/Qt 依赖 | 诊断层 import 仅 `re`、`typing.Sequence`、内部 `.adlexicon`/`.engine`；无 `http`/`socket`/`urllib`/`pathlib`/`PySide6`/`PyQt`/`sqlite3`/`sqlalchemy`，无 `open()`/`print()`/`logging` |

## 2. 隐私与摘要口径

- 前缀剥离规则为代码内建只读常量，不写入广告词明文到日志或普通审计记录。
- `rule_digest` 沿用 P1-B 口径：前缀正则属诊断规则族，不纳入摘要；未通过手改 `RULE_SET_VERSION` 掩盖摘要范围。
- 诊断结果不回传原始简介之外的敏感上下文；测试用例均为虚构样例，不含真实书目/账号信息。

## 3. 状态隔离与并发

- `strip_meta_prefix` 为纯函数，无模块级可变词表；`_PREFIX_PATTERNS` 为编译后不可变常量列表。
- 额外广告词/正则仍经 P1-B 不可变 `DiagnosisContext` 快照传入；同一次诊断的正文/书头/简介/建议共用同一快照，不重复消费生成器。
- 并发诊断互不污染：`test_diagnose_summary_prefix_concurrent_isolation` 与既有 `test_extra_keywords_concurrent_isolation` 覆盖。

## 4. 误剥保护

- 15 条正则逐字沿用 NCM1 匹配范围，未为提高命中率扩大匹配区间。
- 反向样例覆盖：正常书名、作者、剧情正文、短标题、中间位置的方括号标签、普通符号串；测试断言这些文本不被剥、`changed=False`。
- 仅锚定简介开头（`^`）的规则不剥中间标记；前瞻/排除集与 NCM1 一致。

## 5. 既有安全机制

- 未削弱现有安全授权、审计留痕与写入保护；未绕过任何 fail-closed 闸门。
- 归档/备份/恢复链路本批未触碰。

## 6. 遗留风险

1. Windows/NTFS 路径与编码行为未在本环境实测。
2. 前缀正则个别条目在 NCM1 既有实现下对无空格后续标记串存在贪婪吃光行为（如规则 #7 对无空格正文串）；本批忠实迁移，未擅自收紧或改写，行为与 NCM1 一致；后续若调整需以对照测试为准。
