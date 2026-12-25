"""规则详情窗口：查看一条规则的注释说明、配置内容与源码。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Mapping
from tkinter import scrolledtext, ttk

from ui.services.rule_docs import RuleDoc, render_config_text, render_source_text


def _readonly_text(
    parent: tk.Misc, *, font: tuple[str, int], wrap: str = "word"
) -> scrolledtext.ScrolledText:
    widget = scrolledtext.ScrolledText(
        parent,
        wrap=wrap,
        font=font,
        padx=8,
        pady=6,
        relief="flat",
        background="#fbfbfb",
        highlightthickness=1,
        highlightbackground="#d9d9d9",
    )
    widget.configure(state="disabled")
    return widget


def _fill_text(widget: scrolledtext.ScrolledText, text: str) -> None:
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    widget.insert("1.0", text)
    widget.configure(state="disabled")


class RuleDetailDialog(tk.Toplevel):
    """非模态规则说明窗口；三个页签：规则说明 / 配置内容 / 规则源码。"""

    def __init__(
        self,
        parent: tk.Misc,
        doc: RuleDoc,
        *,
        position: int | None = None,
        total: int | None = None,
        enabled: bool | None = None,
    ) -> None:
        super().__init__(parent)
        self.doc = doc
        self.title(f"规则说明 - {doc.title}（{doc.name}）")
        self.geometry("840x640")
        self.minsize(660, 460)
        self.configure(padx=12, pady=10)
        try:
            self.transient(parent.winfo_toplevel())
        except tk.TclError:
            pass

        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        header = ttk.Frame(self)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(
            header,
            text=f"{doc.title}（{doc.name}）",
            font=("Microsoft YaHei UI", 12, "bold"),
        ).grid(row=0, column=0, sticky="w")
        meta_parts = [f"入口：{doc.entry}"]
        if position is not None and total is not None:
            meta_parts.append(f"规则链第 {position} / {total} 条")
        if enabled is not None:
            meta_parts.append("当前已启用" if enabled else "当前已禁用")
        meta_parts.append(f"配置节：config.{doc.config_key}")
        self.meta_var = tk.StringVar(value="   ·   ".join(meta_parts))
        ttk.Label(
            header, textvariable=self.meta_var, foreground="#555555"
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        self.warning_var = tk.StringVar()
        self.warning_label = ttk.Label(
            self,
            textvariable=self.warning_var,
            foreground="#b00020",
            wraplength=780,
            justify="left",
        )
        self.warning_label.grid(row=1, column=0, sticky="w", pady=(6, 0))
        warnings: list[str] = []
        if doc.load_error:
            warnings.append(f"⚠ 无法加载规则：{doc.load_error}")
        if doc.wordlist_error:
            warnings.append(f"⚠ 词表加载失败：{doc.wordlist_error}")
        elif doc.config_configured and not isinstance(
            doc.config_values, Mapping
        ):
            warnings.append(
                f"⚠ config.{doc.config_key} 不是映射配置，请检查 rules.yaml。"
            )
        self.warning_var.set("\n".join(warnings))
        if not warnings:
            self.warning_label.grid_remove()

        self.notebook = ttk.Notebook(self)
        self.notebook.grid(row=2, column=0, sticky="nsew", pady=(8, 8))

        intro_frame = ttk.Frame(self.notebook)
        config_frame = ttk.Frame(self.notebook)
        source_frame = ttk.Frame(self.notebook)
        self.notebook.add(intro_frame, text="规则说明")
        self.notebook.add(config_frame, text="配置内容")
        self.notebook.add(source_frame, text="规则源码")

        self.note_widget = _readonly_text(
            intro_frame, font=("Microsoft YaHei UI", 10)
        )
        self.note_widget.pack(fill="both", expand=True)
        intro_text = doc.description
        if doc.description_source == "fallback":
            intro_text = f"【自动生成的说明】\n{intro_text}"
        _fill_text(self.note_widget, intro_text + "\n")

        self.config_widget = _readonly_text(config_frame, font=("Consolas", 10))
        self.config_widget.pack(fill="both", expand=True)
        _fill_text(self.config_widget, render_config_text(doc))

        self.source_widget = _readonly_text(source_frame, font=("Consolas", 10))
        self.source_widget.pack(fill="both", expand=True)
        _fill_text(self.source_widget, render_source_text(doc))

        footer = ttk.Frame(self)
        footer.grid(row=3, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)
        self.hint_var = tk.StringVar(
            value="说明来自规则类的 docstring；配置与词表来自 config/rules.yaml。"
        )
        ttk.Label(
            footer, textvariable=self.hint_var, foreground="#777777"
        ).grid(row=0, column=0, sticky="w")
        self.close_button = ttk.Button(footer, text="关闭", command=self.destroy)
        self.close_button.grid(row=0, column=1, sticky="e")

        self.bind("<Escape>", lambda _event: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
