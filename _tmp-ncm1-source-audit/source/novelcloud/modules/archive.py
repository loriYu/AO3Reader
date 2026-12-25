"""压缩包递归解压：ZIP / RAR / 7Z。

ZIP 优先用 Python 原生（无密码时最快）；
RAR / 7Z 以及加密 ZIP 使用外部 7-Zip CLI（本机 7z.exe / NanaZip 均可）。
密码尝试顺序：上一层成功的密码 → 用户选定密码列表 → 临时密码。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from ..constants import ARCHIVE_EXTS, IGNORED_DIR_NAMES, IGNORED_FILE_NAMES, NOVEL_EXTS
from ..core.safety import SafetyError
from ..core.util import human_size

SEVEN_ZIP_CANDIDATES = [
    r"C:\Program Files\7-Zip\7z.exe",
    r"C:\Program Files (x86)\7-Zip\7z.exe",
    r"C:\Program Files\NanaZip\NanaZip.exe",
]

# 包名里直接把密码写出来的很常见：【密码：河马先生不卖】、【密码提示：一毛不拔】、
# （密码：DQ的冰淇淋名称三个字）、【密码提示 一半甜一半辣】。
_PW_BRACKET_RE = re.compile(
    r"[（(【\[]\s*(?:解压)?密码(?:提示)?\s*[:：=]?\s*([^）)】\]]{1,40})"
)
_PW_LOOSE_RE = re.compile(
    r"(?:解压)?密码(?:提示)?\s*[:：=]\s*([^\s，,；;、:：=（）()【】\[\]]{1,40})"
)
_ARCHIVE_SUFFIX_RE = re.compile(r"\.(zip|rar|7z|iso|tar|gz|bz2|xz)(\.\d{3})?$", re.I)

# 加固改签名 ZIP：分享包把标准 PK 签名整体换成 UA，结构仍是 ZIP。
# 本地头 03 04 / 中央目录头 01 02 / EOCD 05 06 / 数据描述符 07 08 都被替换。
_UA_SIG_RESTORE = [
    (b"UA\x03\x04", b"PK\x03\x04"),
    (b"UA\x01\x02", b"PK\x01\x02"),
    (b"UA\x05\x06", b"PK\x05\x06"),
    (b"UA\x07\x08", b"PK\x07\x08"),
]


def _is_uazip(path: Path) -> bool:
    """判断是不是加固改签名的 UA 头 ZIP。"""
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            if handle.read(4) == b"UA\x03\x04":
                return True
            handle.seek(max(0, size - 65536))
            tail = handle.read()
        return b"UA\x05\x06" in tail
    except OSError:
        return False


def _restore_uazip(path: Path) -> Path:
    """生成一份签名还原成 PK 的标准 ZIP 临时副本，返回副本路径。

    流式逐块替换，保留末尾 3 字节窗口防止四字节签名被块边界切断。
    调用方负责解压后删除临时副本。
    """
    import tempfile

    _, tmp_name = tempfile.mkstemp(suffix=".zip")
    os.close(_)
    with open(path, "rb") as src, open(tmp_name, "wb") as dst:
        prev = b""
        while True:
            block = src.read(1 << 20)
            if not block:
                break
            chunk = prev + block
            for replaced, restored in _UA_SIG_RESTORE:
                chunk = chunk.replace(replaced, restored)
            if len(chunk) > 3:
                dst.write(chunk[:-3])
                prev = chunk[-3:]
            else:
                prev = chunk
        if prev:
            dst.write(prev)
    return Path(tmp_name)


def is_archive_file(path: Path | str) -> bool:
    """按后缀或文件头判断是不是压缩包。

    有些分享包会把内层 tar 改名成 ``.tar删`` 这类后缀来躲网盘审查；
    这里不靠后缀，直接看文件头（zip/rar/7z/tar/iso/gzip/bzip2/xz）。
    """
    path = Path(path)
    if path.suffix.lower() in ARCHIVE_EXTS:
        return True
    # 有的包把内层 tar 改名成 .tar删 这种“后缀带尾巴”的形式；老式 tar 头里
    # 没有 ustar 标记，只能让 7-Zip 按内容确认一次。
    if any(path.suffix.lower().startswith(ext) for ext in (".tar", ".zip", ".rar", ".7z", ".iso")):
        return _seven_zip_can_open(path)
    try:
        if not path.is_file():
            return False
        with path.open("rb") as handle:
            head = handle.read(512)
            if head.startswith((b"PK\x03\x04", b"UA\x03\x04", b"Rar!", b"7z\xbc\xaf\x27\x1c",
                                b"\x1f\x8b", b"BZh", b"\xfd7zXZ\x00")):
                return True
            if len(head) >= 265 and head[257:262] == b"ustar":
                return True
            handle.seek(32768)
            if handle.read(6) == b"CD001":
                return True
    except OSError:
        return False
    return False


def password_hints(name: str | Path) -> list[str]:
    """从包名/目录名里抠出可以直接当密码试的候选（不保证对，只是排在最前面先试）。"""
    text = Path(name).name if isinstance(name, Path) else str(name or "")
    text = _ARCHIVE_SUFFIX_RE.sub("", text)
    found: list[str] = []
    for regex in (_PW_BRACKET_RE, _PW_LOOSE_RE):
        for match in regex.finditer(text):
            value = match.group(1).strip(" 　:：=.-")
            value = _ARCHIVE_SUFFIX_RE.sub("", value).strip()
            if not (1 <= len(value) <= 40):
                continue
            if value in {"提示", "解压密码", "password"}:
                continue
            if value not in found:
                found.append(value)
    return found[:5]

PASSWORD_ERROR_HINTS = (
    "wrong password",
    "password is incorrect",
    "can not open encrypted archive",
    "enter password",
    "data error in encrypted",
    "密码错误",
)


class PasswordRequired(Exception):
    """所有候选密码都失败，需要用户介入。"""

    def __init__(self, archive: Path, dest: Path, tried: list[str], message: str = ""):
        super().__init__(message or f"压缩包需要密码：{archive.name}")
        self.archive = archive
        self.dest = dest
        self.tried = tried


class ExtractAbort(Exception):
    """解压被安全限制中止。"""


@dataclass
class ExtractOutcome:
    novels: list[Path] = field(default_factory=list)
    other_files: list[Path] = field(default_factory=list)
    used_passwords: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    max_level: int = 0
    aborted: bool = False


def find_seven_zip(config_path: str = "") -> str | None:
    if config_path and Path(config_path).exists():
        return config_path
    for name in ("7z.exe", "7za.exe", "NanaZipC.exe"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in SEVEN_ZIP_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


def _seven_zip_can_open(path: Path) -> bool:
    """让 7-Zip 按内容判断一次；只给后缀可疑的文件用。"""
    exe = find_seven_zip()
    if not exe:
        return False
    try:
        proc = subprocess.run(
            [exe, "l", "-ba", str(path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return proc.returncode == 0
    except Exception:  # noqa: BLE001
        return False


def _decode_output(raw: bytes) -> str:
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def list_archive_names(archive: Path | str, seven_zip: str | None = None, limit: int = 30) -> list[str]:
    """列出压缩包里的文件名（只取小说后缀），给「本包正则」测试用。

    ZIP 直接读中央目录；RAR/7Z 用 7-Zip 的 -slt 列表。加密包也能列名字。
    """
    archive = Path(archive)
    names: list[str] = []
    restored: Path | None = None
    try:
        if zipfile.is_zipfile(archive):
            target = archive
        elif _is_uazip(archive):
            restored = _restore_uazip(archive)
            target = restored
        else:
            target = None
        if target is not None:
            with zipfile.ZipFile(target) as zf:
                names = [info.filename for info in zf.infolist() if not info.is_dir()]
        else:
            exe = seven_zip or find_seven_zip()
            if exe:
                proc = subprocess.run(
                    [exe, "l", "-slt", "-ba", str(archive)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=20,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                text = _decode_output(proc.stdout or b"")
                for line in text.splitlines():
                    if line.startswith("Path = "):
                        names.append(line[7:].strip())
    except Exception:  # noqa: BLE001
        return []
    finally:
        if restored is not None and restored.exists():
            restored.unlink()
    novels = []
    for name in names:
        name = name.replace("\\", "/")
        if Path(name).suffix.lower() in NOVEL_EXTS:
            # 导入时传给识别的是 path.name（不带压缩包内目录），样本也按这个口径显示
            base = name.rsplit("/", 1)[-1]
            if base and base not in novels:
                novels.append(base)
    return novels[:limit]


class ArchiveExtractor:
    def __init__(
        self,
        config,
        seven_zip: str | None = None,
        on_password_attempt=None,
        on_progress=None,
    ):
        self.config = config
        self.seven_zip = seven_zip if seven_zip is not None else find_seven_zip(config.get("seven_zip_path", ""))
        self.on_password_attempt = on_password_attempt
        self.on_progress = on_progress
        self._budget_bytes = int(config.get("extract_max_total_mb", 40960)) * 1024 * 1024
        self._used_bytes = 0
        self._file_count = 0
        self._max_files = int(config.get("extract_max_files", 20000))
        self._max_depth = int(config.get("extract_max_depth", 5))

    # ---------- 对外 ----------
    def extract(self, archive: Path, dest_root: Path, passwords: list[str], inherited: str | None = None) -> ExtractOutcome:
        outcome = ExtractOutcome()
        self._extract_tree(Path(archive), Path(dest_root), passwords, inherited, 0, outcome)
        return outcome

    # ---------- 递归 ----------
    def _extract_tree(self, archive: Path, dest_root: Path, passwords: list[str], inherited, level: int, outcome: ExtractOutcome) -> None:
        if level > self._max_depth:
            outcome.errors.append(f"跳过 {archive.name}：嵌套层级超过 {self._max_depth}")
            outcome.aborted = True
            return
        outcome.max_level = max(outcome.max_level, level)

        level_dir = dest_root / f"L{level}" / self._unique_dir(dest_root / f"L{level}", archive.stem)
        level_dir.mkdir(parents=True, exist_ok=True)
        self._notify(level, f"解压 {archive.name}（第 {level + 1} 层）")

        candidates: list[str] = []
        # 包名里写着的密码先试（不少组的包名就是「【密码：xxx】」，猜谜的才需要人接手）
        for hint in password_hints(archive.name):
            if hint not in candidates:
                candidates.append(hint)
        if inherited:
            candidates.append(inherited)
        candidates.extend([p for p in passwords if p and p not in candidates])

        ok, used, error, need_password = self._extract_one(archive, level_dir, candidates, outcome)
        if not ok:
            if need_password:
                raise PasswordRequired(archive, level_dir, candidates)
            outcome.errors.append(f"{archive.name}：{error}")
            return

        if used:
            outcome.used_passwords[archive.name] = used
            self._notify(level, f"{archive.name} 密码尝试成功")

        for child in sorted(level_dir.rglob("*")):
            if not child.is_file():
                continue
            lower_name = child.name.lower()
            if lower_name in IGNORED_FILE_NAMES:
                continue
            suffix = child.suffix.lower()
            if is_archive_file(child):
                self._extract_tree(child, dest_root, passwords, used or inherited, level + 1, outcome)
            elif suffix in NOVEL_EXTS:
                self._account(child)
                outcome.novels.append(child)
            else:
                outcome.other_files.append(child)

    def _account(self, path: Path) -> None:
        self._file_count += 1
        if self._file_count > self._max_files:
            raise ExtractAbort(f"解压文件数量超过上限 {self._max_files}")
        self._used_bytes += path.stat().st_size
        if self._used_bytes > self._budget_bytes:
            raise ExtractAbort(f"解压总量超过上限 {human_size(self._budget_bytes)}")

    @staticmethod
    def _unique_dir(parent: Path, stem: str) -> str:
        base = stem[:80] or "archive"
        name = base
        index = 1
        while (parent / name).exists():
            name = f"{base} ({index})"
            index += 1
        return name

    # ---------- 单个压缩包 ----------
    def _extract_one(self, archive: Path, dest: Path, candidates: list[str], outcome: ExtractOutcome) -> tuple[bool, str, str, bool]:
        """返回 (是否成功, 使用的密码, 错误信息, 是否密码问题)。"""
        suffix = archive.suffix.lower()
        uazip = _is_uazip(archive)
        restored: Path | None = None
        target = archive
        try:
            if uazip:
                restored = _restore_uazip(archive)
                target = restored
            return self._extract_archive(archive, target, suffix, uazip, dest, candidates, outcome)
        finally:
            if restored is not None and restored.exists():
                restored.unlink()

    def _extract_archive(self, archive: Path, target: Path, suffix: str, uazip: bool,
                          dest: Path, candidates: list[str], outcome: ExtractOutcome) -> tuple[bool, str, str, bool]:
        encrypted = False
        is_zip = suffix in (".zip", ".dzip") or uazip

        # 1) ZIP 且无密码：原生解压
        if is_zip:
            ok, err, encrypted = self._zip_python(target, dest, None)
            if ok:
                return True, "", "", False
            # 加密 ZIP 的 pure-python ZipCrypto 解密是逐字节 Python 循环，
            # 会把 GIL 占死，主界面直接白屏/不跟鼠标。有 7z 就全部交给外部进程。
            if encrypted and self.seven_zip:
                ok, err, need_pw = self._seven_zip(target, dest, "", False, outcome)
                if ok:
                    return True, "", "", False
                for password in candidates:
                    ok, err, need_pw = self._seven_zip(target, dest, password, True, outcome)
                    self._report(password, ok, archive)
                    if ok:
                        return True, password, "", False
                return False, "", err or "解压失败", bool(need_pw or candidates)
            if not encrypted and "不支持" in err:
                pass  # 交给 7z
            elif not encrypted:
                # 非加密失败，直接尝试 7z 兜底
                if not self.seven_zip:
                    return False, "", err, False

        # 2) 外部 7-Zip
        if suffix in (".rar", ".7z") or is_zip:
            if not self.seven_zip and not is_zip:
                return False, "", "未找到 7-Zip（rar/7z 解压必需），请在设置里指定 7z.exe 路径", False

        if is_zip:
            for password in candidates:
                ok, err, _ = self._zip_python(target, dest, password)
                self._report(password, ok, archive)
                if ok:
                    return True, password, "", False
            if self.seven_zip:
                ok, err, need_pw = self._seven_zip(target, dest, "", False, outcome)
                if ok:
                    return True, "", "", False
                for password in candidates:
                    ok, err, need_pw = self._seven_zip(target, dest, password, True, outcome)
                    self._report(password, ok, archive)
                    if ok:
                        return True, password, "", False
                return False, "", err or "解压失败", bool(need_pw or candidates)
            return False, "", "所有候选密码均失败" if candidates else "压缩包已加密但未配置密码", True

        # RAR / 7Z：先无密码，再逐个密码
        ok, err, need_pw = self._seven_zip(target, dest, "", False, outcome)
        if ok:
            return True, "", "", False
        for password in candidates:
            ok, err, need_pw = self._seven_zip(target, dest, password, True, outcome)
            self._report(password, ok, archive)
            if ok:
                return True, password, "", False
        return False, "", err or "解压失败", bool(need_pw or candidates)

    def _report(self, password: str, ok: bool, archive: Path) -> None:
        if self.on_password_attempt:
            try:
                self.on_password_attempt(password, ok, archive)
            except Exception:
                pass

    def _notify(self, level: int, message: str) -> None:
        if self.on_progress:
            try:
                self.on_progress(level, message)
            except Exception:
                pass

    # ---------- ZIP 原生 ----------
    def _zip_python(self, archive: Path, dest: Path, password: str | None) -> tuple[bool, str, bool]:
        """返回 (成功, 错误, 是否加密)。"""
        try:
            with zipfile.ZipFile(archive) as zf:
                infos = zf.infolist()
                encrypted = any(info.flag_bits & 0x1 for info in infos)
                if encrypted and not password:
                    return False, "压缩包已加密", True

                total = sum(info.file_size for info in infos)
                if total > self._budget_bytes:
                    return False, f"解压后体积 {human_size(total)} 超过上限", encrypted

                pwd = password.encode("utf-8") if password else None
                for info in infos:
                    if info.is_dir():
                        continue
                    name = info.filename.replace("\\", "/")
                    if name.startswith("/") or ".." in name.split("/"):
                        continue
                    target = dest / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        with zf.open(info, pwd=pwd) as src, open(target, "wb") as out:
                            shutil.copyfileobj(src, out)
                    except RuntimeError as exc:
                        if "Bad password" in str(exc) or "password" in str(exc).lower():
                            return False, "密码错误", True
                        return False, f"解压失败：{exc}", encrypted
                    except NotImplementedError:
                        return False, "不支持该 ZIP 的加密/压缩方式（需 7-Zip）", encrypted
                return True, "", encrypted
        except zipfile.BadZipFile:
            return False, "ZIP 文件损坏", False
        except Exception as exc:  # noqa: BLE001
            return False, f"解压失败：{exc}", False

    # ---------- 7-Zip CLI ----------
    def _seven_zip(self, archive: Path, dest: Path, password: str, with_password: bool, outcome: ExtractOutcome) -> tuple[bool, str, bool]:
        if not self.seven_zip:
            return False, "未找到 7-Zip 可执行文件", False
        dest.mkdir(parents=True, exist_ok=True)
        args = [self.seven_zip, "x", "-y", "-bd", f"-o{dest}"]
        if with_password:
            args.append(f"-p{password}")
        else:
            args.append("-p")
        args.append(str(archive))
        try:
            proc = subprocess.run(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=900,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired:
            return False, "解压超时（>15 分钟）", False
        except Exception as exc:  # noqa: BLE001
            return False, f"调用 7-Zip 失败：{exc}", False

        output = _decode_output(proc.stdout or b"")
        if proc.returncode == 0:
            return True, "", False

        lowered = output.lower()
        if any(hint in lowered for hint in PASSWORD_ERROR_HINTS):
            return False, "密码错误", True
        if "cannot open" in lowered or "can not open" in lowered:
            return False, "无法打开压缩包（可能损坏或被占用）", False
        tail = " / ".join(line.strip() for line in output.strip().splitlines()[-3:])
        return False, f"7-Zip 返回 {proc.returncode}：{tail[:300]}", False
