"""乱码文件名还原：GBK 文件名被当西文编码存下来（`í╢▓╢╖τí╖BY…`）时的补救。

实测成因：压缩包里老 zip/7z 的文件名是 GBK，没有 UTF-8 标志，解压工具按 OEM/西文
代码页输出，最后落进数据库的是一串「cp437 图形符 + latin-1 高位字符」。这些字符每个都
能反查回一个字节，拼起来正好是原来的 GBK 字节流，所以可以完整还原。
"""
from __future__ import annotations

import re
from pathlib import Path

CJK = re.compile(r"[\u4e00-\u9fff]")
# 乱码里最扎眼的那些字符：制表符块、方块、希腊字母、上下标、数学符号、拉丁扩展
SUSPICIOUS = re.compile(r"[\u2500-\u259f\u03c0-\u03ff\u2070-\u209f\u2200-\u22ff\u2c60-\u2c7f\ufffd]")


def _cp437_reverse() -> dict[str, int]:
    table: dict[str, int] = {}
    for value in range(256):
        try:
            ch = bytes([value]).decode("cp437")
        except Exception:  # noqa: BLE001
            continue
        table.setdefault(ch, value)
    return table


CP437 = _cp437_reverse()


def to_gbk_bytes(text: str) -> tuple[bytes, int]:
    """每个字符反查回一个字节（先 cp437 表，再 latin-1 兜底）；返回(字节, 无法映射的字符数)。"""
    out = bytearray()
    miss = 0
    for ch in text:
        value = CP437.get(ch)
        if value is None:
            code = ord(ch)
            if code < 0x100:
                value = code
            else:
                miss += 1
                continue
        out.append(value)
    return bytes(out), miss


def looks_mojibake(text: str) -> bool:
    if not text:
        return False
    if CJK.search(text):
        return False                     # 已经带汉字，说明不是这类乱码
    ascii_count = sum(1 for ch in text if ch.isascii() and ch.isprintable())
    suspicious = len(SUSPICIOUS.findall(text))
    others = len(text) - ascii_count
    # 短串（`╔══╗` 这种 ASCII 画框）也需要门槛，否则会瞎还原成两个字
    if suspicious < 4 or len(text) < 10:
        return False
    # 0.6 太严：`í╢╗¿╠∩└ε╧┬í╖╫≈╒▀ú║Easychildú¿┼«╣Ñ1v1ú⌐` 这类夹着英文笔名和
    # 1v1 标签的样本，ASCII 占比一高就判成「不是乱码」，结果 40 多本一直救不回来
    return suspicious >= max(4, others * 0.35)


def decode_mojibake(text: str) -> str:
    """尝试把这类乱码还原成正常文本；还原不可信就原样返回。"""
    if not looks_mojibake(text):
        return text
    raw, miss = to_gbk_bytes(text)
    if not raw or miss:
        return text
    for encoding in ("gb18030", "gbk"):
        try:
            fixed = raw.decode(encoding)
        except Exception:  # noqa: BLE001
            continue
        if not CJK.search(fixed):
            continue
        bad = sum(1 for ch in fixed if ch == "\ufffd" or (ord(ch) < 0x20 and ch not in "\t\r\n"))
        if bad:
            continue
        cjk = len(CJK.findall(fixed))
        if cjk >= 2 or cjk >= len(fixed) * 0.2:
            return fixed
    return text


def decode_inline(text: str) -> str:
    """长文案里夹着的乱码片段（「í╢…」这种引号内容）就地还原。"""
    if not text:
        return text
    return re.sub(r"「([^」]*)」", lambda m: "「" + decode_mojibake(m.group(1)) + "」", text)


def fix_path(path: Path) -> Path:
    """文件名是乱码就顺手把落盘文件改名，返回可用的路径（改不动就返回原路径）。"""
    stem = decode_mojibake(path.stem)
    if stem == path.stem or not stem:
        return path
    target = path.with_name(stem + path.suffix)
    if target.exists():
        for index in range(2, 100):
            candidate = path.with_name(f"{stem}（{index}）{path.suffix}")
            if not candidate.exists():
                target = candidate
                break
        else:
            return path
    try:
        path.rename(target)
    except OSError:
        return path
    return target
