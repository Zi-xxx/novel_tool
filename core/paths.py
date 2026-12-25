"""运行时路径工具：只读内置资源与可写外部配置分开处理。

PyInstaller 单文件模式下，``--add-data`` 带进来的 ``config/`` 会在每次启动时
被解压到临时目录 ``sys._MEIPASS``，进程退出后即被清理。因此：

- 读取默认资源（首次启动或 exe 旁没有配置副本时）走 ``get_resource_path``；
- 用户编辑后的配置必须写到 exe 所在目录，走 ``get_writable_path``；
- 对外可编辑的配置优先读取 exe 旁的持久化副本，走 ``get_config_path``。
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

CONFIG_REL = "config"


def is_frozen() -> bool:
    """当前是否运行在 PyInstaller 等打包环境中。"""
    return bool(getattr(sys, "frozen", False))


def _development_root() -> Path:
    """开发环境工程根目录（core/paths.py 的上两级）。"""
    return Path(__file__).resolve().parents[1]


def _bundle_root() -> Path:
    """打包环境的只读资源根目录：onefile 为 ``sys._MEIPASS``，否则为 exe 所在目录。"""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return _exe_dir()


def _exe_dir() -> Path:
    # 保留 sys.executable 的原始路径形态（不调用 resolve()）：Windows 上临时目录
    # 可能以 8.3 短路径（如 RUNNER~1）给出，解析成长路径会让调用方拿到的目录
    # 与 sys.executable 所在目录不一致。
    return Path(sys.executable).parent


def get_resource_path(rel: str | os.PathLike[str]) -> Path:
    """只读资源路径。

    打包环境返回 ``os.path.join(sys._MEIPASS, rel)``；
    开发环境返回工程根目录下的 ``rel``。
    """
    if is_frozen():
        return Path(os.path.join(str(_bundle_root()), str(rel)))
    return _development_root() / rel


def get_writable_path(rel: str | os.PathLike[str]) -> Path:
    """可写路径：打包环境为 exe 所在目录，开发环境为工程根目录。"""
    if is_frozen():
        return _exe_dir() / rel
    return _development_root() / rel


def get_config_path(rel: str | os.PathLike[str]) -> Path:
    """可编辑配置的读取路径。

    打包环境优先使用 exe 旁的持久化副本；该文件不存在时回退到 ``_MEIPASS``
    里的只读内置资源。开发环境直接读工程目录。
    """
    if is_frozen():
        external = get_writable_path(rel)
        if external.exists():
            return external
        return get_resource_path(rel)
    return get_resource_path(rel)


def ensure_external_config(rel: str = CONFIG_REL) -> Path:
    """打包环境首次运行且 exe 旁缺少配置时，从内置资源补齐缺失文件作为可编辑副本。

    已存在的文件绝不覆盖（保留用户修改）；即使 exe 被单独拷到空目录运行，
    也能在 exe 旁生成可持久保存的配置。复制失败时不抛出异常，
    读取仍可回退到 ``_MEIPASS``。
    """
    external = get_writable_path(rel)
    if not is_frozen():
        return external
    bundled = get_resource_path(rel)
    try:
        if not bundled.exists() or bundled.resolve() == external.resolve():
            return external
        if bundled.is_dir():
            for source in bundled.rglob("*"):
                if not source.is_file():
                    continue
                target = external / source.relative_to(bundled)
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
        elif not external.exists():
            external.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(bundled, external)
    except OSError:
        pass
    return external


def describe_paths() -> dict[str, str]:
    """调试用：当前运行模式与关键目录。"""
    return {
        "frozen": str(is_frozen()),
        "resource_root": str(_bundle_root() if is_frozen() else _development_root()),
        "writable_root": str(_exe_dir() if is_frozen() else _development_root()),
    }
