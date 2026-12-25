"""项目内默认路径的按需解析。

路径解析统一委托给 ``core.paths``，且**每次调用时重新计算**，不在模块导入时
固化结果——打包环境中 exe 旁的配置文件被创建、修改或删除后，后续页面读取能
立即反映最新状态：

- 读取配置 / 词表 / ``editors.yaml``：``get_config_path``（exe 旁副本优先，
  缺失回退 ``_MEIPASS``；开发环境为工程目录）；
- 写回用户编辑：``get_writable_path``（打包环境固定为 exe 所在目录）。

打包环境启动时需要由入口显式调用 ``ensure_config()``；模块导入本身没有副作用。
"""

from __future__ import annotations

from pathlib import Path

from core.paths import (
    ensure_external_config,
    get_config_path,
    get_writable_path,
    is_frozen,
)


def ensure_config() -> Path:
    """打包环境首次运行：确保 exe 旁有可保留的 config/ 副本。"""
    return ensure_external_config()


def project_root() -> Path:
    """工程根目录；打包环境为 exe 所在目录（只读查找样例等用途）。"""
    return get_writable_path(".") if is_frozen() else Path(__file__).resolve().parents[2]


def config_dir() -> Path:
    """配置目录的读取路径。"""
    return get_config_path("config")


def rules_config_path() -> Path:
    """``rules.yaml`` 的读取路径（按调用时状态解析）。"""
    return get_config_path("config/rules.yaml")


def editors_config_path() -> Path:
    """``editors.yaml`` 的读取路径（按调用时状态解析）。"""
    return get_config_path("config/editors.yaml")


def config_write_dir() -> Path:
    """配置目录的写回路径（打包环境为 exe 旁）。"""
    return get_writable_path("config")


def rules_write_path() -> Path:
    """``rules.yaml`` 的写回路径（打包环境为 exe 旁）。"""
    return get_writable_path("config/rules.yaml")
