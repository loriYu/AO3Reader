# R-merge1 Windows 实机验收与可分发构建 · Raw 指纹核验记录

- 核验 HEAD：`638281ee24c995ec9b16e6cd65ae33255279f4d1`（父 `1b15cc0e640b0271f93df436565b018e670ddda4`）；origin/main 同 HEAD。本记录文件自身 blob 在提交后复核（见备注）。
- 核验方式：`git show <HEAD>:<path>` 取本地 blob，与 `https://raw.githubusercontent.com/loriYu/AO3Reader/<HEAD>/<path>` 远端 Raw 逐字节比对；HTTP 状态、Content-Length、字节数、SHA-256 一致。

## 1. 本轮入库源码 / 文档 blob 核验（HEAD `ccd3a35`）

| 文件 | 字节 | SHA-256 | HTTP / 一致性 |
|---|---|---|---|
| `.gitignore` | 325 | `a131b6a47ca0f87eb07c7fcd29bb820699ffde93dd10ec21eb545e2b06a9f57f` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/README.md` | 2198 | `3df02a4de976204e5d8f1e68723adcf5169c14e3d7f0e402a5803c65b321e476` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/packaging/trial_launcher.py` | 563 | `f10c8b864a7a099ca92482270fed763d26d47af958ae52f26cae2a1d8f20ee25` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/packaging/ncm2_trial.spec` | 1350 | `56319563682dfcc56bcdde1e91c2386128d711c1e29e816af0c8429f6280bf52` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_R-merge1_第一版隔离试用交付说明.md` | 16824 | `c7188a4834710fe93d60e4d6357377a494c11d360aee922145e17349e526db59` | 200 / 逐字节一致 |
| `_tmp-ncm2-stage2d/ncm2/docs/stage2d-impl_R-merge1_测试记录.txt` | 6356 | `281396e21e8d3ff34631b5d315a034e2734a2310319c7d12e60295fc35c04f2d` | 200 / 逐字节一致 |

## 2. Windows 分发包产物指纹（不入版本库，Win11 实机打包）

| 产物 | 字节 | SHA-256 | 说明 |
|---|---|---|---|
| `NCM2-Trial-win64-ccd3a35.zip`（onedir 目录包） | 59,327,081 | `11fb8f786cbf828b81cda5f8069999725ce498f4d42c48e279365bd240fbda07` | 239 文件 / 压缩包 243 条目；解压独立启动冒烟通过 |
| 包内 `NCM2-Trial.exe` | 6,721,104 | `84bc08f1babf59ae12ca2bfe677f41b723089b89b588db5a02e0daf86549f676` | PyInstaller 6.22.3 onedir，runw 引导 |

- 打包规格：`packaging/ncm2_trial.spec`；打包命令见交付说明 §2.7。
- 产物隔离性：无 WebEngine；无 `.db / .sqlite / .ini / .env / 凭据 / 云端配置` 随包；打包入口固定 `run_trial([])`，不读 `NCM2_RUNTIME_MODE`。

## 3. 提交链

`26fab4e35a2c6286b5ee06f50efeffeb6ccb0a29` → `4e0c06c05204864e540e662aba81778f8ade3363`（confirm_books 分流）→ `5f1608d65f6cc28df94a3c84598a26ad9ce0f960`（R-merge1 盘点）→ `3a4c162ed3ff0f14da9233251061638933398bf4` → `47beaef9531f6304e549b3451ddef4dbd6e27ea0` → `5e79d3b20af84d61951e203dff1eb4ed3f534fb0` → `cd9fea9452a40d12610e0d67624d37c24837f7f1` → `a77d0d1243e06ba01d3a081be19b55afcbecccf7`（ps1 加固）→ `ccd3a354b0be04bed1c2bcdcd3d68a395943d430`（打包入口 / 规格）→ `be60fe61e6555be35cd1af93e5b5a2ea27b589e8` → `1b15cc0e640b0271f93df436565b018e670ddda4` → `638281ee24c995ec9b16e6cd65ae33255279f4d1`（指纹回填 / 核验记录链）。

## 备注

- 本记录文件自身 blob 的 SHA-256 在提交后由 `git show HEAD:<本文件>` / 远端 Raw 复核；记录内其余条目均为 HEAD blob 实测值。
- 本轮未改业务源码；未连正式库 / 正式资料目录 / 真实云端；缤纷 S3 暂停。
