# B2-b/1 识别 · 清洗 · 命名纯引擎迁移 · 交付说明

> 施工基线：NCM2 `6504dc5b9fb77677bfd46a7369811da0afdb83cf`（= `origin/main`，盘点文档提交）。
> NCM1 对照固定基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/`）。
> 状态：本切片为**纯函数引擎层**（无 Qt、无数据库访问、无文件写入、无网络）；服务层只读建议、三作用域受控写回、完结扫描批量回写与 UI 见后续切片。
> 安全边界不变：不接触 NCM1 正式库 / 正式资料目录 / 真实云端；缤纷 S3 继续暂停；不解除生产授权、PolicyGate、审计、fail-closed、试用根身份绑定；不删改现有试用数据；来源读取放宽批次继续暂停（四项安全问题保留未解决）。

## 一、本切片迁入内容（行为对齐 NCM1 固定 SHA）

| NCM1 模块 | NCM2 落点 | 迁入能力 |
|---|---|---|
| `core/util.py` `cn_to_int` / `text_units` | `library/ingest/recognition.py` | 中文 / 全角 / 阿拉伯数字 → 整数（含 十 / 百 / 千 / 万）；字符数 / 去空白 / 中文字 / 有效字数统计 |
| `modules/mojibake.py` | `library/ingest/recognition.py` | `looks_mojibake` / `decode_mojibake` / `decode_inline`：CP437→GBK 乱码回逆，不可信时原样返回 |
| `modules/byline.py` | `library/ingest/recognition.py` | `extract_author_byline`：开头「作者：」→ 行尾「xxx 著」→ 中文后 `by xxx`，坏名过滤，抓不到返回空串 |
| `modules/naming.py` | `library/ingest/naming_rules.py` | `sanitize` / `authors_to_text` / `strip_version_tags` / `build_name` / `versioned_name`，签名与 NCM1 一致 |
| `modules/titleclean.py` | `library/ingest/title_clean.py` | `clean_title`：去 `未识别_` 前缀、去书名号、去 `by 作者` 残留、剥结尾 / 中间标签括号，返回 (建议书名, 改动说明, 风险级) |
| `modules/identify.py` | `library/ingest/identify.py` | `Identity` / `FileParse`（ParseResult 等价结构）/ `parse_filename` / `identify` / `preview_name_rule` / `validate_name_rule` / `normalize_name_rule` / `context_completion` / `pure_extra` / `extra_hint` / `similar` / `normalize` / `clean_author`；多类型括号剥离、作者标记、by 切分、更号 / 卷册 / 版本 / 状态 / 番外线索、本包正则 clean/capture |
| `modules/intro_clean.py` 判定部分 | `library/ingest/intro_clean.py` | `has_ad` / `judge`（changed / same / empty / still_ad），复用 `rules.ad_diagnosis` 既有广告正则 |
| `modules/reasons.py` `drop_category` | `library/reasons.py` | 按分类整条删原因、剩余用「；」拼回；对比结论半句随条目一并移除，不留僵尸原因 |

## 二、复用而非重复造轮子

- 规则替换 / 标签归类 / 正则 ReDoS 校验：复用 `rules/engine.py` 的 `apply` / `classify` / `check_pattern`，未另建规则存储。
- 广告句 / 站点统计 / 谐音群号 / 裸编号正则：复用 `rules/ad_diagnosis.py` 既有 `AD_SENTENCE` / `SITE_META` / `HOMOPHONE_AD` / `CODE_SPAN` / `normalize_digits`。
- 繁简归一 `zhconv`：环境未安装，与 NCM1 一致做可选降级（缺失退化为原文比较），不强制新增依赖。

## 三、明确未在本切片落地（后续切片）

- 简介重抽的读文编排（`read_head` / `summary_of` / `clean_head`）、勾选回填与全量清洗：经既有 `writer.preview_batch` / `apply_batch` / `undo` + 准入审计链路实现。
- 三作用域（选中 / 全部 / 单包）只读建议服务、修改前后差异、逐本成功 / 失败 / 跳过结果。
- 完结扫描勾选回写、送入待整理；`reasons.drop_category` 的业务接线。
- 三作用域 UI、重启重读与失败回退测试。

## 四、测试

- 新增隔离测试：`tests/test_b2b_recognition_engine.py`、`tests/test_b2b_identify_engine.py`、`tests/test_b2b_intro_clean.py`；扩充 `tests/test_reasons_b1.py`（`drop_category` 用例）。
- 定向：57 passed（含既有 reasons 套件）。
- 全量：见 `_测试记录.txt`。既有 flaky `tests/test_scheduler.py::test_concurrent_limit_one` 本轮全量通过、隔离单跑通过；历史偶发为并发时序抖动，非本切片改动引入（未改 scheduler 互斥逻辑）。

## 五、Windows 未测项

当前仅 vm Linux 在线，无 Windows 实机挂载；本切片纯函数逻辑的 Windows 行为待实机端到端验收，offscreen 结果不冒充 Windows 结论。
