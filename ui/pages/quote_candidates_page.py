"""引号候选页：扫描小说中的所有引号片段，勾选后追加到非对话引号词表。"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
import traceback
from collections.abc import Callable
from tkinter import filedialog, messagebox, ttk
from typing import Any

from ui.services.app_state import AppState
from ui.services.quote_candidates_service import (
    append_to_non_dialogue_quotes,
    scan_quote_candidates_from_file,
)

TITLE = "引号候选"


def _run_scan(
    scan_func: Callable[..., list[dict[str, Any]]],
    path: str,
    min_count: int,
    limit: int,
    work_queue: queue.Queue[tuple[str, object]],
) -> None:
    """后台线程入口：只做文件扫描与结果投递，不触碰任何 Tk 对象。"""
    try:
        candidates = scan_func(path, min_count=min_count, limit=limit)
    except (OSError, ValueError) as exc:
        work_queue.put(("error", str(exc)))
    except Exception as exc:  # 后台线程不能把异常抛给 Tk 主循环
        work_queue.put(
            ("error", f"{type(exc).__name__}: {exc}\n\n{traceback.format_exc()}")
        )
    else:
        work_queue.put(("ok", candidates))


class QuoteCandidatesPage(ttk.Frame):
    def __init__(self, parent: tk.Misc, state: AppState | None = None) -> None:
        super().__init__(parent, padding=10)
        self.state = state
        self._candidates: list[dict[str, Any]] = []
        self._checked: set[str] = set()
        self._row_to_name: dict[str, str] = {}
        self._scanning = False
        self._rescan_after_current = False
        self._poll_after_id: str | None = None
        self._file_var = tk.StringVar(value=state.current_novel if state else "")
        self._min_count_var = tk.StringVar(value="1")
        self._limit_var = tk.StringVar(value="300")
        self._status_var = tk.StringVar(value="选择小说 txt 后点击「扫描候选」。")
        self._build_ui()
        if state is not None:
            state.subscribe(self._on_novel_changed)

    def _on_novel_changed(self, path: str) -> None:
        self._file_var.set(path)

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=3)
        self.rowconfigure(3, weight=1)

        ttk.Label(
            self,
            text="扫描结果已排除非对话引号词表中的词条；勾选后追加写入 config/wordlists/non_dialogue_quotes.txt，"
            "命中即内联为【】、不单独加说话人标签。",
            foreground="#555555",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        bar = ttk.Frame(self)
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        bar.columnconfigure(1, weight=1)
        ttk.Label(bar, text="小说文件:").grid(row=0, column=0, sticky="w", padx=(0, 4))
        ttk.Entry(bar, textvariable=self._file_var).grid(
            row=0, column=1, sticky="ew", padx=(0, 4)
        )
        ttk.Button(bar, text="浏览…", command=self._choose_file).grid(
            row=0, column=2, padx=(0, 8)
        )
        ttk.Label(bar, text="最低频次:").grid(row=0, column=3, padx=(0, 4))
        ttk.Entry(bar, textvariable=self._min_count_var, width=5).grid(
            row=0, column=4, padx=(0, 8)
        )
        ttk.Label(bar, text="最多显示:").grid(row=0, column=5, padx=(0, 4))
        ttk.Entry(bar, textvariable=self._limit_var, width=6).grid(
            row=0, column=6, padx=(0, 8)
        )
        self.scan_button = ttk.Button(bar, text="扫描候选", command=self._scan)
        self.scan_button.grid(row=0, column=7)

        table_frame = ttk.Frame(self)
        table_frame.grid(row=2, column=0, sticky="nsew")
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        columns = ("selected", "name", "count", "label", "matched_rule", "example")
        self.tree = ttk.Treeview(
            table_frame, columns=columns, show="headings", selectmode="browse"
        )
        headings = {
            "selected": ("✓", 36),
            "name": ("引号内容", 170),
            "count": ("频次", 60),
            "label": ("当前分类", 80),
            "matched_rule": ("匹配规则", 180),
            "example": ("位置与上下文", 340),
        }
        for key, (text, width) in headings.items():
            self.tree.heading(key, text=text)
            self.tree.column(key, width=width, stretch=(key == "example"))
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(
            table_frame, orient="vertical", command=self.tree.yview
        )
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<Button-1>", self._on_click)

        detail = ttk.LabelFrame(self, text="上下文预览", padding=6)
        detail.grid(row=3, column=0, sticky="nsew", pady=(8, 0))
        detail.columnconfigure(0, weight=1)
        detail.rowconfigure(0, weight=1)
        self.detail_text = tk.Text(
            detail, height=5, wrap="char", state="disabled",
        )
        self.detail_text.grid(row=0, column=0, sticky="nsew")

        bottom = ttk.Frame(self)
        bottom.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        bottom.columnconfigure(2, weight=1)
        ttk.Button(bottom, text="全选", command=self._select_all).grid(
            row=0, column=0, padx=(0, 4)
        )
        ttk.Button(bottom, text="取消全选", command=self._clear_all).grid(
            row=0, column=1, padx=(0, 8)
        )
        ttk.Button(
            bottom,
            text="将勾选加入非对话引号词表",
            command=self._append_selected,
        ).grid(row=0, column=2, sticky="w")
        ttk.Label(bottom, textvariable=self._status_var).grid(
            row=0, column=3, sticky="e"
        )

    def _choose_file(self) -> None:
        path = filedialog.askopenfilename(
            title="选择小说文本",
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
        )
        if path:
            if self.state is not None:
                self.state.set_novel(path)
            else:
                self._file_var.set(path)

    def _parse_int(self, var: tk.StringVar, field: str) -> int | None:
        try:
            value = int(var.get().strip())
        except ValueError:
            messagebox.showerror("输入错误", f"{field} 必须是正整数。")
            return None
        if value < 1:
            messagebox.showerror("输入错误", f"{field} 必须是正整数。")
            return None
        return value

    def _scan(self) -> None:
        if self._scanning:
            return
        path = self._file_var.get().strip()
        if not path:
            messagebox.showwarning("未选择文件", "请先选择要扫描的小说 txt 文件。")
            return
        min_count = self._parse_int(self._min_count_var, "最低频次")
        limit = self._parse_int(self._limit_var, "最多显示")
        if min_count is None or limit is None:
            return
        self._scanning = True
        self.scan_button.state(["disabled"])
        self._status_var.set("扫描中，请稍候…")
        work_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        threading.Thread(
            target=_run_scan,
            args=(scan_quote_candidates_from_file, path, min_count, limit, work_queue),
            daemon=True,
        ).start()
        self._schedule_poll(work_queue)

    def _schedule_poll(self, work_queue: queue.Queue[tuple[str, object]]) -> None:
        self._poll_after_id = self.after(50, self._poll_scan, work_queue)

    def destroy(self) -> None:
        if self._poll_after_id is not None:
            try:
                self.after_cancel(self._poll_after_id)
            except tk.TclError:
                pass
            self._poll_after_id = None
        super().destroy()

    def _poll_scan(self, work_queue: queue.Queue[tuple[str, object]]) -> None:
        self._poll_after_id = None
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            kind, payload = work_queue.get_nowait()
        except queue.Empty:
            self._schedule_poll(work_queue)
            return
        self._scanning = False
        self.scan_button.state(["!disabled"])
        if kind == "ok" and isinstance(payload, list):
            self._apply_candidates(payload)
            self._status_var.set(f"扫描完成：{len(payload)} 条引号候选。")
        else:
            self._status_var.set("扫描失败")
            messagebox.showerror("扫描失败", str(payload), parent=self)
        if self._rescan_after_current:
            self._rescan_after_current = False
            self._scan()

    def _request_rescan(self) -> None:
        """追加词条后刷新候选列表；若后台扫描仍在进行，等它结束后再扫一次。"""
        if not self._file_var.get().strip():
            return
        if self._scanning:
            self._rescan_after_current = True
            return
        self._scan()

    def _apply_candidates(self, candidates: list[dict[str, Any]]) -> None:
        self._candidates = candidates
        self._checked.clear()
        self._row_to_name.clear()
        self.tree.delete(*self.tree.get_children())
        for item in candidates:
            name = item["name"]
            example = item["examples"][0] if item["examples"] else {}
            preview = (
                f"第 {example.get('line', '?')} 行: "
                f"{example.get('before', '')}「{example.get('content', name)}」"
                f"{example.get('after', '')}"
                if example
                else ""
            )
            iid = self.tree.insert(
                "",
                "end",
                values=(
                    "✓" if name in self._checked else "",
                    name,
                    item["count"],
                    item["label"],
                    item["matched_rule"],
                    preview,
                ),
            )
            self._row_to_name[iid] = name
        self._show_detail("")

    def _on_click(self, event: tk.Event) -> None:
        iid = self.tree.identify_row(event.y)
        if not iid or iid not in self._row_to_name:
            return
        name = self._row_to_name[iid]
        if self.tree.identify_column(event.x) == "#1":
            if name in self._checked:
                self._checked.discard(name)
                self.tree.set(iid, "selected", "")
            else:
                self._checked.add(name)
                self.tree.set(iid, "selected", "✓")
        else:
            self._show_detail(iid)

    def _show_detail(self, iid: str) -> None:
        self.detail_text.configure(state="normal")
        self.detail_text.delete("1.0", "end")
        candidate = next(
            (item for item in self._candidates if item["name"] == self._row_to_name.get(iid)),
            None,
        )
        if candidate is None:
            self.detail_text.insert("1.0", "点击任意行可查看该引号在文中的位置与上下文。")
        else:
            lines = [
                f"「{candidate['name']}」  频次={candidate['count']}  "
                f"分类分布={candidate['labels']}  规则分布={candidate['rules']}"
            ]
            for example in candidate["examples"]:
                lines.append(
                    f"  第 {example['line']} 行 [{example['label']} / {example['matched_rule']}]: "
                    f"...{example['before']}「{example['content']}」{example['after']}..."
                )
            self.detail_text.insert("1.0", "\n".join(lines))
        self.detail_text.configure(state="disabled")

    def _select_all(self) -> None:
        for iid, name in self._row_to_name.items():
            self._checked.add(name)
            self.tree.set(iid, "selected", "✓")

    def _clear_all(self) -> None:
        self._checked.clear()
        for iid in self._row_to_name:
            self.tree.set(iid, "selected", "")

    def _append_selected(self) -> None:
        if not self._checked:
            messagebox.showinfo("未勾选", "请先勾选要加入非对话引号词表的候选。")
            return
        try:
            added = append_to_non_dialogue_quotes(sorted(self._checked))
        except (OSError, ValueError) as exc:
            messagebox.showerror("写入失败", str(exc))
            return
        self._request_rescan()
        messagebox.showinfo("已加入词表", f"新增 {len(added)} 个词条，运行规则时即刻生效。")


def build(parent: tk.Misc, state: AppState | None = None) -> ttk.Frame:
    return QuoteCandidatesPage(parent, state)
