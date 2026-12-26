"""特殊格式处理页：手动选择单一小工具，局部预览命中并另存为标准格式。"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from special_formats import SpecialFormatTool, list_tools
from ui.services.app_state import AppState
from ui.services.paths import project_root
from ui.services.special_format_service import (
    SpecialFormatFilePreview,
    SpecialFormatFileResult,
    convert_special_format_file,
    preview_special_format_file,
)

TITLE = "特殊格式处理"


def _short(text: str, limit: int = 120) -> str:
    single = " ".join(text.splitlines()).strip()
    if len(single) <= limit:
        return single
    return single[: limit - 1] + "…"


class SpecialFormatPage(ttk.Frame):
    """主流程之前的手动预处理工具箱。

    主流程不检测特殊格式；用户发现输出异常后，在这里选一个小工具预览并转换，
    转换结果另存为新文件并自动设为当前小说，供「运行与报告」直接使用。
    """

    def __init__(self, parent: tk.Misc, state: AppState | None = None) -> None:
        super().__init__(parent, padding=10)
        self.state = state
        self._tools: list[SpecialFormatTool] = list(list_tools())
        self._tools_by_title = {tool.title: tool for tool in self._tools}
        self._last_preview: SpecialFormatFilePreview | None = None

        self.path_var = tk.StringVar(value=state.current_novel if state else "")
        self.tool_var = tk.StringVar(value=self._tools[0].title if self._tools else "")
        self.description_var = tk.StringVar()
        self.status_var = tk.StringVar(
            value="选择输入 txt 和小工具，先点「预览命中」确认；转换只另存新文件，不覆盖原文。"
        )

        self._build_ui()
        self._on_tool_selected()
        if state is not None:
            state.subscribe(self._on_novel_changed)

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(4, weight=1)

        ttk.Label(
            self,
            text=(
                "这里专门处理少见的特殊排版格式：每个小工具只解决一种格式。"
                "转换只改表示形式，不推断说话人；转换后请到「运行与报告」重新运行主流程。"
            ),
            foreground="#555555",
            wraplength=860,
            justify="left",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        file_bar = ttk.Frame(self)
        file_bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        file_bar.columnconfigure(1, weight=1)
        ttk.Label(file_bar, text="输入 txt:").grid(row=0, column=0, sticky="w")
        self.path_entry = ttk.Entry(file_bar, textvariable=self.path_var)
        self.path_entry.grid(row=0, column=1, sticky="ew", padx=(4, 6))
        self.browse_button = ttk.Button(
            file_bar, text="选择文件…", command=self._browse
        )
        self.browse_button.grid(row=0, column=2)

        tool_bar = ttk.Frame(self)
        tool_bar.grid(row=2, column=0, sticky="ew", pady=(0, 4))
        tool_bar.columnconfigure(4, weight=1)
        ttk.Label(tool_bar, text="小工具:").grid(row=0, column=0, sticky="w")
        titles = [tool.title for tool in self._tools]
        self.tool_combo = ttk.Combobox(
            tool_bar,
            textvariable=self.tool_var,
            values=titles,
            state="readonly",
            width=28,
        )
        self.tool_combo.grid(row=0, column=1, sticky="w", padx=(4, 8))
        self.tool_combo.bind("<<ComboboxSelected>>", self._on_tool_selected)
        self.preview_button = ttk.Button(
            tool_bar, text="预览命中", command=self._preview
        )
        self.preview_button.grid(row=0, column=2, padx=(0, 6))
        self.convert_button = ttk.Button(
            tool_bar, text="转换并另存为…", command=self._convert_as
        )
        self.convert_button.grid(row=0, column=3, padx=(0, 8))
        ttk.Label(tool_bar, textvariable=self.status_var, foreground="#555555").grid(
            row=0, column=4, sticky="w"
        )

        ttk.Label(
            self,
            textvariable=self.description_var,
            foreground="#333333",
            wraplength=860,
            justify="left",
        ).grid(row=3, column=0, sticky="w", pady=(0, 6))

        self.output = scrolledtext.ScrolledText(
            self,
            wrap="word",
            height=20,
            state="disabled",
            font=("Microsoft YaHei UI", 10),
        )
        self.output.grid(row=4, column=0, sticky="nsew")

    def _current_tool(self) -> SpecialFormatTool | None:
        return self._tools_by_title.get(self.tool_var.get().strip())

    def _set_output(self, text: str) -> None:
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("1.0", text)
        self.output.configure(state="disabled")

    def _on_novel_changed(self, path: str) -> None:
        self.path_var.set(path)
        self._last_preview = None
        self.status_var.set("已切换输入文件，点击「预览命中」查看命中情况。")

    def _on_tool_selected(self, _event: object | None = None) -> None:
        tool = self._current_tool()
        if tool is None:
            self.description_var.set("当前没有可用的小工具。")
            return
        lines = [tool.summary, *tool.notes]
        self.description_var.set(" ".join(lines))
        self._last_preview = None

    def _browse(self) -> None:
        initial = project_root() / "test_samples"
        if not initial.is_dir():
            initial = project_root()
        chosen = filedialog.askopenfilename(
            parent=self,
            title="选择要预处理的 txt",
            initialdir=str(initial),
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
        )
        if not chosen:
            return
        if self.state is not None:
            self.state.set_novel(chosen)
        else:
            self.path_var.set(chosen)
        self._preview()

    def _render_preview(self, result: SpecialFormatFilePreview) -> str:
        tool = self._current_tool()
        preview = result.preview
        lines = [
            "特殊格式预览",
            "=" * 60,
            f"小工具     : {tool.title if tool else preview.tool_id}",
            f"输入文件   : {result.input_path}",
            f"输入编码   : {result.input_encoding}",
            f"统计       : {preview.summary}",
            "",
            f"命中示例（显示 {len(preview.samples)} / {preview.matched_count} 条）",
            "-" * 60,
        ]
        if preview.samples:
            for item in preview.samples:
                lines.append(f"[第 {item.line_number} 行]")
                lines.append(f"  原: {_short(item.before)}")
                lines.append(f"  转: {_short(item.after)}")
        else:
            lines.append("（没有命中行）")
        if preview.skipped_samples:
            lines.extend(
                [
                    "",
                    f"跳过示例（显示 {len(preview.skipped_samples)} / {preview.skipped_count} 条）",
                    "-" * 60,
                ]
            )
            for item in preview.skipped_samples:
                lines.append(
                    f"[第 {item.line_number} 行] {item.reason}: {_short(item.text)}"
                )
        return "\n".join(lines) + "\n"

    def _render_conversion(self, result: SpecialFormatFileResult) -> str:
        tool = self._current_tool()
        conversion = result.conversion
        lines = [
            "特殊格式转换完成",
            "=" * 60,
            f"小工具     : {tool.title if tool else conversion.tool_id}",
            f"输入文件   : {result.input_path}",
            f"输出文件   : {result.output_path}",
            f"输入编码   : {result.input_encoding}",
            f"统计       : {conversion.summary}",
        ]
        if conversion.skipped_samples:
            lines.extend(["", "跳过行", "-" * 60])
            for item in conversion.skipped_samples[:20]:
                lines.append(
                    f"[第 {item.line_number} 行] {item.reason}: {_short(item.text)}"
                )
        return "\n".join(lines) + "\n"

    def _preview(self) -> None:
        raw_path = self.path_var.get().strip()
        if not raw_path:
            messagebox.showwarning(
                "缺少输入文件", "请先选择要预处理的 txt 文件。", parent=self
            )
            return
        if not Path(raw_path).is_file():
            messagebox.showwarning(
                "文件不存在", f"找不到输入文件：\n{raw_path}", parent=self
            )
            return
        tool = self._current_tool()
        if tool is None:
            messagebox.showwarning("没有工具", "当前没有可用的小工具。", parent=self)
            return
        try:
            result = preview_special_format_file(raw_path, tool.tool_id)
        except Exception as exc:  # 读取/解码失败只影响本页，不崩主窗口
            messagebox.showerror(
                "预览失败", f"{type(exc).__name__}: {exc}", parent=self
            )
            self.status_var.set("预览失败")
            return
        self._last_preview = result
        self._set_output(self._render_preview(result))
        self.status_var.set(f"预览完成：{result.preview.summary}")

    def _convert_as(self) -> Path | None:
        raw_path = self.path_var.get().strip()
        if not raw_path:
            messagebox.showwarning(
                "缺少输入文件", "请先选择要预处理的 txt 文件。", parent=self
            )
            return None
        if not Path(raw_path).is_file():
            messagebox.showwarning(
                "文件不存在", f"找不到输入文件：\n{raw_path}", parent=self
            )
            return None
        tool = self._current_tool()
        if tool is None:
            messagebox.showwarning("没有工具", "当前没有可用的小工具。", parent=self)
            return None
        try:
            preview_result = preview_special_format_file(
                raw_path, tool.tool_id, sample_limit=5
            )
        except Exception as exc:
            messagebox.showerror(
                "读取失败", f"{type(exc).__name__}: {exc}", parent=self
            )
            self.status_var.set("读取失败")
            return None
        if preview_result.preview.matched_count == 0:
            self._set_output(
                self._render_preview(preview_result)
                + "\n当前小工具没有发现可转换的行，未写出文件。\n"
            )
            self.status_var.set("没有命中，未写出文件")
            messagebox.showwarning(
                "没有命中",
                f"「{tool.title}」在这篇文件中没有发现可转换的行。\n"
                "请确认是否选错了小工具或输入文件。",
                parent=self,
            )
            return None

        source = Path(raw_path)
        initial_dir = source.parent if source.parent.is_dir() else project_root()
        chosen = filedialog.asksaveasfilename(
            parent=self,
            title="另存转换后的标准格式文件",
            initialdir=str(initial_dir),
            initialfile=f"{source.stem}_标准格式.txt",
            defaultextension=".txt",
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
        )
        if not chosen:
            return None
        target = Path(chosen)
        try:
            result = convert_special_format_file(raw_path, target, tool.tool_id)
        except Exception as exc:
            messagebox.showerror(
                "转换失败", f"{type(exc).__name__}: {exc}", parent=self
            )
            self.status_var.set("转换失败")
            return None

        self._last_preview = None
        self._set_output(self._render_conversion(result))
        if self.state is not None:
            self.state.set_novel(str(target))
        else:
            self.path_var.set(str(target))
        self.status_var.set(f"转换完成：{target.name}（{result.conversion.summary}）")
        messagebox.showinfo(
            "转换完成",
            f"{result.conversion.summary}\n已保存到：\n{target}\n\n"
            "转换结果已设为当前小说，可直接切到「运行与报告」运行。",
            parent=self,
        )
        return target


def build(parent: tk.Misc, state: AppState | None = None) -> ttk.Frame:
    return SpecialFormatPage(parent, state)
