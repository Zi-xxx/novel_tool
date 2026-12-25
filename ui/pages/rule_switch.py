"""规则开关页：读 rules.yaml，每条规则一行（启用 + 上移 / 下移）。"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from ui.pages.rule_detail import RuleDetailDialog
from ui.services.app_state import AppState
from ui.services.paths import rules_config_path, rules_write_path
from ui.services.rule_docs import load_rule_doc
from ui.services.rules_store import (
    RuleItem,
    format_rule_name,
    load_pipeline_items,
    save_pipeline_items,
)
from ui.widgets import ScrollableFrame

TITLE = "规则开关"


class RuleSwitchPage(ttk.Frame):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, padding=10)
        self._items: list[RuleItem] = load_pipeline_items(rules_config_path())
        self._dirty = False
        self._rows: list[ttk.Frame] = []
        self._detail_dialog: RuleDetailDialog | None = None

        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        ttk.Label(
            self,
            text="勾选启用；上移 / 下移调整执行顺序。点击“查看说明”可阅读规则注释、"
            "配置内容（rules.yaml 中的参数与引用词表）和规则源码。禁用的规则以 "
            "`# [disabled]` 注释形式保留在 pipeline 中，YAML 其余内容与未知规则名原样保留。",
            foreground="#555555",
            wraplength=820,
            justify="left",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        self.scroll = ScrollableFrame(self)
        self.scroll.grid(row=1, column=0, sticky="nsew")

        bar = ttk.Frame(self)
        bar.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        bar.columnconfigure(3, weight=1)
        self.save_button = ttk.Button(bar, text="保存", command=self._save)
        self.save_button.grid(row=0, column=0, padx=(0, 6))
        self.reload_button = ttk.Button(bar, text="重新加载", command=self._reload)
        self.reload_button.grid(row=0, column=1, padx=(0, 6))
        ttk.Label(bar, text=f"配置文件：{rules_write_path()}").grid(
            row=0, column=2, padx=(8, 0)
        )
        self.status_var = tk.StringVar(value="已加载")
        ttk.Label(bar, textvariable=self.status_var, foreground="#555555").grid(
            row=0, column=3, sticky="w", padx=(12, 0)
        )

        self._rebuild_rows()

    def _rebuild_rows(self) -> None:
        for child in self.scroll.inner.winfo_children():
            child.destroy()
        self._rows.clear()

        if not self._items:
            ttk.Label(self.scroll.inner, text="pipeline 中没有规则").pack(anchor="w", padx=4)
            return

        last = len(self._items) - 1
        for index, item in enumerate(self._items):
            row = ttk.Frame(self.scroll.inner, padding=(4, 4))
            row.pack(fill="x", expand=True)
            row.columnconfigure(0, weight=1)

            variable = tk.BooleanVar(value=item.enabled)
            check = ttk.Checkbutton(
                row,
                text=f"{index + 1}. {format_rule_name(item.entry)}",
                variable=variable,
                command=lambda i=index, v=variable: self._on_toggle(i, v),
            )
            check.grid(row=0, column=0, sticky="w")

            up_button = ttk.Button(
                row,
                text="上移",
                width=5,
                command=lambda i=index: self._move(i, -1),
            )
            up_button.grid(row=0, column=1, sticky="e", padx=(8, 4))
            down_button = ttk.Button(
                row,
                text="下移",
                width=5,
                command=lambda i=index: self._move(i, 1),
            )
            down_button.grid(row=0, column=2, sticky="e")
            detail_button = ttk.Button(
                row,
                text="查看说明",
                width=9,
                command=lambda i=index: self._show_detail(i),
            )
            detail_button.grid(row=0, column=3, sticky="e", padx=(8, 0))
            if index == 0:
                up_button.state(["disabled"])
            if index == last:
                down_button.state(["disabled"])
            self._rows.append(row)

    def _set_dirty(self, flag: bool, message: str | None = None) -> None:
        self._dirty = flag
        if flag:
            self.status_var.set("● 有未保存更改")
        elif message is not None:
            self.status_var.set(message)

    def _on_toggle(self, index: int, variable: tk.BooleanVar) -> None:
        enabled_others = sum(
            1
            for i, item in enumerate(self._items)
            if i != index and item.enabled
        )
        if not variable.get() and enabled_others == 0:
            variable.set(True)
            messagebox.showwarning(
                "至少保留一条启用规则",
                "不能禁用最后一条启用规则，否则 Pipeline 无法运行。",
                parent=self,
            )
            return
        if self._items[index].enabled == bool(variable.get()):
            return
        self._items[index].enabled = bool(variable.get())
        self._set_dirty(True)

    def _move(self, index: int, delta: int) -> None:
        target = index + delta
        if not (0 <= index < len(self._items)) or not (0 <= target < len(self._items)):
            return
        self._items[index], self._items[target] = self._items[target], self._items[index]
        self._rebuild_rows()
        self._set_dirty(True)

    def _show_detail(self, index: int) -> RuleDetailDialog | None:
        if not (0 <= index < len(self._items)):
            return None
        item = self._items[index]
        try:
            doc = load_rule_doc(item.entry, rules_config_path())
        except Exception as exc:
            messagebox.showerror(
                "无法读取规则说明",
                f"读取 {item.entry} 的说明失败：\n{exc}",
                parent=self,
            )
            return None
        if self._detail_dialog is not None:
            try:
                if self._detail_dialog.winfo_exists():
                    self._detail_dialog.destroy()
            except tk.TclError:
                pass
        self._detail_dialog = RuleDetailDialog(
            self,
            doc,
            position=index + 1,
            total=len(self._items),
            enabled=item.enabled,
        )
        return self._detail_dialog

    def _save(self) -> None:
        try:
            save_pipeline_items(rules_write_path(), self._items)
            self._items = load_pipeline_items(rules_config_path())
        except Exception as exc:
            messagebox.showerror("保存失败", str(exc), parent=self)
            self.status_var.set("保存失败")
            return
        self._rebuild_rows()
        self._set_dirty(False, "已保存到 config/rules.yaml")

    def _reload(self) -> None:
        if self._dirty and not messagebox.askyesno(
            "重新加载", "有未保存更改，重新加载将丢弃。是否继续？", parent=self
        ):
            return
        try:
            self._items = load_pipeline_items(rules_config_path())
        except Exception as exc:
            messagebox.showerror("加载失败", str(exc), parent=self)
            self.status_var.set("加载失败")
            return
        self._rebuild_rows()
        self._set_dirty(False, "已重新加载")


def build(parent: tk.Misc, state: AppState | None = None) -> ttk.Frame:
    return RuleSwitchPage(parent)
