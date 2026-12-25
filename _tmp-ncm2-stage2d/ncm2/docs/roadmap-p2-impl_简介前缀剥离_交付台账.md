# NCM2 P2 简介前缀元信息剥离 —— 交付台账

> 任务编号：NCM2-P2-IMPL
> 仓库：https://github.com/loriYu/AO3Reader
> NCM1 固定参考 SHA：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
> P1-B 最终 HEAD：`43e21c39e642fd72a53f7d5ccc1a8583ce97c722`
> 工作起点 HEAD：`ea6d27aedf2276885c5123be80301b5d307a22e1`

## 1. 基线与同步状态

| 项 | 值 |
| --- | --- |
| 起点基线 | `ea6d27aedf2276885c5123be80301b5d307a22e1`，与 `origin/main` 一致；纸面基线 `2c898e4` 为祖先 |
| 远端核对 | 远端相对 `2c898e4` 仅含两笔已批准闭环矩阵文档更新（`6cdb1e9`、`ea6d27a`），无源码/测试改动；未覆盖或回退他人提交 |
| 工作区 | 本批 tracked 文件已提交；`__pycache__/`、`dev/`、`logs/` 为未跟踪本地产物，未入库 |

## 2. 提交链

| 序号 | 提交 SHA | 父提交 | 说明 |
| --- | --- | --- | --- |
| P2-1 | `e5fda8e7c9c7fe8545c3a59105c783bb0470cd88` | `ea6d27aedf2276885c5123be80301b5d307a22e1` | feat(ncm2-p2): 迁入 NCM1 简介前缀站点元信息剥离（15 条前缀正则 + strip_meta_prefix），接入 diagnose_summary 只读简介诊断链路；补逐条正反/changed/中间前缀/空短/重复前缀/误剥保护/NCM1 快照对照/并发隔离测试 |
| P2-2 | `41f8755340f9620e8e0a9f2f4c6d4a3f197093d6` | `e5fda8e7c9c7fe8545c3a59105c783bb0470cd88` | docs(ncm2-p2): 回填实施/迁移核对/测试/安全四份报告 |
| P2-3 | `2d3beb8ff425043a0db5c87754f516a5601d10eb` | `41f8755340f9620e8e0a9f2f4c6d4a3f197093d6` | docs(ncm2-p2): 交付台账提交链、固定 SHA 链接与 Raw 指纹明细（自指初版） |
| P2-4 | 本台账自指收口提交 | `2d3beb8ff425043a0db5c87754f516a5601d10eb` | docs(ncm2-p2): 回填 Raw 逐字节核验 PASS 结论（自指收口；最终 SHA 以推送后 HEAD 为准） |

## 3. 修改文件清单

### 3.1 修改业务源码

- `src/ncm2/rules/ad_diagnosis.py`
  - 新增 `_PREFIX_PATTERNS`（15 条，顺序/表达式/flags 与 NCM1 逐字一致）；
  - 新增纯函数 `strip_meta_prefix(text, rounds=30)`（去 `\r`、去 BOM、循环剥前缀直到无变化）；
  - `diagnose_summary` 入口先剥前缀，句级诊断/建议基于剥离后文本；`changed` 短路纳入前缀是否被剥状态。

### 3.2 修改测试

- `tests/test_ncm2_p1b_ad_diagnosis.py`：追加 P2 前缀用例 37 例（15 条逐条正向参数化、11 条反向参数化、重复前缀、剥离为空、纯文本未动、仅前缀无广告、前缀加广告、中间前缀不剥、空/短简介、书名作者剧情误剥保护、并发隔离、NCM1 快照动态对照）。

### 3.3 交付文档（`docs/`）

- `roadmap-p2-impl_简介前缀剥离_迁移核对表.md`
- `roadmap-p2-impl_简介前缀剥离迁入_实施报告.md`
- `roadmap-p2-impl_简介前缀剥离_测试报告.md`
- `roadmap-p2-impl_简介前缀剥离_安全核查报告.md`
- 本台账（`roadmap-p2-impl_简介前缀剥离_交付台账.md`）

## 4. 测试结果

| 项 | 结果 |
| --- | --- |
| P1-B 定向六文件 | **127 passed**（`test_ncm2_p1b_ad_diagnosis.py` 68 例，含本批新增 37 例） |
| 全量回归 | **1411 passed, 1 failed, 2 skipped** |
| 全量唯一失败 | `test_archive_service.py::test_concurrent_archive_same_target_at_most_one_wins`（并发归档竞态偶发）；归档链路不引用诊断模块，单独复跑 passed、整文件 35 passed，判定非本批回归 |
| 2 skipped | Windows 专用用例，Linux 如实跳过 |
| 环境 | Debian/Ubuntu Linux x86_64，Python 3.12.11，pytest 9.2.0，offscreen Qt |
| Windows | **本批未运行 Windows 测试**，Linux 结果不冒充 Windows |

## 5. 审核材料链接（固定 SHA，不随 main 漂移）

> 源码/测试取 P2-1 `e5fda8e7`；四份非台账报告取 P2-2 `41f8755`；台账取 P2-3 自指 HEAD。

### 5.1 四份报告

| 材料 | blob | Raw |
| --- | --- | --- |
| 迁移核对表 | [blob](https://github.com/loriYu/AO3Reader/blob/41f8755340f9620e8e0a9f2f4c6d4a3f197093d6/_tmp-ncm2-stage2d/ncm2/docs/roadmap-p2-impl_%E7%AE%80%E4%BB%8B%E5%89%8D%E7%BC%80%E5%89%A5%E7%A6%BB_%E8%BF%81%E7%A7%BB%E6%A0%B8%E5%AF%B9%E8%A1%A8.md) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/41f8755340f9620e8e0a9f2f4c6d4a3f197093d6/_tmp-ncm2-stage2d/ncm2/docs/roadmap-p2-impl_%E7%AE%80%E4%BB%8B%E5%89%8D%E7%BC%80%E5%89%A5%E7%A6%BB_%E8%BF%81%E7%A7%BB%E6%A0%B8%E5%AF%B9%E8%A1%A8.md) |
| 实施报告 | [blob](https://github.com/loriYu/AO3Reader/blob/41f8755340f9620e8e0a9f2f4c6d4a3f197093d6/_tmp-ncm2-stage2d/ncm2/docs/roadmap-p2-impl_%E7%AE%80%E4%BB%8B%E5%89%8D%E7%BC%80%E5%89%A5%E7%A6%BB%E8%BF%81%E5%85%A5_%E5%AE%9E%E6%96%BD%E6%8A%A5%E5%91%8A.md) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/41f8755340f9620e8e0a9f2f4c6d4a3f197093d6/_tmp-ncm2-stage2d/ncm2/docs/roadmap-p2-impl_%E7%AE%80%E4%BB%8B%E5%89%8D%E7%BC%80%E5%89%A5%E7%A6%BB%E8%BF%81%E5%85%A5_%E5%AE%9E%E6%96%BD%E6%8A%A5%E5%91%8A.md) |
| 测试报告 | [blob](https://github.com/loriYu/AO3Reader/blob/41f8755340f9620e8e0a9f2f4c6d4a3f197093d6/_tmp-ncm2-stage2d/ncm2/docs/roadmap-p2-impl_%E7%AE%80%E4%BB%8B%E5%89%8D%E7%BC%80%E5%89%A5%E7%A6%BB_%E6%B5%8B%E8%AF%95%E6%8A%A5%E5%91%8A.md) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/41f8755340f9620e8e0a9f2f4c6d4a3f197093d6/_tmp-ncm2-stage2d/ncm2/docs/roadmap-p2-impl_%E7%AE%80%E4%BB%8B%E5%89%8D%E7%BC%80%E5%89%A5%E7%A6%BB_%E6%B5%8B%E8%AF%95%E6%8A%A5%E5%91%8A.md) |
| 安全核查报告 | [blob](https://github.com/loriYu/AO3Reader/blob/41f8755340f9620e8e0a9f2f4c6d4a3f197093d6/_tmp-ncm2-stage2d/ncm2/docs/roadmap-p2-impl_%E7%AE%80%E4%BB%8B%E5%89%8D%E7%BC%80%E5%89%A5%E7%A6%BB_%E5%AE%89%E5%85%A8%E6%A0%B8%E6%9F%A5%E6%8A%A5%E5%91%8A.md) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/41f8755340f9620e8e0a9f2f4c6d4a3f197093d6/_tmp-ncm2-stage2d/ncm2/docs/roadmap-p2-impl_%E7%AE%80%E4%BB%8B%E5%89%8D%E7%BC%80%E5%89%A5%E7%A6%BB_%E5%AE%89%E5%85%A8%E6%A0%B8%E6%9F%A5%E6%8A%A5%E5%91%8A.md) |

### 5.2 源码与测试（P2-1 `e5fda8e7`）

| 文件 | blob | Raw |
| --- | --- | --- |
| `rules/ad_diagnosis.py` | [blob](https://github.com/loriYu/AO3Reader/blob/e5fda8e7c9c7fe8545c3a59105c783bb0470cd88/_tmp-ncm2-stage2d/ncm2/src/ncm2/rules/ad_diagnosis.py) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/e5fda8e7c9c7fe8545c3a59105c783bb0470cd88/_tmp-ncm2-stage2d/ncm2/src/ncm2/rules/ad_diagnosis.py) |
| `test_ncm2_p1b_ad_diagnosis.py` | [blob](https://github.com/loriYu/AO3Reader/blob/e5fda8e7c9c7fe8545c3a59105c783bb0470cd88/_tmp-ncm2-stage2d/ncm2/tests/test_ncm2_p1b_ad_diagnosis.py) | [raw](https://raw.githubusercontent.com/loriYu/AO3Reader/e5fda8e7c9c7fe8545c3a59105c783bb0470cd88/_tmp-ncm2-stage2d/ncm2/tests/test_ncm2_p1b_ad_diagnosis.py) |

### 5.3 文件指纹明细

| 文件 | git blob SHA1 | 字节数 | SHA-256 前 16 位 | Raw 核验 |
| --- | --- | --- | --- | --- |
| `rules/ad_diagnosis.py` | `3b51b40aab16742a5bddfcc8aa737d71a708c53a` | 26146 | `a9ec1786aef05ce4` | PASS（HTTP 200，CL=下载=本地，SHA-256 一致） |
| `test_ncm2_p1b_ad_diagnosis.py` | `f21fa34f77f87f383d006c69dff6544f02bc2632` | 18324 | `c0b86a2f843d3b9e` | PASS（同上） |
| 迁移核对表 | `b669036975634cb47fd1768b2831bf06170373ca` | 5325 | `d26ffd14124d373c` | PASS（同上） |
| 实施报告 | `ae51f8c5436343e5d91d49ee92ff254e31258d56` | 5183 | `8fcd1928cd8e7c91` | PASS（同上） |
| 测试报告 | `c1a5a624051ead7b2e49924ec07cfa464eca7044` | 4273 | `345305d377b2a917` | PASS（同上） |
| 安全核查报告 | `7cf9ca086d66c08ae35a07d211dc2d772cd5b4f5` | 2718 | `ec95ab826b8e0dad` | PASS（同上） |
| 交付台账（自指 P2-4） | 以最终交付回复为准 | 8594+ | `7ac1b033578037f8`（P2-3 版） | 以最终交付回复为准 |

## 6. 安全边界

- 本批为 L1 只读识别/建议层；不写文件、不写库、不触云端。
- 不新增数据库表、不写 `rules.json`、不实现规则持久化编辑。
- 未接入 byline/titleclean、书尾垃圾行判定、规则生成；未启动 L2 本地写回与 L3 云端闭环。

## 7. 未解决事项

1. 书尾垃圾行判定（`completion_scan.is_junk_line`）—— 完结/L2 专题。
2. 广告词库持久化、规则 CRUD/启停/管理 UI —— 持久化口径拍板后实施。
3. 旧资料重扫、清洗预览确认、单本/批量清洗与写回 —— 广告清洗闭环批次，复用 P1-B 诊断上下文与规则摘要机制。
4. 简介重抽完整链路（DB 读 + 本地写回）—— L2 授权后实施。
5. Windows/NTFS 行为待 Windows 专项实测。

## 8. 本轮是否修改业务源码/测试/数据库

- 业务源码：仅 `rules/ad_diagnosis.py`（前缀规则 + 剥离函数 + 诊断链路接入），未扩范围。
- 测试代码：仅追加 `test_ncm2_p1b_ad_diagnosis.py` 前缀用例。
- 数据库：未修改结构；未写正式库；未执行真实资料处理。
