"""少量通用 Tkinter 小部件。"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk


class ScrollableFrame(ttk.Frame):
    """带垂直滚动条的容器；把子控件放进 ``self.inner``。

    画布宽度同步与滚动区域刷新会合并到空闲回调里执行：拖动分割线或缩放窗口
    时会连续收到多个 ``<Configure>``，逐条同步会让右侧规则列表反复重排。
    """

    def __init__(self, parent: tk.Misc, **kwargs) -> None:
        super().__init__(parent, **kwargs)
        background = ttk.Style(self).lookup("TFrame", "background") or "#f0f0f0"
        self.canvas = tk.Canvas(
            self, highlightthickness=0, borderwidth=0, background=background
        )
        self.scrollbar = ttk.Scrollbar(
            self, orient="vertical", command=self.canvas.yview
        )
        self.inner = ttk.Frame(self.canvas)
        self._window = self.canvas.create_window(
            (0, 0), window=self.inner, anchor="nw"
        )
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

        self._last_canvas_width: int | None = None
        self._pending_width: int | None = None
        self._width_job: str | None = None
        self._scrollregion_job: str | None = None
        self._last_scrollregion: tuple[int, int, int, int] | None = None

        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Enter>", self._bind_mousewheel)
        self.canvas.bind("<Leave>", self._unbind_mousewheel)
        self.bind("<Destroy>", self._on_destroy, add="+")

    def _on_inner_configure(self, _event: tk.Event) -> None:
        if self._scrollregion_job is not None:
            return
        try:
            self._scrollregion_job = self.after_idle(self._sync_scrollregion)
        except tk.TclError:
            self._scrollregion_job = None

    def _sync_scrollregion(self) -> None:
        self._scrollregion_job = None
        try:
            if not self.winfo_exists():
                return
            bbox = self.canvas.bbox("all")
            if bbox is None or bbox == self._last_scrollregion:
                return
            self._last_scrollregion = bbox
            self.canvas.configure(scrollregion=bbox)
        except tk.TclError:
            pass

    def _on_canvas_configure(self, event: tk.Event) -> None:
        width = int(event.width)
        if width <= 0 or width == self._last_canvas_width:
            return
        self._last_canvas_width = width
        self._pending_width = width
        if self._width_job is not None:
            return
        try:
            self._width_job = self.after_idle(self._apply_canvas_width)
        except tk.TclError:
            self._width_job = None

    def _apply_canvas_width(self) -> None:
        self._width_job = None
        width = self._pending_width
        self._pending_width = None
        if width is None:
            return
        try:
            if not self.winfo_exists():
                return
            self.canvas.itemconfigure(self._window, width=width)
        except tk.TclError:
            pass

    def _on_destroy(self, event: tk.Event) -> None:
        if str(event.widget) != str(self):
            return
        for attr in ("_width_job", "_scrollregion_job"):
            job = getattr(self, attr)
            setattr(self, attr, None)
            if job is None:
                continue
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass

    def _bind_mousewheel(self, _event: tk.Event) -> None:
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _unbind_mousewheel(self, _event: tk.Event) -> None:
        self.canvas.unbind_all("<MouseWheel>")

    def _on_mousewheel(self, event: tk.Event) -> None:
        if event.delta:
            self.canvas.yview_scroll(int(-event.delta / 120), "units")
