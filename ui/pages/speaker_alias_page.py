"""说话人归并页：预览说话人在文中的位置与上下文，勾选后归并并自定义输出人物名。"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
import traceback
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Any

from core.speaker_alias import (
    AliasError,
    normalize_groups,
    resolve_alias_map,
    summarize_speakers,
)
from ui.services.app_state import AppState
from ui.services.paths import project_root
from ui.services.speaker_alias_service import (
    aliases_config_path,
    analyze_novel,
    export_alias_groups,
    import_alias_groups,
    load_alias_groups,
    occurrences_for,
    save_alias_groups,
)
from ui.widgets import SplitPane

TITLE = "说话人归并"


class SpeakerAliasPage(ttk.Frame):
    def __init__(self, parent: tk.Misc, state: AppState | None = None) -> None:
        super().__init__(parent, padding=10)
        self.state = state
        self._text = ""
        self._speakers: list[dict[str, Any]] = []
        self._groups: list[dict[str, Any]] = []
        self._dirty = False
        self._analyzing = False
        self._queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._speaker_iid_to_name: dict[str, str] = {}
        self._group_iid_to_canonical: dict[str, str] = {}
        self._occ_iid_to_index: dict[str, int] = {}

        self._novel_var = tk.StringVar(value=state.current_novel if state else "")
        self._canonical_var = tk.StringVar()
        self._status_var = tk.StringVar(
            value="选择小说后点击「分析说话人」；[未知] 禁止参与归并，代词允许归并。"
        )
        self._build_ui()
        try:
            self._groups = load_alias_groups()
        except (OSError, ValueError) as exc:
            messagebox.showerror("归并配置读取失败", str(exc), parent=self)
        self._refresh_group_tree()
        if state is not None:
            state.subscribe(self._on_novel_changed)

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        ttk.Label(
            self,
            text="预览识别到的说话人及其上下文，勾选若干说话人并指定输出人物名；"
            "配置写入 " + str(aliases_config_path()) + "，支持导入 / 导出按小说存档。",
            foreground="#555555",
            wraplength=860,
            justify="left",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        bar = ttk.Frame(self)
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        bar.columnconfigure(1, weight=1)
        ttk.Label(bar, text="当前小说:").grid(row=0, column=0, sticky="w", padx=(0, 4))
        ttk.Entry(bar, textvariable=self._novel_var).grid(
            row=0, column=1, sticky="ew", padx=(0, 4)
        )
        self.browse_button = ttk.Button(bar, text="浏览…", command=self._choose_file)
        self.browse_button.grid(row=0, column=2, padx=(0, 8))
        self.analyze_button = ttk.Button(
            bar, text="分析说话人", command=self._start_analyze
        )
        self.analyze_button.grid(row=0, column=3, padx=(0, 8))
        ttk.Label(bar, textvariable=self._status_var, foreground="#555555").grid(
            row=0, column=4, sticky="e"
        )

        paned = SplitPane(
            self,
            orient="horizontal",
            sash_width=6,
            initial_ratio=0.4,
            min_first=300,
            min_second=320,
        )
        paned.grid(row=2, column=0, sticky="nsew")
        left = ttk.Frame(paned, padding=(0, 0, 4, 0))
        right = ttk.Frame(paned, padding=(4, 0, 0, 0))
        paned.add(left, minsize=300)
        paned.add(right, minsize=320)

        self._build_left(left)
        self._build_right(right)

    def _build_left(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(1, weight=2)
        parent.rowconfigure(3, weight=2)
        parent.rowconfigure(4, weight=1)

        ttk.Label(parent, text="识别到的说话人（可多选用于归并）").grid(
            row=0, column=0, sticky="w"
        )
        speaker_frame = ttk.Frame(parent)
        speaker_frame.grid(row=1, column=0, sticky="nsew", pady=(2, 6))
        speaker_frame.columnconfigure(0, weight=1)
        speaker_frame.rowconfigure(0, weight=1)
        self.speaker_tree = ttk.Treeview(
            speaker_frame,
            columns=("speaker", "count", "target", "rule"),
            show="headings",
            selectmode="extended",
            height=8,
        )
        for key, text, width in (
            ("speaker", "说话人", 110),
            ("count", "次数", 55),
            ("target", "归并到", 110),
            ("rule", "主要归属", 110),
        ):
            self.speaker_tree.heading(key, text=text)
            self.speaker_tree.column(key, width=width, anchor="w")
        self.speaker_tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(
            speaker_frame, orient="vertical", command=self.speaker_tree.yview
        )
        scroll.grid(row=0, column=1, sticky="ns")
        self.speaker_tree.configure(yscrollcommand=scroll.set)
        self.speaker_tree.bind("<<TreeviewSelect>>", self._on_speaker_select)

        ttk.Label(parent, text="该说话人在文中的出现位置").grid(
            row=2, column=0, sticky="w"
        )
        occ_frame = ttk.Frame(parent)
        occ_frame.grid(row=3, column=0, sticky="nsew", pady=(2, 4))
        occ_frame.columnconfigure(0, weight=1)
        occ_frame.rowconfigure(0, weight=1)
        self.occ_tree = ttk.Treeview(
            occ_frame,
            columns=("line", "content", "context"),
            show="headings",
            selectmode="browse",
            height=8,
        )
        for key, text, width in (
            ("line", "行", 50),
            ("content", "台词", 160),
            ("context", "上下文", 220),
        ):
            self.occ_tree.heading(key, text=text)
            self.occ_tree.column(key, width=width, anchor="w")
        self.occ_tree.grid(row=0, column=0, sticky="nsew")
        occ_scroll = ttk.Scrollbar(
            occ_frame, orient="vertical", command=self.occ_tree.yview
        )
        occ_scroll.grid(row=0, column=1, sticky="ns")
        self.occ_tree.configure(yscrollcommand=occ_scroll.set)
        self.occ_tree.bind("<<TreeviewSelect>>", self._on_occurrence_select)

        self.preview = scrolledtext.ScrolledText(
            parent, wrap="char", height=4, state="disabled", font=("Microsoft YaHei UI", 9)
        )
        self.preview.grid(row=4, column=0, sticky="nsew", pady=(4, 0))

    def _build_right(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(1, weight=1)

        ttk.Label(parent, text="归并分组（输出人物名 ← 别名集合）").grid(
            row=0, column=0, sticky="w"
        )
        group_frame = ttk.Frame(parent)
        group_frame.grid(row=1, column=0, sticky="nsew", pady=(2, 8))
        group_frame.columnconfigure(0, weight=1)
        group_frame.rowconfigure(0, weight=1)
        self.group_tree = ttk.Treeview(
            group_frame,
            columns=("canonical", "aliases"),
            show="headings",
            selectmode="browse",
            height=10,
        )
        self.group_tree.heading("canonical", text="输出人物名")
        self.group_tree.heading("aliases", text="包含的别名")
        self.group_tree.column("canonical", width=130, anchor="w")
        self.group_tree.column("aliases", width=360, anchor="w")
        self.group_tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(
            group_frame, orient="vertical", command=self.group_tree.yview
        )
        scroll.grid(row=0, column=1, sticky="ns")
        self.group_tree.configure(yscrollcommand=scroll.set)
        self.group_tree.bind("<<TreeviewSelect>>", self._on_group_select)

        form = ttk.Frame(parent)
        form.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        form.columnconfigure(2, weight=1)
        ttk.Label(form, text="输出人物名:").grid(row=0, column=0, sticky="w", padx=(0, 4))
        ttk.Entry(form, textvariable=self._canonical_var).grid(
            row=0, column=1, sticky="ew", padx=(0, 8)
        )
        ttk.Button(form, text="添加 / 更新分组", command=self._add_or_update_group).grid(
            row=0, column=2, padx=(0, 6)
        )
        ttk.Button(form, text="删除所选分组", command=self._delete_group).grid(
            row=0, column=3
        )

        bottom = ttk.Frame(parent)
        bottom.grid(row=3, column=0, sticky="ew")
        ttk.Button(bottom, text="导入配置…", command=self._import_config).grid(
            row=0, column=0, padx=(0, 6)
        )
        ttk.Button(bottom, text="导出配置…", command=self._export_config).grid(
            row=0, column=1, padx=(0, 6)
        )
        ttk.Button(bottom, text="保存配置", command=self._save_config).grid(
            row=0, column=2, padx=(0, 6)
        )
        ttk.Button(bottom, text="重新加载", command=self._reload_config).grid(
            row=0, column=3
        )

    # ---------- 共享小说状态 ----------

    def _on_novel_changed(self, path: str) -> None:
        self._novel_var.set(path)
        self._clear_analysis()

    def _clear_analysis(self) -> None:
        self._text = ""
        self._speakers = []
        self._speaker_iid_to_name.clear()
        self._occ_iid_to_index.clear()
        self.speaker_tree.delete(*self.speaker_tree.get_children())
        self.occ_tree.delete(*self.occ_tree.get_children())
        self._set_preview("")

    def _choose_file(self) -> None:
        chosen = filedialog.askopenfilename(
            parent=self,
            title="选择小说文本",
            initialdir=str(project_root()),
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
        )
        if chosen:
            if self.state is not None:
                self.state.set_novel(chosen)
            else:
                self._novel_var.set(chosen)
                self._clear_analysis()

    # ---------- 分析说话人 ----------

    def _start_analyze(self) -> None:
        if self._analyzing:
            return
        path = self._novel_var.get().strip()
        if not path:
            messagebox.showwarning("未选择小说", "请先选择要分析的小说 txt 文件。", parent=self)
            return
        self._analyzing = True
        self.analyze_button.state(["disabled"])
        self.browse_button.state(["disabled"])
        self._status_var.set("分析中，请稍候…")
        work_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._queue = work_queue
        threading.Thread(
            target=self._analyze_worker, args=(path, work_queue), daemon=True
        ).start()
        self.after(50, self._poll_analyze, work_queue)

    def _analyze_worker(
        self, path: str, work_queue: queue.Queue[tuple[str, object]]
    ) -> None:
        try:
            text, speakers = analyze_novel(path)
        except Exception as exc:
            work_queue.put(
                ("error", f"分析失败：{type(exc).__name__}: {exc}\n\n{traceback.format_exc()}")
            )
        else:
            work_queue.put(("ok", (text, speakers)))

    def _poll_analyze(self, work_queue: queue.Queue[tuple[str, object]]) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            kind, payload = work_queue.get_nowait()
        except queue.Empty:
            self.after(50, self._poll_analyze, work_queue)
            return
        self._analyzing = False
        self.analyze_button.state(["!disabled"])
        self.browse_button.state(["!disabled"])
        if kind == "ok" and isinstance(payload, tuple):
            self._text, self._speakers = payload  # type: ignore[assignment]
            self._refresh_speaker_tree()
            self._status_var.set(
                f"分析完成：{len(self._speakers)} 条对话，"
                f"{len(self._speaker_iid_to_name)} 位说话人。"
            )
        else:
            self._clear_analysis()
            self._status_var.set("分析失败")
            messagebox.showerror("分析失败", str(payload), parent=self)

    def _refresh_speaker_tree(self) -> None:
        self.speaker_tree.delete(*self.speaker_tree.get_children())
        self._speaker_iid_to_name.clear()
        alias_map = resolve_alias_map(self._groups)
        for summary in summarize_speakers(self._speakers):
            name = summary["speaker"]
            rules = summary["rules"]
            main_rule = max(rules, key=rules.get) if rules else ""
            iid = self.speaker_tree.insert(
                "",
                "end",
                values=(name, summary["count"], alias_map.get(name, ""), main_rule),
            )
            self._speaker_iid_to_name[iid] = name

    def _on_speaker_select(self, _event: tk.Event | None = None) -> None:
        self.occ_tree.delete(*self.occ_tree.get_children())
        self._occ_iid_to_index.clear()
        self._set_preview("")
        selection = self.speaker_tree.selection()
        if not selection or not self._text:
            return
        name = self._speaker_iid_to_name.get(selection[0])
        if not name:
            return
        occurrences = occurrences_for(self._text, self._speakers, name)
        for index, item in enumerate(occurrences):
            snippet = (item["previous"][-18:] + "｜" + item["next"][:18]).strip("｜")
            iid = self.occ_tree.insert(
                "",
                "end",
                values=(item["line"], item["content"][:32], snippet),
            )
            self._occ_iid_to_index[iid] = index
        self._status_var.set(f"「{name}」共 {len(occurrences)} 处出现。")

    def _on_occurrence_select(self, _event: tk.Event | None = None) -> None:
        selection = self.occ_tree.selection()
        if not selection:
            return
        speaker_selection = self.speaker_tree.selection()
        if not speaker_selection:
            return
        name = self._speaker_iid_to_name.get(speaker_selection[0])
        index = self._occ_iid_to_index.get(selection[0])
        if not name or index is None:
            return
        occurrences = occurrences_for(self._text, self._speakers, name)
        if not (0 <= index < len(occurrences)):
            return
        item = occurrences[index]
        original = item.get("original_speaker")
        header = f"行 {item['line']} · 说话人：{name}"
        if original:
            header += f"（原 {original}）"
        self._set_preview(
            f"{header}\n前：{item['previous']}\n「{item['content']}」\n后：{item['next']}"
        )

    def _set_preview(self, text: str) -> None:
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        if text:
            self.preview.insert("1.0", text)
        self.preview.configure(state="disabled")

    # ---------- 分组编辑与配置读写 ----------

    def _refresh_group_tree(self) -> None:
        self.group_tree.delete(*self.group_tree.get_children())
        self._group_iid_to_canonical.clear()
        for group in self._groups:
            canonical = group["canonical"]
            iid = self.group_tree.insert(
                "", "end", values=(canonical, "、".join(group.get("aliases", [])))
            )
            self._group_iid_to_canonical[iid] = canonical
        self._refresh_speaker_tree()

    def _on_group_select(self, _event: tk.Event | None = None) -> None:
        selection = self.group_tree.selection()
        if not selection:
            return
        canonical = self._group_iid_to_canonical.get(selection[0])
        if canonical:
            self._canonical_var.set(canonical)

    def _add_or_update_group(self) -> None:
        selected = [
            self._speaker_iid_to_name[iid]
            for iid in self.speaker_tree.selection()
            if iid in self._speaker_iid_to_name
        ]
        canonical = self._canonical_var.get().strip()
        if not canonical:
            messagebox.showwarning("缺少输出人物名", "请填写归并后的输出人物名。", parent=self)
            return
        aliases = [name for name in selected if name != canonical and name != "[未知]"]
        if not aliases:
            messagebox.showwarning(
                "未选择别名",
                "请先在左侧勾选要归并的说话人（且至少有一个不同于输出人物名）。",
                parent=self,
            )
            return
        groups = [dict(g, aliases=list(g["aliases"])) for g in self._groups]
        target = next((g for g in groups if g["canonical"] == canonical), None)
        if target is None:
            groups.append({"canonical": canonical, "aliases": aliases})
        else:
            for name in aliases:
                if name not in target["aliases"]:
                    target["aliases"].append(name)
        try:
            self._groups = normalize_groups(groups)
        except AliasError as exc:
            messagebox.showerror("归并配置无效", str(exc), parent=self)
            return
        self._dirty = True
        self._refresh_group_tree()
        self._status_var.set("● 归并分组已修改，请点击「保存配置」写入文件。")

    def _selected_canonical(self) -> str | None:
        selection = self.group_tree.selection()
        if not selection:
            return None
        return self._group_iid_to_canonical.get(selection[0])

    def _delete_group(self) -> None:
        canonical = self._selected_canonical()
        if canonical is None:
            messagebox.showwarning("未选择分组", "请先在右侧选择要删除的分组。", parent=self)
            return
        groups = [g for g in self._groups if g["canonical"] != canonical]
        try:
            self._groups = normalize_groups(groups)
        except AliasError as exc:
            messagebox.showerror("归并配置无效", str(exc), parent=self)
            return
        self._dirty = True
        self._canonical_var.set("")
        self._refresh_group_tree()
        self._status_var.set("● 已删除分组，请点击「保存配置」。")

    def _save_config(self) -> None:
        try:
            self._groups = save_alias_groups(self._groups)
        except (OSError, ValueError) as exc:
            messagebox.showerror("保存失败", str(exc), parent=self)
            return
        self._dirty = False
        self._refresh_group_tree()
        self._status_var.set("已保存归并配置，重新运行或分析即可看到归并后的输出名。")

    def _reload_config(self) -> None:
        try:
            self._groups = load_alias_groups()
        except (OSError, ValueError) as exc:
            messagebox.showerror("加载失败", str(exc), parent=self)
            return
        self._dirty = False
        self._canonical_var.set("")
        self._refresh_group_tree()
        self._status_var.set("已重新加载归并配置。")

    def _import_config(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="导入说话人归并配置",
            filetypes=[("YAML 配置", "*.yaml", "*.yml"), ("所有文件", "*.*")],
        )
        if not path:
            return
        answer = messagebox.askyesnocancel(
            "导入方式",
            "是否覆盖当前归并配置？\n\n「是」= 覆盖，「否」= 与现有配置合并，「取消」= 不导入。",
            parent=self,
        )
        if answer is None:
            return
        try:
            self._groups = import_alias_groups(path, replace=bool(answer))
        except (OSError, ValueError) as exc:
            messagebox.showerror("导入失败", str(exc), parent=self)
            return
        self._dirty = False
        self._refresh_group_tree()
        self._status_var.set(f"已导入归并配置：{path}")

    def _export_config(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self,
            title="导出说话人归并配置",
            defaultextension=".yaml",
            filetypes=[("YAML 配置", "*.yaml", "*.yml"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            export_alias_groups(path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("导出失败", str(exc), parent=self)
            return
        self._status_var.set(f"已导出归并配置：{path}")


def build(parent: tk.Misc, state: AppState | None = None) -> ttk.Frame:
    return SpeakerAliasPage(parent, state)
