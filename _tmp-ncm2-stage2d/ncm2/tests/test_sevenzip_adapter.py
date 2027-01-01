"""S3-R1 B-1：外部 7-Zip CLI 适配器隔离测试。

口径：
- 不依赖本机真实 7-Zip；runner 全部注入假对象，进程 argv / 返回码 / 输出均可控；
- 覆盖定位、加密识别、候选按序、失败分类、工具缺失与密码错误分离、口令不落结果；
- 不连数据库、不连云端、不删除原压缩包。
"""

from __future__ import annotations

import subprocess
import zipfile
from pathlib import Path

import pytest

from ncm2.library.ingest.archive import sevenzip as s
from ncm2.library.ingest.archive.sevenzip import (
    SEVENZIP_CORRUPT,
    SEVENZIP_ERROR,
    SEVENZIP_OK,
    SEVENZIP_TIMEOUT,
    SEVENZIP_TOOL_MISSING,
    SEVENZIP_UNSUPPORTED,
    SEVENZIP_WRONG_PASSWORD,
    SevenZipAdapter,
)


class _FakeProc:
    def __init__(self, returncode: int, stdout: bytes = b""):
        self.returncode = returncode
        self.stdout = stdout


def _runner_capturing(argv_record: list[list[str]], proc: _FakeProc) -> callable:
    def _runner(argv, **kwargs):
        argv_record.append(list(argv))
        return proc
    return _runner


def _adapter(proc: _FakeProc, record: list[list[str]] | None = None,
             executable: str | Path | None = "fake-7z") -> SevenZipAdapter:
    record = record if record is not None else []
    return SevenZipAdapter(
        executable=executable,
        runner=_runner_capturing(record, proc),
    ), record


# ---------- 定位 ----------

def test_find_seven_zip_configured_path_takes_priority(tmp_path: Path):
    exe = tmp_path / "7z.exe"
    exe.write_bytes(b"binary")
    exe.chmod(0o755)
    assert s.find_seven_zip(exe).resolve() == exe.resolve()


def test_find_seven_zip_none_when_missing(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(s.shutil, "which", lambda name: None)
    assert s.find_seven_zip("") is None


# ---------- 加密识别 ----------

def test_archive_is_encrypted_plain_zip(tmp_path: Path):
    pkg = tmp_path / "plain.zip"
    with zipfile.ZipFile(pkg, "w") as zf:
        zf.writestr("正文.txt", "全文完")
    assert s.archive_is_encrypted(pkg) is False


def test_archive_is_encrypted_corrupt_file_is_conservative(tmp_path: Path):
    pkg = tmp_path / "broken.zip"
    pkg.write_bytes(b"not a zip" * 20)
    assert s.archive_is_encrypted(pkg) is False


# ---------- 候选排序 ----------

def test_ordered_candidates_dedupe_and_preserve_order():
    assert s.ordered_candidates(
        ["继承密码"], ["b", "继承密码", "c"], ["", None, "  "],
    ) == ["继承密码", "b", "c"]


# ---------- 单次尝试 ----------

def test_extract_ok_returns_used_password_in_memory(tmp_path: Path):
    proc = _FakeProc(0, b"Everything is Ok")
    adapter, record = _adapter(proc)
    result = adapter.extract(tmp_path / "pkg.zip", tmp_path / "out", password="内存口令")
    assert result.ok
    assert result.status == SEVENZIP_OK
    assert result.used_password == "内存口令"
    assert result.reason == ""
    # 密码经 argv 通道传递（裁决接受本机进程短暂可见）。
    assert "-p内存口令" in record[0]
    # 结果文本不携带口令。
    assert "内存口令" not in result.reason


def test_extract_wrong_password_classified(tmp_path: Path):
    proc = _FakeProc(2, b"Wrong password?")
    adapter, _ = _adapter(proc)
    result = adapter.extract(tmp_path / "pkg.zip", tmp_path / "out", password="错误口令")
    assert result.status == SEVENZIP_WRONG_PASSWORD
    assert result.attempted_with_password is True
    assert "错误口令" not in result.reason


def test_tool_missing_is_not_password_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr(s, "find_seven_zip", lambda configured="": None)
    adapter = SevenZipAdapter(executable=None, runner=lambda *a, **k: None)
    result = adapter.extract(tmp_path / "pkg.zip", tmp_path / "out", password="x")
    assert result.status == SEVENZIP_TOOL_MISSING
    assert result.attempted_with_password is False
    assert result.used_password is None


def test_extract_corrupt_archive(tmp_path: Path):
    proc = _FakeProc(2, b"Cannot open archive.")
    adapter, _ = _adapter(proc)
    result = adapter.extract(tmp_path / "pkg.zip", tmp_path / "out")
    assert result.status == SEVENZIP_CORRUPT


def test_extract_unsupported_method(tmp_path: Path):
    proc = _FakeProc(2, b"Unsupported method")
    adapter, _ = _adapter(proc)
    result = adapter.extract(tmp_path / "pkg.zip", tmp_path / "out")
    assert result.status == SEVENZIP_UNSUPPORTED


def test_extract_timeout(tmp_path: Path):
    def _raise_timeout(argv, **kwargs):
        raise subprocess.TimeoutExpired(cmd=argv, timeout=1)
    adapter = SevenZipAdapter(executable="fake-7z", runner=_raise_timeout)
    result = adapter.extract(tmp_path / "pkg.zip", tmp_path / "out", password="p")
    assert result.status == SEVENZIP_TIMEOUT
    assert result.attempted_with_password is True


def test_extract_oserror_is_error_and_redacted(tmp_path: Path):
    def _raise_oserror(argv, **kwargs):
        raise FileNotFoundError("spawn failed for p=secret-marker")
    adapter = SevenZipAdapter(executable="fake-7z", runner=_raise_oserror)
    result = adapter.extract(tmp_path / "pkg.zip", tmp_path / "out")
    assert result.status == SEVENZIP_ERROR
    assert "secret-marker" not in result.reason


# ---------- 口令不落结果 ----------

def test_password_not_leaked_in_result_or_repr(tmp_path: Path):
    secret = "sup3r-secret-998"
    proc = _FakeProc(2, b"Wrong password: password=sup3r-secret-998 again")
    adapter, record = _adapter(proc)
    result = adapter.extract(tmp_path / "pkg.zip", tmp_path / "out", password=secret)
    assert secret not in result.reason
    assert secret not in repr(result)
    # argv 通道仍携带口令，但结果对象不保存 argv。
    assert any(secret in part for part in record[0])
    assert not hasattr(result, "argv")


def test_success_repr_does_not_leak_password_but_property_readable(tmp_path: Path):
    secret = "win-secret-777"
    proc = _FakeProc(0, b"Everything is Ok")
    adapter, _ = _adapter(proc)
    result = adapter.extract(tmp_path / "pkg.zip", tmp_path / "out", password=secret)
    assert result.ok
    # 内存回传保留：仍能通过属性取到正确口令。
    assert result.used_password == secret
    # dataclass 默认 repr 不带出口令明文。
    assert secret not in repr(result)


def test_redact_strips_credential_pair_from_output(tmp_path: Path):
    proc = _FakeProc(2, b"password=hunter2 token=abcdef")
    adapter, _ = _adapter(proc)
    result = adapter.extract(tmp_path / "pkg.zip", tmp_path / "out")
    assert "hunter2" not in result.reason
    assert "abcdef" not in result.reason


# ---------- 候选按序 ----------

def test_extract_with_candidates_tries_in_order_then_succeeds(tmp_path: Path):
    calls: list[list[str]] = []

    def _runner(argv, **kwargs):
        calls.append(list(argv))
        if "-p第一个" in argv:
            return _FakeProc(2, b"Wrong password")
        return _FakeProc(0, b"Everything is Ok")

    adapter = SevenZipAdapter(executable="fake-7z", runner=_runner)
    result = adapter.extract_with_candidates(
        tmp_path / "pkg.zip", tmp_path / "out", ["第一个", "第二个"],
    )
    assert result.ok
    assert result.used_password == "第二个"
    assert len(calls) == 2
    assert "-p第一个" in calls[0]
    assert "-p第二个" in calls[1]


def test_extract_with_candidates_all_wrong_password_aggregates(tmp_path: Path):
    adapter = SevenZipAdapter(
        executable="fake-7z",
        runner=lambda argv, **k: _FakeProc(2, b"Wrong password"),
    )
    result = adapter.extract_with_candidates(
        tmp_path / "pkg.zip", tmp_path / "out", ["a", "b"],
    )
    assert result.status == SEVENZIP_WRONG_PASSWORD


def test_extract_with_no_candidates_runs_plain_once(tmp_path: Path):
    calls: list[list[str]] = []
    adapter = SevenZipAdapter(
        executable="fake-7z",
        runner=_runner_capturing(calls, _FakeProc(0, b"Ok")),
    )
    result = adapter.extract_with_candidates(tmp_path / "pkg.zip", tmp_path / "out", [])
    assert result.ok
    assert len(calls) == 1
    assert "-p" in calls[0]
    assert not any(part.startswith("-p") and len(part) > 2 for part in calls[0])


def test_extract_with_candidates_tool_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr(s, "find_seven_zip", lambda configured="": None)
    adapter = SevenZipAdapter(executable=None, runner=lambda *a, **k: None)
    result = adapter.extract_with_candidates(
        tmp_path / "pkg.zip", tmp_path / "out", ["a"],
    )
    assert result.status == SEVENZIP_TOOL_MISSING
