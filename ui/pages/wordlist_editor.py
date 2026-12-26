"""配置驱动的文件编辑页：按 ``config/editors.yaml`` 渲染可用编辑器。"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk
from typing import Any

from ui.services.app_state import AppState
from ui.services.editors_store import (
    EditorEntry,
    format_kv_value,
    load_editors,
    parse_kv_document,
    parse_kv_value,
    serialize_kv_document,
    validate_yaml_text,
)
from ui.services.fileio import (
    EOL_LABELS,
    EditableDocument,
    read_document,
    write_document,
)
from ui.services.paths import editors_config_path
from ui.widgets import SplitPane

TITLE = "词表编辑"


class WordlistEditorPage(ttk.Frame):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, padding=10)
        self._entries: list[EditorEntry] = load_editors(editors_config_path())
        self._current_index: int | None = None
        self._current: EditorEntry | None = None
        self._doc: EditableDocument | None = None
        self._dirty = False
        self._editor_kind: str | None = None
        self._text_widget: tk.Text | None = None
        self._kv_pairs: dict[str, Any] = {}
        self._kv_tree: ttk.Treeview | None = None
        self._kv_iid_to_key: dict[str, str] = {}
        self._kv_key_var = tk.StringVar()
        self._kv_value_var = tk.StringVar()
        self._building = False

        self._build_ui()
        self._populate_file_list()
        if self._entries:
            self._select_index(0)

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        ttk.Label(
            self,
            text="文件清单来自 config/editors.yaml；保存时保留原换行风格（LF/CRLF）与 UTF-8 BOM 状态。",
            foreground="#555555",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        paned = SplitPane(
            self,
            orient="horizontal",
            sash_width=6,
            initial_ratio=0.27,
            min_first=210,
            min_second=380,
        )
        paned.grid(row=1, column=0, sticky="nsew")
        left = ttk.Frame(paned, padding=(0, 0, 4, 0))
        right = ttk.Frame(paned, padding=(4, 0, 0, 0))
        paned.add(left, minsize=210)
        paned.add(right, minsize=380)

        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)
        ttk.Label(left, text="可编辑文件").grid(row=0, column=0, sticky="w", pady=(0, 4))
        list_frame = ttk.Frame(left)
        list_frame.grid(row=1, column=0, sticky="nsew")
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)
        self.files_list = tk.Listbox(
            list_frame, exportselection=False, activestyle="dotbox", height=12, width=28
        )
        self.files_list.grid(row=0, column=0, sticky="nsew")
        list_scroll = ttk.Scrollbar(
            list_frame, orient="vertical", command=self.files_list.yview
        )
        list_scroll.grid(row=0, column=1, sticky="ns")
        self.files_list.configure(yscrollcommand=list_scroll.set)
        self.files_list.bind("<<ListboxSelect>>", self._on_select)

        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)
        header = ttk.Frame(right)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        self.header_var = tk.StringVar(value="请选择左侧文件")
        ttk.Label(
            header, textvariable=self.header_var, font=("Microsoft YaHei UI", 11, "bold")
        ).grid(row=0, column=0, sticky="w")
        self.meta_var = tk.StringVar(value="")
        ttk.Label(
            header, textvariable=self.meta_var, foreground="#555555"
        ).grid(row=1, column=0, sticky="w", pady=(2, 6))

        self.editor_host = ttk.Frame(right)
        self.editor_host.grid(row=1, column=0, sticky="nsew")
        self.editor_host.columnconfigure(0, weight=1)
        self.editor_host.rowconfigure(0, weight=1)

        bar = ttk.Frame(right)
        bar.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        bar.columnconfigure(2, weight=1)
        self.save_button = ttk.Button(bar, text="保存", command=self._save)
        self.save_button.grid(row=0, column=0, padx=(0, 6))
        self.reload_button = ttk.Button(bar, text="重新加载", command=self._reload_current)
        self.reload_button.grid(row=0, column=1, padx=(0, 6))
        self.status_var = tk.StringVar(value="未选择文件")
        ttk.Label(bar, textvariable=self.status_var, foreground="#555555").grid(
            row=0, column=2, sticky="w", padx=(8, 0)
        )
        self._update_buttons()

    def _populate_file_list(self) -> None:
        self.files_list.delete(0, "end")
        for entry in self._entries:
            self.files_list.insert("end", entry.title)

    def _update_buttons(self) -> None:
        has_current = self._current is not None
        can_save = has_current and self._doc is not None and self._editor_kind is not None
        self.save_button.state(["!disabled"] if can_save else ["disabled"])
        self.reload_button.state(["!disabled"] if has_current else ["disabled"])

    def _set_dirty(self, flag: bool, message: str | None = None) -> None:
        self._dirty = flag
        if message is not None:
            self.status_var.set(message)

    def _on_select(self, _event: tk.Event | None = None) -> None:
        selection = self.files_list.curselection()
        if not selection:
            return
        new_index = int(selection[0])
        if new_index == self._current_index:
            return
        if self._dirty and not messagebox.askyesno(
            "未保存修改",
            "当前文件有未保存修改，切换后将丢弃。是否继续？",
            parent=self,
        ):
            self.files_list.selection_clear(0, "end")
            if self._current_index is not None:
                self.files_list.selection_set(self._current_index)
            return
        self._select_index(new_index)

    def _select_index(self, index: int) -> None:
        if not (0 <= index < len(self._entries)):
            return
        self.files_list.selection_clear(0, "end")
        self.files_list.selection_set(index)
        self.files_list.see(index)
        self._open_entry(index)

    def _destroy_editor(self) -> None:
        for child in self.editor_host.winfo_children():
            child.destroy()
        self._editor_kind = None
        self._text_widget = None
        self._kv_tree = None
        self._kv_iid_to_key = {}
        self._kv_pairs = {}
        self._building = False
        self._kv_key_var.set("")
        self._kv_value_var.set("")
        self.save_button.state(["disabled"])

    def _show_editor_error(self, message: str) -> None:
        self._destroy_editor()
        box = ttk.Frame(self.editor_host, padding=16)
        box.grid(row=0, column=0, sticky="nsew")
        ttk.Label(
            box,
            text=message,
            foreground="#b00020",
            justify="left",
            wraplength=580,
        ).pack(anchor="w")

    def _open_entry(self, index: int) -> None:
        entry = self._entries[index]
        self._destroy_editor()
        self._current_index = index
        self._current = entry
        self.header_var.set(entry.title)
        self.meta_var.set(
            f"{entry.path_label}   ·   type={entry.type}   ·   id={entry.id}"
        )
        self.status_var.set("加载中…")
        self._dirty = False

        try:
            doc = read_document(entry.read_path)
        except Exception as exc:
            self._doc = None
            self._show_editor_error(f"无法读取 {entry.path_label}：\n{exc}")
            self.status_var.set("读取失败")
            self._update_buttons()
            return

        self._doc = doc
        try:
            if entry.type in ("line_list", "yaml_text"):
                self._build_text_editor(entry.type, doc)
            elif entry.type == "kv":
                self._build_kv_editor(doc)
            else:  # load_editors 已校验，这里只是防御
                raise ValueError(f"未知编辑器类型: {entry.type}")
        except Exception as exc:
            self._doc = None
            self._show_editor_error(f"无法打开 {entry.path_label}：\n{exc}")
            self.status_var.set("打开失败")
            self._update_buttons()
            return

        self._update_buttons()
        format_label = EOL_LABELS.get(doc.eol, doc.eol)
        if doc.bom:
            format_label += " + UTF-8 BOM"
        self._set_dirty(False, f"已加载（{format_label}）")

    # ---------- 文本编辑器：line_list / yaml_text ----------

    def _build_text_editor(self, kind: str, doc: EditableDocument) -> None:
        widget = scrolledtext.ScrolledText(
            self.editor_host,
            wrap="char",
            undo=True,
            font=("Consolas", 10),
        )
        widget.grid(row=0, column=0, sticky="nsew")
        self._building = True
        try:
            widget.insert("1.0", doc.text)
            widget.edit_reset()
            widget.edit_modified(False)
        finally:
            self._building = False
        widget.bind("<<Modified>>", self._on_text_modified)
        widget.bind("<Control-s>", self._on_save_shortcut)
        widget.bind("<Control-S>", self._on_save_shortcut)
        self._text_widget = widget
        self._editor_kind = kind

    def _on_text_modified(self, event: tk.Event) -> None:
        if self._building:
            return
        widget = event.widget
        if isinstance(widget, tk.Text) and widget.edit_modified():
            self._set_dirty(True, "● 未保存修改")
            widget.edit_modified(False)

    def _on_save_shortcut(self, _event: tk.Event) -> str:
        self._save()
        return "break"

    # ---------- KV 编辑器 ----------

    def _build_kv_editor(self, doc: EditableDocument) -> None:
        pairs = parse_kv_document(doc.text)
        frame = ttk.Frame(self.editor_host)
        frame.grid(row=0, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)

        tree_frame = ttk.Frame(frame)
        tree_frame.grid(row=0, column=0, sticky="nsew")
        tree_frame.columnconfigure(0, weight=1)
        tree_frame.rowconfigure(0, weight=1)
        tree = ttk.Treeview(
            tree_frame,
            columns=("key", "value"),
            show="headings",
            selectmode="browse",
            height=10,
        )
        tree.heading("key", text="键")
        tree.heading("value", text="值")
        tree.column("key", width=180, anchor="w")
        tree.column("value", width=360, anchor="w")
        tree.grid(row=0, column=0, sticky="nsew")
        y_scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
        y_scroll.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=y_scroll.set)
        tree.bind("<<TreeviewSelect>>", self._on_kv_select)
        tree.bind("<Control-s>", self._on_save_shortcut)
        tree.bind("<Control-S>", self._on_save_shortcut)
        self._kv_tree = tree
        self._kv_pairs = pairs
        self._refresh_kv_tree()

        form = ttk.Frame(frame)
        form.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        form.columnconfigure(1, weight=1)
        form.columnconfigure(3, weight=3)
        ttk.Label(form, text="键").grid(row=0, column=0, padx=(0, 4))
        ttk.Entry(form, textvariable=self._kv_key_var).grid(
            row=0, column=1, sticky="ew", padx=(0, 8)
        )
        ttk.Label(form, text="值").grid(row=0, column=2, padx=(0, 4))
        ttk.Entry(form, textvariable=self._kv_value_var).grid(
            row=0, column=3, sticky="ew", padx=(0, 8)
        )

        buttons = ttk.Frame(frame)
        buttons.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        ttk.Button(buttons, text="添加新键", command=self._kv_add).pack(side="left")
        ttk.Button(buttons, text="更新所选", command=self._kv_update).pack(
            side="left", padx=(6, 0)
        )
        ttk.Button(buttons, text="删除所选", command=self._kv_delete).pack(
            side="left", padx=(6, 0)
        )
        ttk.Label(
            buttons,
            text="提示：值按 YAML 标量解析（如 true / 3 / 文本）；空文件保存为空映射 {}",
            foreground="#777777",
        ).pack(side="left", padx=(12, 0))
        self._editor_kind = "kv"

    def _refresh_kv_tree(self, select_key: str | None = None) -> None:
        tree = self._kv_tree
        if tree is None:
            return
        tree.delete(*tree.get_children())
        self._kv_iid_to_key = {}
        for index, (key, value) in enumerate(self._kv_pairs.items()):
            iid = f"row-{index}"
            self._kv_iid_to_key[iid] = key
            tree.insert("", "end", iid=iid, values=(key, format_kv_value(value)))
        if select_key is not None:
            target_iid = next(
                (iid for iid, key in self._kv_iid_to_key.items() if key == select_key),
                None,
            )
            if target_iid is not None:
                tree.selection_set(target_iid)
                tree.focus(target_iid)
                tree.see(target_iid)

    def _selected_kv_key(self) -> str | None:
        if self._kv_tree is None:
            return None
        selection = self._kv_tree.selection()
        if not selection:
            return None
        return self._kv_iid_to_key.get(selection[0])

    def _on_kv_select(self, _event: tk.Event | None = None) -> None:
        key = self._selected_kv_key()
        if key is None:
            return
        self._kv_key_var.set(key)
        self._kv_value_var.set(format_kv_value(self._kv_pairs.get(key)))

    def _kv_add(self) -> None:
        key = self._kv_key_var.get().strip()
        if not key:
            messagebox.showwarning("键不能为空", "请输入键名。", parent=self)
            return
        if key in self._kv_pairs:
            messagebox.showwarning(
                "键已存在",
                f"键 {key!r} 已存在；请选中该行后使用“更新所选”。",
                parent=self,
            )
            return
        try:
            value = parse_kv_value(self._kv_value_var.get())
        except ValueError as exc:
            messagebox.showerror("值无效", str(exc), parent=self)
            return
        self._kv_pairs[key] = value
        self._refresh_kv_tree(select_key=key)
        self._set_dirty(True, "● 未保存修改")

    def _kv_update(self) -> None:
        old_key = self._selected_kv_key()
        if old_key is None:
            messagebox.showwarning("未选择行", "请先在表格中选择要更新的行。", parent=self)
            return
        new_key = self._kv_key_var.get().strip()
        if not new_key:
            messagebox.showwarning("键不能为空", "请输入键名。", parent=self)
            return
        if new_key != old_key and new_key in self._kv_pairs:
            messagebox.showwarning(
                "键已存在", f"键 {new_key!r} 已存在，请换一个键名。", parent=self
            )
            return
        try:
            value = parse_kv_value(self._kv_value_var.get())
        except ValueError as exc:
            messagebox.showerror("值无效", str(exc), parent=self)
            return
        if new_key == old_key:
            self._kv_pairs[old_key] = value
        else:
            updated: dict[str, Any] = {}
            for key, current in self._kv_pairs.items():
                if key == old_key:
                    updated[new_key] = value
                else:
                    updated[key] = current
            self._kv_pairs = updated
        self._refresh_kv_tree(select_key=new_key)
        self._set_dirty(True, "● 未保存修改")

    def _kv_delete(self) -> None:
        key = self._selected_kv_key()
        if key is None:
            messagebox.showwarning("未选择行", "请先在表格中选择要删除的行。", parent=self)
            return
        self._kv_pairs.pop(key, None)
        self._kv_key_var.set("")
        self._kv_value_var.set("")
        self._refresh_kv_tree()
        self._set_dirty(True, "● 未保存修改")

    # ---------- 保存 / 重新加载 ----------

    def _save(self) -> None:
        if (
            self._current is None
            or self._doc is None
            or self._editor_kind is None
        ):
            return
        entry = self._current
        if self._editor_kind in ("line_list", "yaml_text"):
            if self._text_widget is None:
                return
            content = self._text_widget.get("1.0", "end-1c")
            if self._editor_kind == "yaml_text":
                try:
                    validate_yaml_text(content)
                except ValueError as exc:
                    messagebox.showerror("无法保存", str(exc), parent=self)
                    self.status_var.set("保存失败：YAML 语法错误")
                    return
        else:
            content = serialize_kv_document(self._kv_pairs)

        try:
            write_document(
                entry.write_path, content, eol=self._doc.eol, bom=self._doc.bom
            )
        except Exception as exc:
            messagebox.showerror(
                "保存失败", f"写入 {entry.path_label} 失败：\n{exc}", parent=self
            )
            self.status_var.set("保存失败")
            return

        if self._text_widget is not None:
            self._text_widget.edit_modified(False)
        format_label = EOL_LABELS.get(self._doc.eol, self._doc.eol)
        if self._doc.bom:
            format_label += " + UTF-8 BOM"
        self._set_dirty(False, f"已保存：{entry.path_label}（{format_label}）")

    def _reload_current(self) -> None:
        if self._current_index is None:
            return
        if self._dirty and not messagebox.askyesno(
            "重新加载",
            "当前文件有未保存修改，重新加载将丢弃。是否继续？",
            parent=self,
        ):
            return
        self._open_entry(self._current_index)


def build(parent: tk.Misc, state: AppState | None = None) -> ttk.Frame:
    return WordlistEditorPage(parent)
