# NCM2-P2-R2-R1 · JUNK_STRONG 规则字符差异复核与对照加固 · 交付说明

> 开工基线：代码 `23edd9610af75617a1b7709aace5de2276959df0`；本批功能提交 `b76debd7e6714e0cb43ab720173fb1612122412a`。
> NCM1 对照固定基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/`）。
> 复核议题：独立复核指出 `JUNK_STRONG` 中「整理」后括号应为 N1 全角左方括号 `【`（U+3010），疑似被写成白色方括号 `〖`（U+3016）。

## 一、复核结论（证据优先）

按固定 N1 快照逐字节、逐 token 复核当前 HEAD 源码：

- `JUNK_STRONG.pattern` 与 N1 `completion_scan.py` 快照 **97 个候选 token 1:1 完全一致**；`JUNK_WEAK`、`DECOR` 的 `pattern` / `flags` 同样一致。
- 字节级扫描：源码 `【`（U+3010，UTF-8 `E3 80 90`）出现 2 次，`〖`（U+3016，UTF-8 `E3 80 96`）出现 **0 次**；「整理【」上下文为 `手机版|整理【|来自.{0,6}整理`，与 N1 快照一致。
- 独立下载当前 HEAD Raw 复扫：`【` 2 次、`〖` 0 次，字节数 / SHA256 与 Git blob 一致。

**结论：当前 HEAD 源码该字符已是 N1 的 `【`，未复现 `〖` 替代缺陷；本批源码字节零改动**（未为制造改动而改写正确字节）。为防止后续回归，本批加固了真实 N1 快照对照与字符边界用例，把该规则字符锁定在测试里。

## 二、本批实际改动（仅测试加固）

- `tests/test_ncm2_p2_r2_junk_line.py`：
  - 快照对照补全量断言：`JUNK_STRONG.pattern` / `flags`、`JUNK_WEAK.pattern` / `flags`、`DECOR.pattern` / `flags`，以及 `is_junk_line` 在正 / 反 / 混合语料上的 N1==N2 输出；
  - 新增字符锁定断言：`JUNK_STRONG.pattern` 含 `【`、不含 `〖`，N1 快照侧同样断言；
  - 新增边界用例 `test_junk_bracket_character_boundary_n1_parity`：`整理【正文` 命中强特征，`整理〖正文` 不命中该强特征，N1 / N2 判定一致；
  - 新增独立（不依赖快照）边界用例 `test_junk_bracket_strong_branch_boundary`，直接断言 `JUNK_STRONG.search` 强特征分支。
- 生产源码：`library/ingest/completion_signals.py` **零改动**；未改 `strip_tail_junk` / `classify` 编排；未做正文删除、落盘、数据库写回或云端操作。

## 三、对照口径

- 测试规则全部从固定 SHA 的真实 N1 快照加载（`completion_scan.py` 提取常量、`adclean.py` AST 提取复用件），未手写复制一份所谓 N1 预期规则；快照缺失时对应用例 `pytest.skip`，本环境快照存在，用例真实执行通过。
- 强特征边界直接断言 `JUNK_STRONG.search`，隔离强特征分支；弱特征「整理」可能单独命中的情形不在本边界内，避免误判。

## 四、明确暂缓（沿用 R2 边界）

正文 / 书尾实际删除与清洗落盘；人工裁决 UI；规则词库持久化或编辑 UI；简介回填、标签抽取；L2 本地写回与 L3 云端闭环；其他后续批次。

## 五、测试与证据

- 定向 / 全量结果见 `_测试记录.txt`；Raw 指纹核验见 `_Raw指纹核验记录.md`。

## 六、Windows 未测项

当前仅 vm Linux 在线，无 Windows 实机挂载；本批为纯函数规则对照，Linux offscreen 结果不冒充 Windows 端到端结论。
