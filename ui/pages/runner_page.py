"""一键处理页：用内置预设运行，只调用 ``run_pipeline_result``，不访问 Pipeline 内部。"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from core.io import write_text
from ui.services.app_state import AppState
from ui.services.output_formats import (
    OutputFormat,
    find_output_format_by_title,
    get_default_output_format,
    output_format_titles,
)
from ui.services.paths import project_root
from ui.services.runner import PipelineResult, run_pipeline_result

TITLE = "一键处理"


class RunnerPage(ttk.Frame):
    def __init__(self, parent: tk.Misc, state: AppState | None = None) -> None:
        super().__init__(parent, padding=10)
        self.state = state
        self._running = False
        self._last_result: PipelineResult | None = None
        self._queue: queue.Queue[tuple[str, object]] = queue.Queue()

        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        top = ttk.Frame(self)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="输入 txt：").grid(row=0, column=0, sticky="w")
        self.path_var = tk.StringVar(value=state.current_novel if state else "")
        self.path_entry = ttk.Entry(top, textvariable=self.path_var)
        self.path_entry.grid(row=0, column=1, sticky="ew", padx=(4, 6))
        self.browse_button = ttk.Button(top, text="选择文件…", command=self._browse)
        self.browse_button.grid(row=0, column=2)

        ttk.Label(top, text="输出格式：").grid(
            row=1, column=0, sticky="w", pady=(8, 0)
        )
        default_format = get_default_output_format()
        self.output_format_var = tk.StringVar(value=default_format.title)
        self.output_format_combo = ttk.Combobox(
            top,
            textvariable=self.output_format_var,
            values=output_format_titles(),
            state="readonly",
            width=24,
        )
        self.output_format_combo.grid(row=1, column=1, sticky="w", padx=(4, 6), pady=(8, 0))
        self.output_format_desc_var = tk.StringVar(value=default_format.description)
        ttk.Label(
            top,
            textvariable=self.output_format_desc_var,
            foreground="#555555",
        ).grid(row=1, column=2, sticky="w", pady=(8, 0))
        self.output_format_combo.bind("<<ComboboxSelected>>", self._on_format_selected)

        bar = ttk.Frame(self)
        bar.grid(row=1, column=0, sticky="ew", pady=(8, 6))
        bar.columnconfigure(2, weight=1)
        self.run_button = ttk.Button(bar, text="运行", width=10, command=self._start_run)
        self.run_button.grid(row=0, column=0)
        self.save_button = ttk.Button(
            bar, text="保存输出…", command=self._save_output, state="disabled"
        )
        self.save_button.grid(row=0, column=1, padx=(6, 0))
        self.status_var = tk.StringVar(
            value="一键处理使用内置规则预设；每次运行重新加载配置参数与词表，完成后可另存输出"
        )
        ttk.Label(bar, textvariable=self.status_var, foreground="#555555").grid(
            row=0, column=2, sticky="w", padx=(8, 0)
        )

        self.output = scrolledtext.ScrolledText(
            self,
            wrap="word",
            height=20,
            state="disabled",
            font=("Microsoft YaHei UI", 10),
        )
        self.output.grid(row=2, column=0, sticky="nsew")
        if state is not None:
            state.subscribe(self._on_novel_changed)

    def _on_novel_changed(self, path: str) -> None:
        self.path_var.set(path)

    def _on_format_selected(self, _event: object = None) -> None:
        fmt = self._selected_output_format()
        self.output_format_desc_var.set(fmt.description)

    def _selected_output_format(self) -> OutputFormat:
        return (
            find_output_format_by_title(self.output_format_var.get())
            or get_default_output_format()
        )

    def _browse(self) -> None:
        initial = project_root() / "test_samples"
        if not initial.is_dir():
            initial = project_root()
        chosen = filedialog.askopenfilename(
            parent=self,
            title="选择输入 txt",
            initialdir=str(initial),
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
        )
        if chosen:
            if self.state is not None:
                self.state.set_novel(chosen)
            else:
                self.path_var.set(chosen)

    def _set_running(self, running: bool) -> None:
        self._running = running
        state = ["disabled"] if running else ["!disabled"]
        self.run_button.state(state)
        self.browse_button.state(state)
        self.output_format_combo.configure(
            state="disabled" if running else "readonly"
        )
        if running:
            self.save_button.state(["disabled"])

    def _set_output(self, text: str) -> None:
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("1.0", text)
        self.output.configure(state="disabled")

    def _start_run(self) -> None:
        if self._running:
            return
        input_path = self.path_var.get().strip()
        if not input_path:
            messagebox.showwarning("缺少输入文件", "请先选择输入 txt 文件。", parent=self)
            return
        self._last_result = None
        self.save_button.state(["disabled"])
        output_format = self._selected_output_format()
        self._set_running(True)
        self.status_var.set(f"使用「{output_format.title}」预设运行中，请稍候…")
        self._set_output("运行中…\n")

        work_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._queue = work_queue
        worker = threading.Thread(
            target=self._worker,
            args=(input_path, output_format, work_queue),
            daemon=True,
        )
        worker.start()
        self.after(50, self._poll, work_queue)

    def _worker(
        self,
        input_path: str,
        output_format: OutputFormat,
        work_queue: queue.Queue[tuple[str, object]],
    ) -> None:
        try:
            result = run_pipeline_result(
                input_path,
                rule_entries=output_format.rule_entries,
                config_overrides=output_format.config_overrides,
                output_format_title=output_format.title,
            )
        except Exception as exc:
            detail = traceback.format_exc()
            work_queue.put(
                ("error", f"运行失败：{type(exc).__name__}: {exc}\n\n{detail}")
            )
        else:
            work_queue.put(("ok", result))

    def _poll(self, work_queue: queue.Queue[tuple[str, object]]) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            kind, payload = work_queue.get_nowait()
        except queue.Empty:
            self.after(50, self._poll, work_queue)
            return

        self._set_running(False)
        if kind == "ok" and isinstance(payload, PipelineResult):
            self._last_result = payload
            self._set_output(payload.report)
            self.save_button.state(["!disabled"])
            self.status_var.set("运行完成，可点击“保存输出…”另存结果")
        else:
            self._last_result = None
            self._set_output(str(payload))
            self.save_button.state(["disabled"])
            self.status_var.set("运行失败")

    def _save_output(self) -> Path | None:
        result = self._last_result
        if result is None:
            messagebox.showwarning(
                "没有可保存的结果", "请先成功运行一次，再保存输出。", parent=self
            )
            return None
        input_text = self.path_var.get().strip()
        source = Path(input_text) if input_text else Path("output.txt")
        initial_dir = (
            source.parent if input_text and source.parent.is_dir() else project_root()
        )
        initial_name = f"{source.stem or 'output'}_output.txt"
        chosen = filedialog.asksaveasfilename(
            parent=self,
            title="保存处理结果",
            initialdir=str(initial_dir),
            initialfile=initial_name,
            defaultextension=".txt",
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
        )
        if not chosen:
            return None
        target = Path(chosen)
        try:
            write_text(target, result.output, encoding=result.output_encoding)
        except (OSError, ValueError) as exc:
            messagebox.showerror(
                "保存失败", f"写入 {target} 失败：\n{exc}", parent=self
            )
            self.status_var.set("保存失败")
            return None
        self.status_var.set(f"已保存输出：{target}")
        return target


def build(parent: tk.Misc, state: AppState | None = None) -> ttk.Frame:
    return RunnerPage(parent, state)
