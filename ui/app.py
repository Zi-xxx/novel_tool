"""桌面入口：python ui/app.py

主窗口只负责按 ``ui/pages/__init__.py`` 的 ``PAGE_LIST`` 装配页签；
某个页面导入或构建失败时显示错误页签，不影响其它页面。
"""

from __future__ import annotations

import importlib
import inspect
import sys
import tkinter as tk
import traceback
import types
from pathlib import Path
from tkinter import scrolledtext, ttk

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ui.pages import PAGE_LIST  # noqa: E402
from ui.services.app_state import AppState  # noqa: E402
from ui.services.paths import ensure_config  # noqa: E402


def _add_error_tab(notebook: ttk.Notebook, module_path: str, exc: BaseException) -> None:
    frame = ttk.Frame(notebook, padding=16)
    ttk.Label(
        frame,
        text=f"页面加载失败：{module_path}",
        foreground="#b00020",
        font=("Microsoft YaHei UI", 11, "bold"),
    ).pack(anchor="w")
    detail = "".join(
        traceback.format_exception(type(exc), exc, exc.__traceback__)
    )
    box = scrolledtext.ScrolledText(frame, wrap="char", height=18)
    box.insert("1.0", f"{type(exc).__name__}: {exc}\n\n{detail}")
    box.configure(state="disabled")
    box.pack(fill="both", expand=True, pady=(8, 0))
    notebook.add(frame, text=f"⚠ {module_path.rsplit('.', 1)[-1]}")


def _build_page(
    module: types.ModuleType, notebook: ttk.Notebook, state: AppState | None
) -> tk.Widget:
    """兼容 ``build(parent)`` 与 ``build(parent, state=None)`` 两种页面签名。"""
    builder = module.build
    try:
        params = inspect.signature(builder).parameters
    except (TypeError, ValueError):
        params = {}
    accepts_state = "state" in params or any(
        param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values()
    )
    if state is not None and accepts_state:
        return builder(notebook, state=state)
    return builder(notebook)


def populate_notebook(
    notebook: ttk.Notebook,
    page_list: list[str] | None = None,
    state: AppState | None = None,
) -> None:
    """按模块路径列表加载页面；单个页面失败只生成错误页签。"""
    for module_path in PAGE_LIST if page_list is None else page_list:
        try:
            module = importlib.import_module(module_path)
            page = _build_page(module, notebook, state)
            if not isinstance(page, tk.Widget):
                raise TypeError(
                    f"build(parent) 必须返回 Frame/Widget，实际为 {type(page).__name__}"
                )
            title = getattr(module, "TITLE", module_path.rsplit(".", 1)[-1])
            notebook.add(page, text=str(title))
        except Exception as exc:  # 单页失败不拖垮整个窗口
            _add_error_tab(notebook, module_path, exc)


class NovelToolApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("小说预处理工具")
        root.geometry("900x600")
        root.minsize(760, 480)
        self.state = AppState()
        self.notebook = ttk.Notebook(root)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=8)
        populate_notebook(self.notebook, PAGE_LIST, state=self.state)


def main() -> int:
    # 打包环境：先确保 exe 旁存在可编辑的 config/ 副本，再让各页面按需解析路径
    ensure_config()
    root = tk.Tk()
    NovelToolApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
