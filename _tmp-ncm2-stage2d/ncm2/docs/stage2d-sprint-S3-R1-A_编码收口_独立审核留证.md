# S3-R1 A 模块（编码可信度双门槛收口）独立审核留证

> 状态：等待 ChatGPT 独立审核；审核通过前不合并 main、不启动 B 模块。
> 基线：main `fef82581b9dde14ec3c44acb54dec32a926b2bef`（本地与 origin/main 平齐，未变化）。
> 功能分支：`feature/import-review-loop`。
> 环境：隔离 Linux VM（无头），`QT_QPA_PLATFORM=offscreen`；隔离临时目录 + 隔离 SQLite；未触正式库、正式资料目录、真实云端与真实凭据。

## 一、提交记录

| 角色 | 完整 SHA | 说明 |
|---|---|---|
| 功能提交（初版） | `5ed5b33c02a0934c88484a1c3eb0916538e91c3c` | A 模块功能代码 + 定向测试（src/tests） |
| 功能提交（本轮修订） | `ce7206a3723fe82e763d5e7076498adfa1455676` | 替换数以解码文本为准，修正 UTF-16/GB18030 源自带 U+FFFD 识别 |
| 约束留证提交 | `399f7fcd8de2ebaa973825d1b156289ad6deb1fc` | 并入审核补充施工约束与 Writer 受控创建核对结论（纯文档） |
| 本测试留证提交 | 见本节末"交付说明"（提交后由交付清单给出） | 本留证文档 |

分支历史（`origin/main..feature/import-review-loop`）：

```
ce7206a fix(S3-R1 A): 替换数以解码文本为准，修正 UTF-16/GB18030 源自带 U+FFFD 识别
5ed5b33 feat(S3-R1 A): 编码可信度双门槛收口，少量源自带替换符不再误杀
399f7fc docs(S3-R1): 并入审核补充施工约束与 Writer 受控创建核对结论（纯文档，src/tests 零改动）
```

### 本轮修订说明（审核反馈闭环）

- 初版 `_count_source_fffd` 按原始字节的 UTF-8 序列 `EF BF BD` 计数，只对 UTF-8 成立；UTF-16 / GB18030 下源自带替换符可能被误判为解码产生，原始字节相似序列也可能与实际解码文本不对应。
- 修订后：strict 候选链下 codec 遇错直接抛错、不注入替换符；替换符数量**只以解码后文本** `text.count("�")` 为准，不再按原始字节反推。
- 覆盖 UTF-8 BOM、无 BOM UTF-8、UTF-16 BOM、GB18030；保留 NUL / 控制字符 / latin-1 严格可读率规则。

## 二、功能范围（A：TXT 编码误判修复）

- 非 latin-1 解码采用可读率 + 替换符占比双门槛：替换符占比 ≤ 0.5%，同时满足既有可读率门槛，才允许自动可信。
- 区分源文件原本就含 U+FFFD 与解码过程中产生的替换符：strict 候选链不插入替换符，替换数以解码后文本为准，不按原始字节 UTF-8 序列反推。
- 高可读率、仅极少源文件自带丢字字符的正常中文 TXT，不再被一票否决。
- 真乱码、替换符密集、低可读率仍进人工复核，不自动放行。
- latin-1 继续严格可读率判断，不把替换符占比作为放行保证。
- 保留 NUL、异常控制字符拒绝规则。
- 不可信条目把具体原因带出到任务结果（`unreliable_reason` → `reason`）。

## 三、改动文件清单与指纹

| 文件（相对仓库根 `_tmp-ncm2-stage2d/ncm2/`） | 字节 | 行数 | SHA256 | blob SHA |
|---|---:|---:|---|---|
| `src/ncm2/library/ingest/encoding.py` | 7880 | 217 | `0f397f28a7a9dbab1a840175e652fa801705c0ff61f5ecd9bd1f0b96ef333106` | `d8685d401e72d5a0cd79ea5a82407587d3fcd8b1` |
| `src/ncm2/library/ingest/service.py` | 45285 | 1036 | `e3cc33aad98f257bf696eb58834319764e57d9f8135a5057e1fb3387620ed619` | `f1514c465e550d8991062c77cd96a938f8f01b1e` |
| `tests/test_ingest_pipeline.py` | 25606 | 675 | `ce83550d69a277e10429430ebc8cf63112bd7b40d6e72969f112df3d1dbe5f12` | `ec73dc0021bc88a166b6b917d3d22098cd39d4bd` |

> blob SHA 与仓库内对象一致；如需跨环境复核，以 `git hash-object <file>` 比对。service.py 为本轮修订前既有改动，未在本轮再改。

## 四、测试报告（隔离环境自测，非 ChatGPT 独立验证）

### 4.1 定向（流水线）

- 命令：`QT_QPA_PLATFORM=offscreen python3 -m pytest tests/test_ingest_pipeline.py -q`
- 结果：**34 passed**，耗时 7.63s，0 failed。

### 4.2 相邻复用服务回归（共享 `decode_bytes` 口径）

- 命令：`QT_QPA_PLATFORM=offscreen python3 -m pytest tests/test_preview_service.py tests/test_rating_scan_service.py tests/test_c2c5_ad_clean_service.py tests/test_completion_scan_b1.py tests/test_ncm2_d85_r2_rules_catalog.py tests/test_d7_e4_clean_service.py -q`
- 结果：**90 passed**，耗时 21.04s，0 failed。

### 4.3 本模块新增定向用例

1. `test_utf8_with_few_own_fffd_still_reliable`：正常中文 + 极少量源自带 U+FFFD（占比 ≤0.5%）→ 可信入库，不误杀。
2. `test_utf16_with_few_fffd_still_reliable`：UTF-16 文件自带少量 U+FFFD → 通过可信度判断并入库。
3. `test_gb18030_with_few_fffd_still_reliable`：GB18030 文件自带少量 U+FFFD → 通过可信度判断并入库。
4. `test_utf8_dense_fffd_marked_unreliable`：可读率达标但替换符占比超阈值 → 不可信，待复核，不入库，原因含"替换符"。
5. `test_decode_bytes_fffd_counted_from_decoded_text`：UTF-16 / GB18030 少量自带替换符放行；UTF-8 / GB18030 密集替换符待复核。
6. `test_decode_bytes_byte_sequence_without_fffd_not_misjudged`：原始字节含相似序列但解码文本无 U+FFFD，不按字节序列误判。

### 4.4 未执行项

- 未跑全量回归（按本批要求留待批次收口）。
- 未做 Windows 实机构建 / GUI 启动验证（隔离 VM 无头，打包与试用留到收口后）。

## 五、固定链接

- 最新功能提交 patch：`https://github.com/loriYu/AO3Reader/commit/ce7206a3723fe82e763d5e7076498adfa1455676.patch`
- 功能 compare（base `fef8258` → head `ce7206a`）：`https://github.com/loriYu/AO3Reader/compare/fef82581b9dde14ec3c44acb54dec32a926b2bef..ce7206a3723fe82e763d5e7076498adfa1455676`
- encoding.py Raw：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/import-review-loop/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/encoding.py`
- service.py Raw：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/import-review-loop/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/service.py`
- 测试文件 Raw：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/import-review-loop/_tmp-ncm2-stage2d/ncm2/tests/test_ingest_pipeline.py`

## 六、边界与未决

- 本批 A 仅收口编码可信度判定；B（ZIP 密码解压 / 密码库）、C（原因可见展示层）、D1（历史被挡回看）、E（待复核池）均未开工。
- 分级打星仍为服务层 dry-run，未接 UI。
- 未做 apply 回填；未连接真实云端、未使用真实凭据；未清空或覆盖任何资料。
- 未合并 main；功能分支尚未在远端合并。
- 范围边界：不扩 RAR/.7z/tar/gz/EPUB 等格式；不动 F-4c；不重开已关闭批次。
