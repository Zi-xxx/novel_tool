"""高级模式页：格式体检、规则草稿与推荐采用、冲突提示和按方案运行。"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from core.io import write_text
from ui.pages.rule_detail import RuleDetailDialog
from ui.services.advanced_mode import (
    FormatAnalysis,
    NovelDiagnosis,
    RecommendationState,
    RuleDraftItem,
    RuleRecommendation,
    StaticConflict,
    StrategyDraftItem,
    StrategyEvaluation,
    default_draft_items,
    default_strategy_items,
    diagnose_novel,
    recommendation_states,
    render_analysis_text,
    run_advanced_result,
    validate_draft,
)
from ui.services.app_state import AppState
from ui.services.output_formats import get_default_output_format
from ui.services.paths import project_root, rules_config_path
from ui.services.rule_catalog import rule_info
from ui.services.rule_docs import load_rule_doc
from ui.services.runner import PipelineResult
from ui.services.strategy_catalog import speaker_strategy_info
from ui.widgets import ScrollableFrame

TITLE = "高级模式"


class AdvancedModePage(ttk.Frame):
    def __init__(self, parent: tk.Misc, state: AppState | None = None) -> None:
        super().__init__(parent, padding=10)
        self.state = state
        self._items: list[RuleDraftItem] = default_draft_items()
        self._strategies: list[StrategyDraftItem] = default_strategy_items()
        self._rule_rows: list[ttk.Frame] = []
        self._rule_vars: list[tk.BooleanVar] = []
        self._rule_checkbuttons: list[ttk.Checkbutton] = []
        self._strategy_rows: list[ttk.Frame] = []
        self._strategy_vars: list[tk.BooleanVar] = []
        self._strategy_checkbuttons: list[ttk.Checkbutton] = []
        self._row_widget_groups: list[list[tk.Widget]] = []
        self._recommendation_buttons: list[tuple[ttk.Button, bool]] = []
        self._diagnosis: NovelDiagnosis | None = None
        self._analysis: FormatAnalysis | None = None
        self._analysis_error = ""
        self._static_conflicts: list[StaticConflict] = []
        self._running = False
        self._last_result: PipelineResult | None = None
        self._queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._detail_dialog: RuleDetailDialog | None = None

        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        top = ttk.Frame(self)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="待处理小说：").grid(row=0, column=0, sticky="w")
        self.path_var = tk.StringVar(value=state.current_novel if state else "")
        self.path_entry = ttk.Entry(top, textvariable=self.path_var)
        self.path_entry.grid(row=0, column=1, sticky="ew", padx=(4, 6))
        self.browse_button = ttk.Button(top, text="选择文件…", command=self._browse)
        self.browse_button.grid(row=0, column=2)
        self.analyze_button = ttk.Button(top, text="分析文件", command=self._analyze)
        self.analyze_button.grid(row=0, column=3, padx=(6, 0))

        output_format = get_default_output_format()
        info = ttk.Frame(self)
        info.grid(row=1, column=0, sticky="ew", pady=(6, 8))
        info.columnconfigure(0, weight=1)
        self.analysis_summary_var = tk.StringVar(
            value="尚未分析：选择小说后点击「分析文件」，查看格式特点、推荐规则和冲突提示。"
        )
        ttk.Label(
            info,
            textvariable=self.analysis_summary_var,
            foreground="#555555",
            wraplength=840,
            justify="left",
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            info,
            text=(
                f"输出格式：{output_format.title}（当前仅支持）   ·   "
                "本页方案只用于本次运行，不写回 rules.yaml，也不影响「一键处理」"
            ),
            foreground="#555555",
            wraplength=840,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        # 使用经典 PanedWindow 并关闭 opaqueresize：拖动分割线时只画预览线，
        # 松开鼠标后才重新布局子控件，避免每次鼠标移动都重排文本与规则列表。
        paned = self._make_paned(self, orient="vertical")
        paned.grid(row=2, column=0, sticky="nsew")

        upper = self._make_paned(paned, orient="horizontal")
        paned.add(upper, stretch="always", minsize=160, height=390)

        left = ttk.LabelFrame(upper, text="格式体检 / 推荐 / 冲突提示", padding=6)
        upper.add(left, stretch="always", minsize=260, width=690)
        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)

        self.analysis_box = scrolledtext.ScrolledText(
            left,
            wrap="char",
            height=14,
            state="disabled",
            font=("Microsoft YaHei UI", 10),
        )
        self.analysis_box.grid(row=0, column=0, sticky="nsew")
        self.recommendation_frame = ttk.Frame(left)
        self.recommendation_frame.grid(row=1, column=0, sticky="ew", pady=(6, 0))

        right = ttk.LabelFrame(
            upper, text="规则链（本次草稿，初始按默认情况勾选）", padding=6
        )
        upper.add(right, stretch="always", minsize=280, width=430)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)
        self.rules_scroll = ScrollableFrame(right)
        self.rules_scroll.grid(row=0, column=0, sticky="nsew")
        scroll_content = self.rules_scroll.inner
        scroll_content.columnconfigure(0, weight=1)
        self._rules_container = ttk.Frame(scroll_content)
        self._rules_container.grid(row=0, column=0, sticky="ew")
        self._rules_container.columnconfigure(0, weight=1)
        self._strategies_container = ttk.Frame(scroll_content)
        self._strategies_container.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        self._strategies_container.columnconfigure(0, weight=1)
        self._rebuild_rule_rows()
        self._rebuild_strategy_rows()

        lower = ttk.LabelFrame(paned, text="按当前方案运行与结果", padding=6)
        paned.add(lower, stretch="always", minsize=140, height=270)
        lower.columnconfigure(0, weight=1)
        lower.rowconfigure(1, weight=1)

        bar = ttk.Frame(lower)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        bar.columnconfigure(2, weight=1)
        self.run_button = ttk.Button(
            bar, text="按当前方案运行", width=16, command=self._start_run
        )
        self.run_button.grid(row=0, column=0)
        self.save_button = ttk.Button(
            bar, text="保存输出…", command=self._save_output, state="disabled"
        )
        self.save_button.grid(row=0, column=1, padx=(6, 0))
        self.status_var = tk.StringVar(
            value="先分析文件并按需调整规则，再点击「按当前方案运行」；结果可另存为 txt"
        )
        ttk.Label(bar, textvariable=self.status_var, foreground="#555555").grid(
            row=0, column=2, sticky="w", padx=(8, 0)
        )

        self.output = scrolledtext.ScrolledText(
            lower,
            wrap="char",
            height=10,
            state="disabled",
            font=("Microsoft YaHei UI", 10),
        )
        self.output.grid(row=1, column=0, sticky="nsew")

        self.path_var.trace_add("write", self._on_path_var_changed)
        self._refresh_draft_state()
        if state is not None:
            state.subscribe(self._on_novel_changed)

    @staticmethod
    def _make_paned(parent: tk.Misc, *, orient: str) -> tk.PanedWindow:
        return tk.PanedWindow(
            parent,
            orient=orient,
            opaqueresize=False,
            bd=0,
            sashwidth=5,
            sashrelief="raised",
            showhandle=False,
        )

    def _on_path_var_changed(self, *_args: object) -> None:
        if hasattr(self, "run_button"):
            self._update_run_controls()

    # ------------------------------------------------------------------ 规则草稿
    def _rebuild_rule_rows(self) -> None:
        for child in self._rules_container.winfo_children():
            child.destroy()
        self._rule_rows = []
        self._rule_vars = []
        self._rule_checkbuttons = []
        self._row_widget_groups = []

        for index, item in enumerate(self._items):
            row = ttk.Frame(self._rules_container)
            row.grid(row=index, column=0, sticky="ew", pady=3)
            row.columnconfigure(1, weight=1)

            var = tk.BooleanVar(value=item.enabled)
            info = rule_info(item.entry)
            check_text = f"{item.title}（{info.rule_id}）" if info else item.title
            if item.required:
                check_text += " [必需]"
            check = ttk.Checkbutton(
                row,
                text=check_text,
                variable=var,
                command=lambda i=index: self._on_toggle_rule(i),
            )
            check.grid(row=0, column=0, sticky="nw")
            if item.required:
                check.state(["disabled"])

            text_frame = ttk.Frame(row)
            text_frame.grid(row=0, column=1, sticky="ew", padx=(4, 4))
            text_frame.columnconfigure(0, weight=1)
            stage = info.stage if info else "未分组"
            ttk.Label(
                text_frame,
                text=f"{stage}  ·  {item.entry}",
                foreground="#777777",
            ).grid(row=0, column=0, sticky="w")
            ttk.Label(
                text_frame,
                text=item.summary,
                foreground="#333333",
                wraplength=360,
                justify="left",
            ).grid(row=1, column=0, sticky="w", pady=(1, 0))

            buttons = ttk.Frame(row)
            buttons.grid(row=0, column=2, sticky="ne")
            up_button = ttk.Button(
                buttons,
                text="↑",
                width=3,
                command=lambda i=index: self._move_rule(i, -1),
            )
            up_button.grid(row=0, column=0)
            down_button = ttk.Button(
                buttons,
                text="↓",
                width=3,
                command=lambda i=index: self._move_rule(i, 1),
            )
            down_button.grid(row=0, column=1)
            detail_button = ttk.Button(
                buttons,
                text="查看说明",
                command=lambda i=index: self._show_rule_detail(i),
            )
            detail_button.grid(row=0, column=2, padx=(4, 0))
            if index == 0:
                up_button.state(["disabled"])
            if index == len(self._items) - 1:
                down_button.state(["disabled"])

            self._rule_rows.append(row)
            self._rule_vars.append(var)
            self._rule_checkbuttons.append(check)
            self._row_widget_groups.append(
                [check, up_button, down_button, detail_button]
            )

    def _on_toggle_rule(self, index: int) -> None:
        if not (0 <= index < len(self._items)):
            return
        item = self._items[index]
        if item.required:
            self._rule_vars[index].set(True)
            return
        item.enabled = bool(self._rule_vars[index].get())
        self._refresh_draft_state()

    # ------------------------------------------------------------------ 细化策略草稿
    def _evaluation_for(self, key: str) -> StrategyEvaluation | None:
        if self._diagnosis is None:
            return None
        for result in self._diagnosis.strategy_evaluations:
            if result.strategy_id == key:
                return result
        return None

    def _strategy_stat_text(self, key: str) -> str:
        if self._diagnosis is None:
            return "分析文件后显示本小说试算结果。"
        if self._diagnosis.strategy_error:
            return f"试算失败：{self._diagnosis.strategy_error}"
        result = self._evaluation_for(key)
        if result is None:
            return "未取得该策略的试算结果。"
        if result.error:
            return f"试算失败：{result.error}"
        if result.hits <= 0:
            return "本小说单独开启未命中。"
        text = f"本小说单独开启可补 {result.hits} 句。"
        if result.examples:
            first = result.examples[0]
            content = " ".join(first.content.split())
            if len(content) > 18:
                content = content[:17] + "…"
            text += f"示例：“{content}”（{first.before} → {first.after}）"
        return text

    def _rebuild_strategy_rows(self) -> None:
        if not hasattr(self, "_strategies_container"):
            return
        for child in self._strategies_container.winfo_children():
            child.destroy()
        self._strategy_rows = []
        self._strategy_vars = []
        self._strategy_checkbuttons = []
        ttk.Label(
            self._strategies_container,
            text="说话人归属细化策略（默认关闭，只接管原本为 [未知] 的对白）",
            foreground="#333333",
        ).grid(row=0, column=0, sticky="w", pady=(0, 4))
        for offset, item in enumerate(self._strategies):
            row_index = offset + 1
            row = ttk.Frame(self._strategies_container)
            row.grid(row=row_index, column=0, sticky="ew", pady=4)
            row.columnconfigure(1, weight=1)

            var = tk.BooleanVar(value=item.enabled)
            check = ttk.Checkbutton(
                row,
                text=item.title,
                variable=var,
                command=lambda i=offset: self._on_toggle_strategy(i),
            )
            check.grid(row=0, column=0, sticky="nw")

            text_frame = ttk.Frame(row)
            text_frame.grid(row=0, column=1, sticky="ew", padx=(4, 0))
            text_frame.columnconfigure(0, weight=1)
            info = speaker_strategy_info(item.key)
            label_text = item.label if item.label else "细化策略"
            if info is not None:
                label_text = f"{info.tier} · {info.risk} · 只接管 [未知]"
            ttk.Label(
                text_frame,
                text=label_text,
                foreground="#777777",
            ).grid(row=0, column=0, sticky="w")
            ttk.Label(
                text_frame,
                text=item.summary,
                foreground="#333333",
                wraplength=340,
                justify="left",
            ).grid(row=1, column=0, sticky="w", pady=(1, 0))
            ttk.Label(
                text_frame,
                text=self._strategy_stat_text(item.key),
                foreground="#555555",
                wraplength=340,
                justify="left",
            ).grid(row=2, column=0, sticky="w", pady=(1, 0))
            if item.detail:
                ttk.Label(
                    text_frame,
                    text=item.detail,
                    foreground="#777777",
                    wraplength=340,
                    justify="left",
                ).grid(row=3, column=0, sticky="w", pady=(1, 0))

            self._strategy_rows.append(row)
            self._strategy_vars.append(var)
            self._strategy_checkbuttons.append(check)

    def _on_toggle_strategy(self, index: int) -> None:
        if not (0 <= index < len(self._strategies)):
            return
        self._strategies[index].enabled = bool(self._strategy_vars[index].get())
        self._refresh_draft_state()

    def _apply_strategy(self, key: str) -> None:
        changed = False
        for item in self._strategies:
            if item.key == key and not item.enabled:
                item.enabled = True
                changed = True
                break
        if changed:
            self._rebuild_strategy_rows()
            self._refresh_draft_state()

    def _move_rule(self, index: int, delta: int) -> None:
        target = index + delta
        if not (0 <= index < len(self._items) and 0 <= target < len(self._items)):
            return
        self._items[index], self._items[target] = (
            self._items[target],
            self._items[index],
        )
        self._rebuild_rule_rows()
        self._refresh_draft_state()

    def _show_rule_detail(self, index: int) -> None:
        if not (0 <= index < len(self._items)):
            return
        item = self._items[index]
        try:
            doc = load_rule_doc(item.entry, rules_config_path())
        except Exception as exc:
            messagebox.showerror(
                "无法读取规则说明", f"{type(exc).__name__}: {exc}", parent=self
            )
            return
        if self._detail_dialog is not None:
            try:
                self._detail_dialog.destroy()
            except tk.TclError:
                pass
        dialog = RuleDetailDialog(
            self,
            doc,
            position=index + 1,
            total=len(self._items),
            enabled=item.enabled,
        )
        self._detail_dialog = dialog

    # ------------------------------------------------------------------ 分析与推荐
    def _on_novel_changed(self, path: str) -> None:
        self.path_var.set(path)
        self._diagnosis = None
        self._analysis = None
        self._analysis_error = ""
        self.analysis_summary_var.set(
            "当前小说已切换，点击「分析文件」重新体检并查看推荐。"
        )
        self._rebuild_strategy_rows()
        self._refresh_draft_state()

    def _browse(self) -> None:
        initial = project_root() / "test_samples"
        if not initial.is_dir():
            initial = project_root()
        chosen = filedialog.askopenfilename(
            parent=self,
            title="选择待处理小说",
            initialdir=str(initial),
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
        )
        if not chosen:
            return
        if self.state is not None:
            self.state.set_novel(chosen)
        else:
            self.path_var.set(chosen)
        self._analyze()

    def _analyze(self) -> bool:
        path_text = self.path_var.get().strip()
        if not path_text:
            messagebox.showwarning(
                "缺少输入文件", "请先选择要分析的小说 txt 文件。", parent=self
            )
            return False
        if not Path(path_text).is_file():
            messagebox.showwarning(
                "找不到文件", f"文件不存在：{path_text}", parent=self
            )
            return False
        try:
            diagnosis = diagnose_novel(path_text, config_path=rules_config_path())
        except Exception as exc:
            self._diagnosis = None
            self._analysis = None
            self._analysis_error = f"分析失败：{type(exc).__name__}: {exc}"
            self.analysis_summary_var.set(self._analysis_error)
            self._rebuild_strategy_rows()
            self._refresh_draft_state()
            return False
        self._diagnosis = diagnosis
        self._analysis = diagnosis.analysis
        self._analysis_error = ""
        summary = (
            f"分析完成：{diagnosis.text_length} 字符，"
            f"{diagnosis.analysis.quote_total} 个引号片段，"
            f"{diagnosis.analysis.line_count} 行"
        )
        self.analysis_summary_var.set(summary)
        self._rebuild_strategy_rows()
        self._refresh_draft_state()
        return True

    def _clear_frame(self, frame: ttk.Frame) -> None:
        for child in frame.winfo_children():
            child.destroy()

    def _refresh_recommendation_buttons(self) -> None:
        self._clear_frame(self.recommendation_frame)
        self._recommendation_buttons = []
        self._row_widget_groups = [
            group
            for group in self._row_widget_groups
            if all(widget.winfo_exists() for widget in group)
        ]
        if self._analysis is None:
            ttk.Label(
                self.recommendation_frame,
                text="推荐项会在分析文件后显示；点击“采用”才会改动本次草稿的勾选。",
                foreground="#777777",
            ).pack(anchor="w")
            return
        states = recommendation_states(self._analysis, self._items)
        if states:
            ttk.Label(
                self.recommendation_frame,
                text="推荐项（点击“采用”才修改本次勾选）",
                foreground="#333333",
            ).pack(anchor="w")
            for state in states:
                self._make_recommendation_row(state)
        else:
            ttk.Label(
                self.recommendation_frame,
                text="当前文件没有需要额外推荐的规则调整。",
                foreground="#777777",
            ).pack(anchor="w")
        self._make_strategy_recommendation_rows()
        for hint in self._analysis.special_hints:
            button = ttk.Button(
                self.recommendation_frame,
                text=f"去特殊格式处理：{hint.title}",
                command=self._goto_special_format,
            )
            button.pack(anchor="w", pady=2)
            self._recommendation_buttons.append((button, False))

    def _make_recommendation_row(self, state: RecommendationState) -> None:
        row = ttk.Frame(self.recommendation_frame)
        row.pack(fill="x", pady=1)
        recommendation = state.recommendation
        button = ttk.Button(
            row,
            text=state.button_text,
            command=lambda rec=recommendation: self._apply_recommendation(rec),
        )
        button.pack(side="left")
        ttk.Label(
            row,
            text=recommendation.title,
            foreground="#555555",
        ).pack(side="left", padx=(6, 0))
        self._recommendation_buttons.append((button, state.adopted))

    def _make_strategy_recommendation_rows(self) -> None:
        if self._diagnosis is None:
            return
        if self._diagnosis.strategy_error:
            return
        beneficial = [
            result
            for result in self._diagnosis.strategy_evaluations
            if not result.error and result.hits > 0
        ]
        if not beneficial:
            return
        ttk.Label(
            self.recommendation_frame,
            text="细化策略建议（点击“采用策略”才会启用本次策略）",
            foreground="#333333",
        ).pack(anchor="w", pady=(6, 0))
        state_by_key = {item.key: item for item in self._strategies}
        for result in beneficial:
            strategy = state_by_key.get(result.strategy_id)
            adopted = bool(strategy and strategy.enabled)
            row = ttk.Frame(self.recommendation_frame)
            row.pack(fill="x", pady=1)
            if adopted:
                button_text = f"已采用策略：{result.title}"
            else:
                button_text = f"采用策略：{result.title}（可补 {result.hits} 句）"
            button = ttk.Button(
                row,
                text=button_text,
                command=lambda key=result.strategy_id: self._apply_strategy(key),
            )
            button.pack(side="left")
            ttk.Label(
                row,
                text=f"{result.tier} · {result.risk}",
                foreground="#555555",
            ).pack(side="left", padx=(6, 0))
            self._recommendation_buttons.append((button, adopted))

    def _apply_recommendation(self, recommendation: RuleRecommendation) -> None:
        if recommendation.action != "enable_rule":
            return
        changed = False
        for item in self._items:
            if item.entry == recommendation.target and not item.enabled:
                item.enabled = True
                changed = True
                break
        if changed:
            self._rebuild_rule_rows()
            self._refresh_draft_state()

    def _goto_special_format(self) -> None:
        widget: tk.Misc | None = self
        notebook: ttk.Notebook | None = None
        while widget is not None:
            if isinstance(widget, ttk.Notebook):
                notebook = widget
                break
            widget = getattr(widget, "master", None)
        if notebook is None:
            return
        for tab in notebook.tabs():
            if notebook.tab(tab, "text") == "特殊格式处理":
                notebook.select(tab)
                return

    # ------------------------------------------------------------------ 面板刷新
    def _set_analysis_box_text(self, text: str) -> None:
        self.analysis_box.configure(state="normal")
        self.analysis_box.delete("1.0", "end")
        self.analysis_box.insert("1.0", text)
        self.analysis_box.tag_configure("static_conflict", foreground="#b00020")
        self.analysis_box.tag_configure("text_conflict", foreground="#b36b00")
        static_start = self.analysis_box.search("【静态冲突", "1.0", "end")
        conflict_start = self.analysis_box.search("【文本级判定冲突", "1.0", "end")
        if static_start and conflict_start and self._static_conflicts:
            self.analysis_box.tag_add("static_conflict", static_start, conflict_start)
        if (
            conflict_start
            and self._diagnosis is not None
            and self._diagnosis.conflicts is not None
            and self._diagnosis.conflicts.has_conflicts
        ):
            self.analysis_box.tag_add("text_conflict", conflict_start, "end-1c")
        self.analysis_box.configure(state="disabled")

    def _refresh_draft_state(self) -> None:
        self._static_conflicts = validate_draft(self._items, self._strategies)
        text = render_analysis_text(
            self._diagnosis,
            self._analysis,
            self._items,
            self._static_conflicts,
            strategies=self._strategies,
            error=self._analysis_error,
        )
        self._set_analysis_box_text(text)
        self._refresh_recommendation_buttons()
        self._update_run_controls()

    def _update_run_controls(self) -> None:
        can_run = (
            not self._running
            and bool(self.path_var.get().strip())
            and not self._static_conflicts
        )
        if can_run:
            self.run_button.state(["!disabled"])
        else:
            self.run_button.state(["disabled"])
        if self._running:
            self.browse_button.state(["disabled"])
            self.analyze_button.state(["disabled"])
        else:
            self.browse_button.state(["!disabled"])
            self.analyze_button.state(["!disabled"])
        for group in self._row_widget_groups:
            for widget in group:
                if self._running:
                    widget.state(["disabled"])
                elif (
                    isinstance(widget, ttk.Checkbutton)
                    and widget in self._rule_checkbuttons
                    and self._items[self._rule_checkbuttons.index(widget)].required
                ):
                    widget.state(["disabled"])
                else:
                    widget.state(["!disabled"])
        for button, adopted in self._recommendation_buttons:
            try:
                if self._running or adopted:
                    button.state(["disabled"])
                else:
                    button.state(["!disabled"])
            except tk.TclError:
                continue
        for check in self._strategy_checkbuttons:
            try:
                if self._running:
                    check.state(["disabled"])
                else:
                    check.state(["!disabled"])
            except tk.TclError:
                continue
        # 首尾上下移动按钮重新按位置禁用
        for index, row in enumerate(self._rule_rows):
            action_button = row.winfo_children()[-1]
            if not isinstance(action_button, ttk.Frame):
                continue
            children = action_button.winfo_children()
            if len(children) >= 2 and not self._running:
                if index == 0:
                    children[0].state(["disabled"])
                else:
                    children[0].state(["!disabled"])
                if index == len(self._rule_rows) - 1:
                    children[1].state(["disabled"])
                else:
                    children[1].state(["!disabled"])
        if self._running or self._last_result is None:
            self.save_button.state(["disabled"])
        else:
            self.save_button.state(["!disabled"])

    # ------------------------------------------------------------------ 运行与保存
    def _set_output(self, text: str) -> None:
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("1.0", text)
        self.output.configure(state="disabled")

    def _set_running(self, running: bool) -> None:
        self._running = running
        self._update_run_controls()

    def _start_run(self) -> None:
        if self._running:
            return
        input_path = self.path_var.get().strip()
        if not input_path:
            messagebox.showwarning(
                "缺少输入文件", "请先选择要处理的小说 txt 文件。", parent=self
            )
            return
        conflicts = validate_draft(self._items, self._strategies)
        if conflicts:
            messagebox.showwarning(
                "方案存在冲突",
                "\n".join(conflict.message for conflict in conflicts),
                parent=self,
            )
            self.status_var.set("方案存在静态冲突，请先按提示修正")
            self._refresh_draft_state()
            return
        self._last_result = None
        self.save_button.state(["disabled"])
        self._set_running(True)
        self.status_var.set("按当前方案运行中，请稍候…")
        self._set_output("运行中…\n")

        items_snapshot = [
            RuleDraftItem(entry=item.entry, enabled=item.enabled)
            for item in self._items
        ]
        strategies_snapshot = [
            StrategyDraftItem(key=item.key, enabled=item.enabled)
            for item in self._strategies
        ]
        work_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._queue = work_queue
        worker = threading.Thread(
            target=self._worker,
            args=(input_path, items_snapshot, strategies_snapshot, work_queue),
            daemon=True,
        )
        worker.start()
        self.after(50, self._poll, work_queue)

    def _worker(
        self,
        input_path: str,
        items: list[RuleDraftItem],
        strategies: list[StrategyDraftItem],
        work_queue: queue.Queue[tuple[str, object]],
    ) -> None:
        try:
            result = run_advanced_result(
                input_path,
                items,
                strategies=strategies,
                config_path=rules_config_path(),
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
            self.status_var.set("运行完成，可点击“保存输出…”另存结果（本方案未写回配置）")
        else:
            self._last_result = None
            self._set_output(str(payload))
            self.save_button.state(["disabled"])
            self.status_var.set("运行失败")

    def _save_output(self) -> Path | None:
        result = self._last_result
        if result is None:
            messagebox.showwarning(
                "没有可保存的结果", "请先按当前方案成功运行一次，再保存输出。", parent=self
            )
            return None
        input_text = self.path_var.get().strip()
        source = Path(input_text) if input_text else Path("output.txt")
        initial_dir = (
            source.parent if input_text and source.parent.is_dir() else project_root()
        )
        initial_name = f"{source.stem or 'output'}_advanced_output.txt"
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
    return AdvancedModePage(parent, state)
