"""文本读写、编码检测与词表加载。"""

from __future__ import annotations

import codecs
import os
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any


class TextDecodeError(ValueError):
    """输入字节无法用支持的编码解码。"""


# 顺序很重要：UTF-32 LE 的 BOM 以 UTF-16 LE 的 BOM 开头，必须先判断。
_BOMS: tuple[tuple[bytes, str, str], ...] = (
    (codecs.BOM_UTF32_LE, "utf-32", "utf-32-le"),
    (codecs.BOM_UTF32_BE, "utf-32", "utf-32-be"),
    (codecs.BOM_UTF8, "utf-8-sig", "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16", "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16", "utf-16-be"),
)

# 无 BOM 时的尝试顺序：UTF-8 严格解码通过即采用，否则按中文最常见的 GB18030 解码。
_FALLBACK_ENCODINGS = ("utf-8", "gb18030")


def decode_bytes(data: bytes) -> tuple[str, str]:
    """解码字节并返回 ``(文本, 实际编码)``；失败时抛出 ``TextDecodeError``。"""
    for bom, codec, label in _BOMS:
        if data.startswith(bom):
            try:
                return data.decode(codec), label
            except UnicodeDecodeError as exc:
                raise TextDecodeError(
                    f"文件带 {label} BOM，但内容无法解码: {exc}"
                ) from exc

    for encoding in _FALLBACK_ENCODINGS:
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue

    attempted = "、".join(_FALLBACK_ENCODINGS)
    raise TextDecodeError(
        f"无法识别文本编码（已尝试 {attempted}，以及带 BOM 的 UTF-16/UTF-32）"
    )


def read_text(path: str | Path) -> tuple[str, str]:
    """按字节读入并检测编码，保留原始换行符。返回 ``(文本, 实际编码)``。"""
    return decode_bytes(Path(path).read_bytes())


def atomic_write_bytes(path: str | Path, data: bytes) -> None:
    """原子写文件：同目录临时文件 + fsync + ``os.replace`` 覆盖目标。

    必要时创建父目录。写入或替换失败时清理临时文件并重新抛出异常，
    原有目标文件保持不变。
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def write_text(path: str | Path, text: str, *, encoding: str = "utf-8") -> None:
    """以指定编码原子写出文本，必要时创建父目录；不做换行转换。"""
    try:
        payload = text.encode(encoding)
    except LookupError as exc:
        raise ValueError(f"不支持的输出编码: {encoding}") from exc
    except UnicodeEncodeError as exc:
        raise ValueError(
            f"文本无法用输出编码 {encoding} 完整编码: {exc}"
        ) from exc

    atomic_write_bytes(path, payload)


def _normalize_words(items: Iterable[str]) -> list[str]:
    """去首尾空白、忽略空项，并按首次出现顺序去重。"""
    words: list[str] = []
    seen: set[str] = set()
    for item in items:
        word = item.strip()
        if word and word not in seen:
            seen.add(word)
            words.append(word)
    return words


def load_wordlists(
    spec: Mapping[str, Any] | None, base_dir: str | Path = "."
) -> dict[str, list[str]]:
    """把 YAML 的 ``wordlists`` 配置加载为 ``{名称: 词条列表}``。

    每个词表的值可以是字符串列表，也可以是文本文件路径（相对配置文件目录），
    文件一行一个词条。空行、首尾空白和重复词条会被清理，保留首次出现的顺序。
    """
    if spec is None:
        return {}
    if not isinstance(spec, Mapping):
        raise ValueError("wordlists 必须是映射")
    if not spec:
        return {}

    base = Path(base_dir)
    loaded: dict[str, list[str]] = {}
    for name, source in spec.items():
        if not isinstance(name, str) or not name:
            raise ValueError("wordlists 的名称必须是非空字符串")

        if isinstance(source, str):
            content, _ = read_text(base / source)
            words = _normalize_words(content.splitlines())
        elif isinstance(source, list) and all(isinstance(item, str) for item in source):
            words = _normalize_words(source)
        else:
            raise ValueError(f"wordlists.{name} 必须是字符串列表或文本文件路径")

        loaded[name] = words
    return loaded
