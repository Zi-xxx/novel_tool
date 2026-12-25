"""保留换行风格 / UTF-8 BOM 的文本文件读写。"""

from __future__ import annotations

import codecs
from dataclasses import dataclass
from pathlib import Path

from core.io import atomic_write_bytes

EOL_LABELS = {"\n": "LF", "\r\n": "CRLF", "\r": "CR"}


@dataclass(frozen=True)
class EditableDocument:
    """供编辑器使用的规范化文本（统一为 ``\\n``）及其原始格式信息。"""

    text: str
    eol: str
    bom: bool


def read_document(path: str | Path) -> EditableDocument:
    """按 UTF-8 读取文件，并记录原始换行符与 BOM 状态。

    换行混合时按出现次数最多的风格保存（CRLF 优先于并列）。
    """
    raw = Path(path).read_bytes()
    bom = raw.startswith(codecs.BOM_UTF8)
    body = raw[len(codecs.BOM_UTF8):] if bom else raw
    try:
        decoded = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path} 不是合法的 UTF-8 文本: {exc}") from exc

    crlf = decoded.count("\r\n")
    lone_cr = decoded.count("\r") - crlf
    lone_lf = decoded.count("\n") - crlf
    if crlf > 0 and crlf >= lone_lf and crlf >= lone_cr:
        eol = "\r\n"
    elif lone_cr > 0 and lone_cr > lone_lf:
        eol = "\r"
    else:
        eol = "\n"

    text = decoded.replace("\r\n", "\n").replace("\r", "\n")
    return EditableDocument(text=text, eol=eol, bom=bom)


def encode_document(text: str, *, eol: str = "\n", bom: bool = False) -> bytes:
    """把编辑器中的 ``\\n`` 文本按键入时的换行风格编码为字节。"""
    if eol not in EOL_LABELS:
        raise ValueError(f"不支持的换行符: {eol!r}")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    data = normalized.replace("\n", eol).encode("utf-8")
    if bom:
        data = codecs.BOM_UTF8 + data
    return data


def write_document(
    path: str | Path, text: str, *, eol: str = "\n", bom: bool = False
) -> None:
    """原子写回文件，保留给定的换行风格和 BOM 状态（复用 ``core.io`` 原子写）。"""
    data = encode_document(text, eol=eol, bom=bom)
    atomic_write_bytes(path, data)
