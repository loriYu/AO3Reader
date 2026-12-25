"""基础工具：哈希、文件大小、路径、拼音排序、数值解析。"""
from __future__ import annotations

import hashlib
import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path

CHUNK = 1024 * 1024


def force_unlink(path: Path | str) -> bool:
    """删本地文件，先去掉 Windows 只读位。

    从压缩包解开、或从网盘下载的文件常常带 ReadOnly 属性，
    ``Path.unlink()`` 在 Windows 上会抛 WinError 5「拒绝访问」。
    返回 True 表示这次真删掉了，False 表示文件本来就不在。
    """
    p = Path(path)
    try:
        if not p.exists():
            return False
    except OSError:
        return False
    try:
        if not os.access(p, os.W_OK):
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass
    try:
        p.unlink()
    except FileNotFoundError:
        return False
    except PermissionError:
        os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
        p.unlink()
    return True


def as_local_time(value: datetime | None) -> datetime | None:
    """数据库里的时间都是 UTC 无时区；显示前统一换成系统本地时间。"""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone()


def format_local_time(value: datetime | None, fmt: str = "%m-%d %H:%M") -> str:
    local = as_local_time(value)
    return local.strftime(fmt) if local else ""


def sha256_file(path: str | Path, limit_bytes: int | None = None) -> str:
    h = hashlib.sha256()
    read = 0
    with open(path, "rb") as fh:
        while True:
            block = fh.read(CHUNK)
            if not block:
                break
            h.update(block)
            read += len(block)
            if limit_bytes and read >= limit_bytes:
                break
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "ignore")).hexdigest()


def human_size(num: int | float) -> str:
    num = float(num or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return f"{num:.1f} {unit}" if unit != "B" else f"{int(num)} B"
        num /= 1024
    return f"{num:.1f} TB"


_PINYIN_CACHE: dict[str, str] = {}


def pinyin_key(text: str) -> str:
    """中文按拼音、英文按字母、数字按自然数排序的键。

    先查缓存再算拼音：书库 7000+ 本每次列表都要算书名和作者两遍，
    以前是先 lazy_pinyin 再查缓存，等于缓存永远不命中（一次刷新白跑 1 秒多）。
    """
    text = (text or "").strip()
    if not text:
        return "\uffff"  # 空值排末尾
    cached = _PINYIN_CACHE.get(text)
    if cached is not None:
        return cached
    try:
        from pypinyin import lazy_pinyin

        py = "".join(lazy_pinyin(text))
    except Exception:
        py = text.lower()
    # 数字自然序：把连续数字补齐成 10 位
    key = re.sub(r"\d+", lambda m: m.group(0).rjust(10, "0"), py.lower())
    if len(_PINYIN_CACHE) > 60000:      # 长期使用不能无限涨，满了就整体清一次
        _PINYIN_CACHE.clear()
    _PINYIN_CACHE[text] = key
    return key



def natural_key(text: str):
    parts = re.split(r"(\d+)", (text or "").lower())
    return [(0, int(p)) if p.isdigit() else (1, p) for p in parts]


_CN_NUM = {"零": 0, "一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9}


def cn_to_int(token: str) -> int | None:
    """把 "一 / 十二 / 二十三 / 一百 / 3" 转成整数。"""
    token = (token or "").strip()
    token = token.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if token in _CN_NUM:
        return _CN_NUM[token]
    total, section, number = 0, 0, 0
    for ch in token:
        if ch in _CN_NUM:
            number = _CN_NUM[ch]
        elif ch in ("十", "拾"):
            section += (number or 1) * 10
            number = 0
        elif ch in ("百", "佰"):
            section += (number or 1) * 100
            number = 0
        elif ch in ("千", "仟"):
            section += (number or 1) * 1000
            number = 0
        elif ch in ("万", "萬"):
            total += (section + number) * 10000
            section, number = 0, 0
        else:
            return None
    return total + section + number


def text_units(text: str) -> tuple[int, int, int, int]:
    """返回 (字符数, 去空白字符数, 中文字符数, 有效字数估算)。"""
    chars = len(text)
    no_space = len(re.sub(r"\s", "", text))
    chinese = len(re.findall(r"[\u3400-\u4dbf\u4e00-\u9fff]", text))
    words = len(re.findall(r"[A-Za-z]+", text))
    effective = chinese + words
    return chars, no_space, chinese, effective
