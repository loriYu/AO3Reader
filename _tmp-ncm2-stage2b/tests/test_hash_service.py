"""M3 HashService 测试：已知向量、分块一致性、错误路径。"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from ncm2.core.hash_service import HashError, HashService

EMPTY_DIGEST = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
ABC_DIGEST = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_hash_bytes_known_vectors():
    assert HashService.hash_bytes(b"") == EMPTY_DIGEST
    assert HashService.hash_bytes(b"abc") == ABC_DIGEST


def test_hash_file_empty(tmp_path: Path):
    f = tmp_path / "empty.bin"
    f.write_bytes(b"")
    assert HashService().hash_file(f) == EMPTY_DIGEST


def test_hash_file_abc(tmp_path: Path):
    f = tmp_path / "abc.txt"
    f.write_bytes(b"abc")
    assert HashService().hash_file(f) == ABC_DIGEST


def test_hash_file_chunk_consistency(tmp_path: Path):
    # 构造超过 2 个小分块的内容，校验分块读取与一次性读取结果一致。
    body = bytes((i * 31) % 256 for i in range(5000))
    f = tmp_path / "large.bin"
    f.write_bytes(body)
    svc = HashService(chunk_size=64)
    assert svc.hash_file(f) == hashlib.sha256(body).hexdigest()


def test_hash_file_matches_hash_bytes(tmp_path: Path):
    body = "原始字节内容，含中文与标点。".encode("utf-8")
    f = tmp_path / "body.bin"
    f.write_bytes(body)
    assert HashService().hash_file(f) == HashService.hash_bytes(body)


def test_hash_file_missing_raises(tmp_path: Path):
    with pytest.raises(HashError):
        HashService().hash_file(tmp_path / "nope.bin")


def test_hash_file_directory_raises(tmp_path: Path):
    with pytest.raises(HashError):
        HashService().hash_file(tmp_path)


def test_invalid_chunk_size():
    with pytest.raises(ValueError):
        HashService(chunk_size=0)
