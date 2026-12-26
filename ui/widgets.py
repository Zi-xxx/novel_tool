"""少量通用 Tkinter 小部件。"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk


class SplitPane(ttk.Frame):
    """两栏可拖动分割容器，替代 Tk 自带的 PanedWindow。

    拖动时只移动一条覆盖在内容上方的细预览线，两栏内容保持原尺寸不变；
    松开鼠标后才一次性重新排布。预览线是真实的子控件，不依赖系统代理线，
    在 Windows 上不会留下残影，也不会边拖边重排里面的文本和列表。
    """

    _SASH_BG = "#c9c9c9"
    _SASH_ACTIVE_BG = "#7aa7e8"
    _PREVIEW_BG = "#2f6fdb"

    def __init__(
        self,
        parent: tk.Misc,
        *,
        orient: str = "horizontal",
        sash_width: int = 6,
        initial_ratio: float = 0.5,
        min_first: int = 100,
        min_second: int = 100,
        **kwargs: object,
    ) -> None:
        if orient not in ("horizontal", "vertical"):
            raise ValueError(f"orient 必须是 horizontal 或 vertical，实际为 {orient!r}")
        super().__init__(parent, **kwargs)
        self.orient = orient
        self.sash_width = max(1, int(sash_width))
        self._ratio = min(1.0, max(0.0, float(initial_ratio)))
        self._min_first = max(0, int(min_first))
        self._min_second = max(0, int(min_second))
        self._pane_a: tk.Widget | None = None
        self._pane_b: tk.Widget | None = None
        self._last_split: int | None = None
        self._layout_job: str | None = None
        self._dragging = False
        self._drag_offset = 0
        self._drag_pos: int | None = None
        self._preview: tk.Frame | None = None

        cursor = "sb_h_double_arrow" if orient == "horizontal" else "sb_v_double_arrow"
        self.sash = tk.Frame(
            self,
            background=self._SASH_BG,
            borderwidth=0,
            highlightthickness=0,
            cursor=cursor,
            takefocus=0,
        )
        self.sash.bind("<Enter>", self._on_sash_enter)
        self.sash.bind("<Leave>", self._on_sash_leave)
        self.sash.bind("<ButtonPress-1>", self._on_drag_start)
        self.sash.bind("<B1-Motion>", self._on_drag_motion)
        self.sash.bind("<ButtonRelease-1>", self._on_drag_end)
        self.bind("<Configure>", self._on_configure)
        self.bind("<Destroy>", self._on_destroy, add="+")

    def add(self, widget: tk.Widget, *, minsize: int | None = None) -> None:
        """添加一栏；只接受两个子控件，先加的在左 / 上，后加的在右 / 下。"""
        if self._pane_a is None:
            self._pane_a = widget
            if minsize is not None:
                self._min_first = max(0, int(minsize))
        elif self._pane_b is None:
            self._pane_b = widget
            if minsize is not None:
                self._min_second = max(0, int(minsize))
        else:
            raise ValueError("SplitPane 最多只能添加两个子面板")
        self._schedule_layout()

    def _axis_length(self) -> int:
        if self.orient == "horizontal":
            return self.winfo_width()
        return self.winfo_height()

    def _clamp(self, total: int, pos: int) -> int:
        total = max(0, total)
        min_a = min(self._min_first, total)
        max_a = max(min_a, total - self._min_second)
        return max(min_a, min(int(pos), max_a))

    def _schedule_layout(self) -> None:
        if self._layout_job is not None:
            return
        try:
            self._layout_job = self.after_idle(self._run_scheduled_layout)
        except tk.TclError:
            self._layout_job = None

    def _run_scheduled_layout(self) -> None:
        self._layout_job = None
        try:
            if self.winfo_exists():
                self._layout()
        except tk.TclError:
            pass

    def _on_configure(self, _event: tk.Event | None = None) -> None:
        if self._dragging:
            if self._drag_pos is not None:
                self._update_preview(self._drag_pos)
            return
        try:
            self._layout()
        except tk.TclError:
            pass

    def _layout(self) -> None:
        self._layout_job = None
        pane_a = self._pane_a
        pane_b = self._pane_b
        if pane_a is None or pane_b is None:
            return
        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 1 or height <= 1:
            return
        if self.orient == "horizontal":
            total = max(0, width - self.sash_width)
            split = self._clamp(total, round(total * self._ratio))
            self._last_split = split
            pane_a.place(x=0, y=0, width=split, height=height)
            self.sash.place(x=split, y=0, width=self.sash_width, height=height)
            pane_b.place(
                x=split + self.sash_width,
                y=0,
                width=max(0, total - split),
                height=height,
            )
        else:
            total = max(0, height - self.sash_width)
            split = self._clamp(total, round(total * self._ratio))
            self._last_split = split
            pane_a.place(x=0, y=0, width=width, height=split)
            self.sash.place(x=0, y=split, width=width, height=self.sash_width)
            pane_b.place(
                x=0,
                y=split + self.sash_width,
                width=width,
                height=max(0, total - split),
            )

    def _on_sash_enter(self, _event: tk.Event) -> None:
        if not self._dragging:
            self.sash.configure(background=self._SASH_ACTIVE_BG)

    def _on_sash_leave(self, _event: tk.Event) -> None:
        if not self._dragging:
            self.sash.configure(background=self._SASH_BG)

    def _pointer_axis(self, event: tk.Event) -> int:
        if self.orient == "horizontal":
            return int(event.x_root) - self.winfo_rootx()
        return int(event.y_root) - self.winfo_rooty()

    def _on_drag_start(self, event: tk.Event) -> str:
        if self._pane_a is None or self._pane_b is None:
            return "break"
        total = max(0, self._axis_length() - self.sash_width)
        self._dragging = True
        self.sash.configure(background=self._SASH_ACTIVE_BG)
        if self._preview is None:
            self._preview = tk.Frame(
                self,
                background=self._PREVIEW_BG,
                borderwidth=0,
                highlightthickness=0,
            )
        start = self._last_split if self._last_split is not None else round(
            total * self._ratio
        )
        start = self._clamp(total, start)
        self._drag_offset = self._pointer_axis(event) - start
        self._drag_pos = start
        self._update_preview(start)
        return "break"

    def _on_drag_motion(self, event: tk.Event) -> str:
        if not self._dragging:
            return "break"
        total = max(0, self._axis_length() - self.sash_width)
        pos = self._clamp(total, self._pointer_axis(event) - self._drag_offset)
        self._drag_pos = pos
        self._update_preview(pos)
        return "break"

    def _on_drag_end(self, _event: tk.Event) -> str:
        if not self._dragging:
            return "break"
        self._dragging = False
        self.sash.configure(background=self._SASH_BG)
        if self._preview is not None:
            self._preview.place_forget()
        if self._drag_pos is not None:
            total = max(0, self._axis_length() - self.sash_width)
            if total > 0:
                self._ratio = self._clamp(total, self._drag_pos) / total
            self._drag_pos = None
        try:
            self._layout()
        except tk.TclError:
            pass
        return "break"

    def _update_preview(self, pos: int) -> None:
        preview = self._preview
        if preview is None:
            return
        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 1 or height <= 1:
            return
        try:
            if self.orient == "horizontal":
                x = pos + (self.sash_width - 2) // 2
                x = max(0, min(x, max(0, width - 2)))
                preview.place(x=x, y=0, width=2, height=height)
            else:
                y = pos + (self.sash_width - 2) // 2
                y = max(0, min(y, max(0, height - 2)))
                preview.place(x=0, y=y, width=width, height=2)
            preview.lift()
        except tk.TclError:
            pass

    def _on_destroy(self, event: tk.Event) -> None:
        if str(event.widget) != str(self):
            return
        job = self._layout_job
        self._layout_job = None
        if job is not None:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass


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
