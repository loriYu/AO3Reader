"""外部 7-Zip CLI 解压适配器（S3-R1 B-1）。

定位与口径（已审核裁决）：

- 加密 ZIP（ZipCrypto / AES method 99）统一交给外部 7-Zip / NanaZip CLI 解密；纯 Python
  stdlib ``zipfile`` 只解非加密包，不作加密包兜底。
- 本软件为个人本机使用，裁决接受密码经 ``-p<PASSWORD>`` 参数短暂出现在本机进程 argv；
  除此之外密码不得写入任务日志、任务结果、操作记录、审计事件或错误提示。适配器不持久化
  密码，也不把密码回带进任何对外结果文本；成功时仅在内存中回传所用密码，供上层继承与
  "保存密码"询问使用。
- 工具缺失与密码错误必须分开归类：定位不到可执行文件归工具缺失拒绝，不计入密码尝试次数，
  不得误报成密码错误。
- 适配器只向调用方给定的隔离暂存目录写产物，不选择解压路径、不删除原压缩包。条目级
  路径穿越 / 软链 / 文件数 / 总大小 / 嵌套深度复核由后续批次在产物落地后走既有
  ``safety`` / ``limits`` 收口，本模块不重复实现。

本模块为服务层：不弹 UI、不接数据库、不连云端；隔离测试通过注入假 runner 完成，不依赖
本机真实 7-Zip。
"""

from __future__ import annotations

import shutil
import subprocess
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from ....security.audit_service import redact

# ---- 尝试结果分类 ----

#: 解压成功。
SEVENZIP_OK = "ok"
#: 候选密码错误（口令不对，而非包损坏或工具问题）。
SEVENZIP_WRONG_PASSWORD = "wrong_password"
#: 定位不到 7-Zip 可执行文件；属环境缺工具，不计入密码错误。
SEVENZIP_TOOL_MISSING = "tool_missing"
#: 归档无法打开 / 损坏 / 被占用。
SEVENZIP_CORRUPT = "corrupt"
#: 加密 / 压缩算法后端不支持。
SEVENZIP_UNSUPPORTED = "unsupported"
#: 外部进程超时。
SEVENZIP_TIMEOUT = "timeout"
#: 其余调用失败（进程启动失败、未知返回码等）。
SEVENZIP_ERROR = "error"

#: 全部可识别分类。
SEVENZIP_STATUSES = frozenset({
    SEVENZIP_OK,
    SEVENZIP_WRONG_PASSWORD,
    SEVENZIP_TOOL_MISSING,
    SEVENZIP_CORRUPT,
    SEVENZIP_UNSUPPORTED,
    SEVENZIP_TIMEOUT,
    SEVENZIP_ERROR,
})

#: 7-Zip 常见安装位置（Windows）；Linux 下由 ``PATH`` / which 命中。
_WINDOWS_CANDIDATES = (
    r"C:\Program Files\7-Zip\7z.exe",
    r"C:\Program Files (x86)\7-Zip\7z.exe",
    r"C:\Program Files\NanaZip\NanaZip.exe",
)

#: which 依次尝试的可执行名。
_WHICH_NAMES = ("7z", "7za", "7zr", "7z.exe", "7za.exe", "NanaZipC.exe")

#: 密码错误输出提示（小写匹配）。
_PASSWORD_HINTS = (
    "wrong password",
    "password is incorrect",
    "can not open encrypted archive",
    "cannot open encrypted archive",
    "enter password",
    "data error in encrypted",
    "密码错误",
    "incorrect password",
)

#: 归档无法打开 / 损坏提示。
_CORRUPT_HINTS = ("cannot open", "can not open", "open archive")

#: 不支持算法提示。
_UNSUPPORTED_HINTS = (
    "unsupported method",
    "not implemented",
    "unsupported compression",
    "不支持",
)

#: 7z 输出尾部保留行数；错误提示只留少量定位信息，避免大段回显进结果。
_TAIL_LINES = 3
#: 错误提示字符上限。
_REASON_LIMIT = 300


class SevenZipError(RuntimeError):
    """适配器内部错误（不应逃逸到上层结果；调用方按 fail-closed 留痕）。"""


@dataclass(frozen=True)
class SevenZipResult:
    """单次 / 聚合解压尝试结果（不含密码明文文本）。

    ``used_password`` 仅在成功路径于内存中回传所用口令，供上层做嵌套继承与保存询问；
    不得写入日志、落库条目或对外报告。失败条目该字段恒为 ``None``。
    """

    status: str
    reason: str = ""
    exit_code: int = -1
    #: 本次是否携带密码尝试过（仅计数 / 留痕用，不记录口令本身）。
    attempted_with_password: bool = False
    # 口令不进入 dataclass 默认 repr（repr=False），避免日志 / 调试打印顺带带出明文；
    # 属性仍可在内存中读取，供嵌套继承与保存询问。
    used_password: str | None = field(default=None, repr=False)

    @property
    def ok(self) -> bool:
        return self.status == SEVENZIP_OK


def find_seven_zip(configured_path: str | Path = "") -> Path | None:
    """定位 7-Zip 可执行文件；找不到返回 ``None``（调用方归工具缺失，不得误判密码错误）。

    顺序：配置指定路径 → ``PATH`` 中可执行名 → Windows 常见安装位置。
    """
    configured = str(configured_path or "").strip()
    if configured:
        candidate = Path(configured)
        if candidate.is_file():
            return candidate
    for name in _WHICH_NAMES:
        found = shutil.which(name)
        if found:
            return Path(found)
    for raw in _WINDOWS_CANDIDATES:
        candidate = Path(raw)
        if candidate.is_file():
            return candidate
    return None


def archive_is_encrypted(path: Path) -> bool:
    """通过 ZIP 中央目录加密标记（flag bit 0）判断归档是否含加密条目。

    读中央目录不需要口令；归档打不开（非 ZIP / 损坏）时保守返回 ``False``，交由
    非加密解压路径与上层分类处理，不在此处臆断加密状态。
    """
    try:
        with zipfile.ZipFile(path) as zf:
            return any(safety_flag_encrypted(info) for info in zf.infolist())
    except (zipfile.BadZipFile, OSError, NotImplementedError):
        return False


def safety_flag_encrypted(info: Any) -> bool:
    """条目是否置加密标记（flag bit 0）。独立小函数便于单测复用。"""
    return bool(getattr(info, "flag_bits", 0) & 0x1)


def ordered_candidates(*groups: Iterable[str] | None) -> list[str]:
    """按给定分组顺序合并候选密码：去重、保序、剔除空串。

    分组顺序即尝试优先级：上层继承成功密码 → 用户选定列表 → 临时 / 包名提示密码。
    """
    result: list[str] = []
    seen: set[str] = set()
    for group in groups:
        if not group:
            continue
        for value in group:
            if value is None:
                continue
            value = str(value).strip()
            if not value or value in seen:
                continue
            seen.add(value)
            result.append(value)
    return result


def _decode_output(raw: bytes) -> str:
    for encoding in ("utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def _tail_reason(output: str) -> str:
    lines = [line.strip() for line in output.strip().splitlines() if line.strip()]
    tail = " / ".join(lines[-_TAIL_LINES:])
    tail = redact(tail)
    return tail[:_REASON_LIMIT]


def _classify(output: str, exit_code: int) -> str:
    lowered = output.lower()
    if any(hint in lowered for hint in _PASSWORD_HINTS):
        return SEVENZIP_WRONG_PASSWORD
    if any(hint in lowered for hint in _UNSUPPORTED_HINTS):
        return SEVENZIP_UNSUPPORTED
    if any(hint in lowered for hint in _CORRUPT_HINTS):
        return SEVENZIP_CORRUPT
    return SEVENZIP_ERROR


#: 进程 runner 签名：入参 argv，返回带 ``returncode`` / ``stdout`` 的对象。
Runner = Callable[..., Any]


class SevenZipAdapter:
    """外部 7-Zip 调用适配器；runner 可注入以便隔离测试。"""

    def __init__(
        self,
        executable: str | Path | None = None,
        runner: Runner | None = None,
        timeout_seconds: int = 900,
    ) -> None:
        self._executable = executable
        self._runner: Runner = runner or subprocess.run
        self._timeout = timeout_seconds

    # ---------- 定位 ----------

    def _resolve_exe(self) -> Path | None:
        if self._executable:
            candidate = Path(str(self._executable))
            # 真实 spawn（runner 未注入）时复核配置路径存在；注入 runner 的隔离测试
            # 仅用该路径作标识，不做文件存在性判定。
            if self._runner is subprocess.run and not candidate.is_file():
                return None
            return candidate
        return find_seven_zip()

    # ---------- 单次尝试 ----------

    def extract(
        self,
        archive: Path,
        dest: Path,
        password: str | None = None,
    ) -> SevenZipResult:
        """用单个口令（可为空）尝试解压 ``archive`` 到 ``dest``。

        失败分类不含口令；``password`` 仅用于构造 argv，不进入返回文本。
        """
        exe = self._resolve_exe()
        if exe is None:
            return SevenZipResult(
                status=SEVENZIP_TOOL_MISSING,
                reason="未找到 7-Zip 可执行文件，请在设置中指定 7z.exe 路径",
            )

        argv: list[str] = [str(exe), "x", "-y", "-bd", f"-o{dest}"]
        if password:
            argv.append(f"-p{password}")
        else:
            argv.append("-p")
        argv.append(str(archive))

        try:
            proc = self._runner(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=self._timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired:
            return SevenZipResult(
                status=SEVENZIP_TIMEOUT,
                reason=f"7-Zip 解压超时（>{self._timeout} 秒）",
                attempted_with_password=bool(password),
            )
        except OSError as exc:
            # 启动失败：只保留异常类型名；不拼异常消息（可能含路径 / 环境细节），
            # 口令位于 argv，不进入任何对外文本。
            return SevenZipResult(
                status=SEVENZIP_ERROR,
                reason=f"调用 7-Zip 失败: {type(exc).__name__}",
                attempted_with_password=bool(password),
            )

        output = _decode_output(getattr(proc, "stdout", b"") or b"")
        exit_code = int(getattr(proc, "returncode", -1))
        if exit_code == 0:
            return SevenZipResult(
                status=SEVENZIP_OK,
                exit_code=exit_code,
                attempted_with_password=bool(password),
                used_password=password or None,
            )

        status = _classify(output, exit_code)
        return SevenZipResult(
            status=status,
            reason=_tail_reason(output),
            exit_code=exit_code,
            attempted_with_password=bool(password),
        )

    # ---------- 按序候选 ----------

    def extract_with_candidates(
        self,
        archive: Path,
        dest: Path,
        candidates: Sequence[str],
    ) -> SevenZipResult:
        """按顺序逐个尝试候选口令；首个成功即返回。

        全部失败时聚合最后一次失败分类；若任一候选归为密码错误，聚合结果优先记为
        ``wrong_password``，便于上层区分"需要口令"与"包损坏 / 缺工具"。
        """
        exe = self._resolve_exe()
        if exe is None:
            return SevenZipResult(
                status=SEVENZIP_TOOL_MISSING,
                reason="未找到 7-Zip 可执行文件，请在设置中指定 7z.exe 路径",
            )

        # 无候选口令：先裸跑一次，判断是否为非加密包；结果由上层分类。
        if not candidates:
            return self.extract(archive, dest, None)

        last: SevenZipResult | None = None
        saw_wrong_password = False
        for password in candidates:
            result = self.extract(archive, dest, password)
            if result.ok:
                return result
            last = result
            if result.status == SEVENZIP_WRONG_PASSWORD:
                saw_wrong_password = True

        assert last is not None
        if saw_wrong_password and last.status not in (
            SEVENZIP_TOOL_MISSING, SEVENZIP_TIMEOUT,
        ):
            return SevenZipResult(
                status=SEVENZIP_WRONG_PASSWORD,
                reason=last.reason,
                exit_code=last.exit_code,
                attempted_with_password=True,
            )
        return last
