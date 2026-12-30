# NCM2.0 F 剩余工作项四态核对与下一项定位（只读盘点）· Raw 指纹核验记录

- 开工基线：NCM2 HEAD `83e8ba0cbb2db9a7efa128efb55bc4be6c72a51c`（审计 8.2 收口核对已通过独立复核并关闭；E1–E4、F-1、F-2 已关闭）。
- 本批功能提交：`5b0e84990c87127f8544613b11ce0b79febf843e`（短 SHA `5b0e849`；main，已 push）；`git fetch origin main` 后本地 HEAD 与 `origin/main` 一致，无未推送差异。
- 本轮范围：只读核对批次 F 剩余工作项四态分类与下一项定位；`src/ncm2` 与 `tests/` 零改动，未新增测试用例，未重开 E1–E4 / F-1 / F-2 与已通过的审计 8.2 收口。
- 核验口径：按 HEAD `5b0e849` 下载 Raw，与 `git show HEAD:<rel>` 导出的 Git blob 逐字节比对（HTTP 状态 / 字节数 / SHA256 / Git blob SHA）；中文路径按 RFC 3986 百分号编码请求；请求带 `Cache-Control: no-cache`。Git blob SHA = `sha1("blob <size>\0" + body)`。本记录自身 blob 不回填核验，仅确认工作区干净。
- 结论：1 个纳入核验文件 Raw 均 HTTP 200，字节数、SHA256、Git blob SHA 一致；`BAD 0`。

## 台账文件（提交 `5b0e849`）

| 文件（项目内相对路径） | HTTP | 字节 | SHA256 | Git blob SHA | 比对 |
|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-F_剩余工作项四态核对与下一项定位_只读盘点.md` | 200 | 13218 | `0778dce3444b50de8b27d33caf472e52057def936635c9814c8bc4e463aa3b54` | `d242388b676b43174eab3d2fb49e7d47b6701ab8` | OK |

> 路径前缀：`_tmp-ncm2-stage2d/ncm2/`。

## 核验留痕

- 本轮零代码改动，测试读数沿用上一批已复跑基线：F 段定向 110 passed；E 段 + 安全三类定向 179 passed；D5/D6/D7 相关回归 241 passed / 2 skipped；全量 2442 passed / 17 skipped / 0 failed（17 skipped 均为平台分支 Windows-only / Linux-only 用例）。
- 四态结论：4a F5 隔离回滚、5a 依赖边界、5b 绕过四查为 A 隔离实现已有待独立复核；2a/2b/2c 为 B 已有隔离测试缺真实环境验收；3b 后台未实现类别、4b F 收尾验收报告为 C 尚未实现；4c 程序版本标记/程序回滚为 D 被挂账①/UV-10 与部署专题阻断。
- 未接真实 Cloudreve / WebDAV / S3；未使用真实凭据；未执行任何上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账修复 / 清理；缤纷 S3 既有对象未触碰；小蓝 Cloudreve/WebDAV 维持隔离；未启动 F5 正式发布与程序回滚；未进入 G 类最终销账；未混入 D-WIN 批次。
- 挂账继续保留：UV-1～UV-10、OI-4/OI-5/OI-6b、Windows 实机与 junction/重解析点覆盖、旧版 crypto 密文兼容、RAR/7z/EPUB/MOBI/PDF/AZW unsupported。
- 本批只读核对结论待 ChatGPT 独立源码复核；复核通过前不宣布 F 批次或 NCM2.0 正式验收通过，不进入 F 发布与回滚验收后续项，不新增 D8/G 类工作。
