"""Tkinter 页面冒烟与交互测试；无 tkinter / 无显示环境自动跳过。"""

from __future__ import annotations

import gc
import shutil
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

try:
    import tkinter as tk
    from tkinter import ttk
except Exception:  # pragma: no cover - 取决于运行环境
    tk = None  # type: ignore[assignment]
    ttk = None  # type: ignore[assignment]

from ui.services.paths import project_root
from ui.services.runner import run_pipeline_result

# 运行报告类断言统一使用这篇逐行排版的合成样例（syn_01，UTF-8/LF），
# 不要用 glob 取“第一个 .txt”：目录里文件顺序变化会让断言指向别的样例。
NORMAL_SAMPLE = project_root() / "test_samples" / "syn_01_standard_corner.txt"


@unittest.skipIf(tk is None, "当前 Python 未安装 tkinter")
class TkPageTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:  # 无显示环境
            self.skipTest(f"无法创建 Tk 窗口: {exc}")
        self.root.withdraw()

    def tearDown(self) -> None:
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        # 在主线程回收 Tk 控件/变量的引用环，避免后台线程触发 GC 时析构 Tk 对象
        gc.collect()

    def _wait_scan(self, page) -> None:
        deadline = time.time() + 5
        while page._scanning and time.time() < deadline:
            self.root.update()
            time.sleep(0.02)
        self.root.update()
        self.assertFalse(page._scanning)

    def test_populate_notebook_and_error_isolation(self) -> None:
        from ui.app import populate_notebook
        from ui.pages import PAGE_LIST

        notebook = ttk.Notebook(self.root)
        populate_notebook(notebook)
        self.root.update()
        self.assertEqual(len(PAGE_LIST), 7)
        self.assertEqual(
            [notebook.tab(tab, "text") for tab in notebook.tabs()],
            [
                "词表编辑",
                "人名候选",
                "引号候选",
                "说话人归并",
                "特殊格式处理",
                "一键处理",
                "高级模式",
            ],
        )

        dummy = types.ModuleType("dummy_empty_page")
        dummy.TITLE = "空页面"
        dummy.build = lambda parent: ttk.Frame(parent)  # type: ignore[attr-defined]
        sys.modules["dummy_empty_page"] = dummy
        try:
            nb2 = ttk.Notebook(self.root)
            populate_notebook(nb2, ["dummy_empty_page", "not.a.real.module"])
            self.root.update()
            self.assertEqual(
                [nb2.tab(tab, "text") for tab in nb2.tabs()],
                ["空页面", "⚠ module"],
            )
        finally:
            sys.modules.pop("dummy_empty_page", None)

    def test_shared_novel_state_across_pages(self) -> None:
        from ui.app import populate_notebook
        from ui.services.app_state import AppState

        notebook = ttk.Notebook(self.root)
        state = AppState()
        state.set_novel("book_a.txt")
        populate_notebook(notebook, state=state)
        self.root.update()
        by_title = {
            notebook.tab(tab, "text"): notebook.nametowidget(tab)
            for tab in notebook.tabs()
        }
        self.assertEqual(by_title["一键处理"].path_var.get(), "book_a.txt")
        self.assertEqual(by_title["高级模式"].path_var.get(), "book_a.txt")
        self.assertEqual(by_title["人名候选"]._file_var.get(), "book_a.txt")
        self.assertEqual(by_title["引号候选"]._file_var.get(), "book_a.txt")
        self.assertEqual(by_title["说话人归并"]._novel_var.get(), "book_a.txt")
        self.assertEqual(by_title["特殊格式处理"].path_var.get(), "book_a.txt")

        state.set_novel("book_b.txt")
        self.root.update()
        self.assertEqual(by_title["一键处理"].path_var.get(), "book_b.txt")
        self.assertEqual(by_title["高级模式"].path_var.get(), "book_b.txt")
        self.assertEqual(by_title["人名候选"]._file_var.get(), "book_b.txt")
        self.assertEqual(by_title["引号候选"]._file_var.get(), "book_b.txt")
        self.assertEqual(by_title["说话人归并"]._novel_var.get(), "book_b.txt")
        self.assertEqual(by_title["特殊格式处理"].path_var.get(), "book_b.txt")

    def test_name_candidates_page_scan_check_and_append(self) -> None:
        import ui.pages.name_candidates_page as page_module

        with tempfile.TemporaryDirectory() as raw:
            novel = Path(raw) / "novel.txt"
            novel.write_text(
                "苔丝点点头：「走吧。」\n李梦说：「一起去。」\n李梦笑了。\n",
                encoding="utf-8",
            )
            page = page_module.build(self.root)
            self.root.update()
            page._file_var.set(str(novel))
            page._min_count_var.set("1")
            page._limit_var.set("20")
            page._scan()
            self._wait_scan(page)
            self.assertGreater(len(page._row_to_name), 0)
            self.assertIn("苔丝", set(page._row_to_name.values()))

            page._select_all()
            self.assertEqual(page._checked, set(page._row_to_name.values()))
            page._clear_all()
            self.assertEqual(page._checked, set())

            page._select_all()
            with mock.patch.object(
                page_module, "append_to_characters", return_value=["苔丝", "李梦"]
            ) as append_mock, mock.patch.object(
                page_module.messagebox, "showinfo"
            ):
                page._append_selected()
                self.assertEqual(append_mock.call_count, 1)
                self.assertIn("苔丝", append_mock.call_args.args[0])
            # 追加后自动触发的刷新扫描在后台执行
            self._wait_scan(page)
            self.assertIn("扫描完成", page._status_var.get())

    def test_quote_candidates_page_scan_check_and_append(self) -> None:
        import ui.pages.quote_candidates_page as page_module

        with tempfile.TemporaryDirectory() as raw:
            novel = Path(raw) / "novel.txt"
            novel.write_text(
                "本文类似于「自由世界」系列。\n"
                "他低声道：「走吧。」\n",
                encoding="utf-8",
            )
            page = page_module.build(self.root)
            self.root.update()
            page._file_var.set(str(novel))
            page._scan()
            self._wait_scan(page)
            self.assertIn("自由世界", set(page._row_to_name.values()))
            self.assertIn("走吧。", set(page._row_to_name.values()))

            page._select_all()
            self.assertEqual(page._checked, set(page._row_to_name.values()))
            page._clear_all()
            self.assertEqual(page._checked, set())

            page._select_all()
            with mock.patch.object(
                page_module,
                "append_to_non_dialogue_quotes",
                return_value=["自由世界"],
            ) as append_mock, mock.patch.object(
                page_module.messagebox, "showinfo"
            ):
                page._append_selected()
                self.assertEqual(append_mock.call_count, 1)
                self.assertIn("自由世界", append_mock.call_args.args[0])
            # 追加后自动触发的刷新扫描在后台执行
            self._wait_scan(page)
            self.assertIn("扫描完成", page._status_var.get())

    def test_name_candidates_page_scan_is_async(self) -> None:
        import ui.pages.name_candidates_page as page_module

        page = page_module.NameCandidatesPage(self.root)
        self.root.update()
        page._file_var.set("slow.txt")

        def slow_scan(path, *, min_count=1, limit=None):
            time.sleep(0.15)
            return [
                {
                    "name": "苔丝",
                    "count": 2,
                    "sources": ["dialogue"],
                    "examples": ["苔丝说"],
                }
            ]

        with mock.patch.object(
            page_module, "scan_candidates_from_file", side_effect=slow_scan
        ) as scan_mock:
            page._scan()
            self.assertTrue(page._scanning)
            self.assertTrue(page.scan_button.instate(["disabled"]))
            self.assertEqual(page._status_var.get(), "扫描中，请稍候…")
            # 扫描期间重复点击不会启动第二个后台任务，主线程仍可处理事件
            page._scan()
            self.root.update()
            self.assertTrue(page._scanning)
            self._wait_scan(page)
            self.assertEqual(scan_mock.call_count, 1)
        self.assertTrue(page.scan_button.instate(["!disabled"]))
        self.assertEqual(set(page._row_to_name.values()), {"苔丝"})
        self.assertEqual(page._status_var.get(), "扫描完成：1 条候选。")
        page.destroy()

    def test_name_candidates_page_scan_failure_resets_state(self) -> None:
        import ui.pages.name_candidates_page as page_module

        page = page_module.NameCandidatesPage(self.root)
        self.root.update()
        page._file_var.set("missing.txt")
        with mock.patch.object(
            page_module, "scan_candidates_from_file", side_effect=OSError("文件不存在")
        ), mock.patch.object(page_module.messagebox, "showerror") as error_mock:
            page._scan()
            self._wait_scan(page)
        self.assertTrue(page.scan_button.instate(["!disabled"]))
        self.assertEqual(page._status_var.get(), "扫描失败")
        error_mock.assert_called_once()
        self.assertEqual(error_mock.call_args.args[0], "扫描失败")
        self.assertIn("文件不存在", error_mock.call_args.args[1])
        self.assertEqual(page._row_to_name, {})
        page.destroy()

    def test_quote_candidates_page_scan_is_async(self) -> None:
        import ui.pages.quote_candidates_page as page_module

        page = page_module.QuoteCandidatesPage(self.root)
        self.root.update()
        page._file_var.set("slow.txt")

        def slow_scan(path, *, min_count=1, limit=None):
            time.sleep(0.15)
            return [
                {
                    "name": "自由世界",
                    "count": 3,
                    "label": "special",
                    "labels": {"special": 3},
                    "rules": {"non_dialogue_pattern": 3},
                    "matched_rule": "non_dialogue_pattern",
                    "examples": [
                        {
                            "line": 1,
                            "before": "类似于",
                            "content": "自由世界",
                            "after": "系列",
                            "label": "special",
                            "matched_rule": "non_dialogue_pattern",
                        }
                    ],
                }
            ]

        with mock.patch.object(
            page_module, "scan_quote_candidates_from_file", side_effect=slow_scan
        ) as scan_mock:
            page._scan()
            self.assertTrue(page._scanning)
            self.assertTrue(page.scan_button.instate(["disabled"]))
            page._scan()
            self._wait_scan(page)
            self.assertEqual(scan_mock.call_count, 1)
        self.assertTrue(page.scan_button.instate(["!disabled"]))
        self.assertEqual(set(page._row_to_name.values()), {"自由世界"})
        self.assertEqual(page._status_var.get(), "扫描完成：1 条引号候选。")
        page.destroy()

    def test_quote_candidates_page_scan_failure_resets_state(self) -> None:
        import ui.pages.quote_candidates_page as page_module

        page = page_module.QuoteCandidatesPage(self.root)
        self.root.update()
        page._file_var.set("bad.txt")
        with mock.patch.object(
            page_module, "scan_quote_candidates_from_file", side_effect=ValueError("bad config")
        ), mock.patch.object(page_module.messagebox, "showerror") as error_mock:
            page._scan()
            self._wait_scan(page)
        self.assertTrue(page.scan_button.instate(["!disabled"]))
        self.assertEqual(page._status_var.get(), "扫描失败")
        error_mock.assert_called_once()
        self.assertEqual(error_mock.call_args.args[0], "扫描失败")
        self.assertIn("bad config", error_mock.call_args.args[1])
        page.destroy()

    def test_wordlist_editor_save_and_reopen_preserve_format(self) -> None:
        import ui.pages.wordlist_editor as page_module

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            wordlist = tmp / "words.txt"
            original = b"\xef\xbb\xbf\xe7\x94\xb2\r\n\xe4\xb9\x99\r\n"
            wordlist.write_bytes(original)
            editors_yaml = tmp / "editors.yaml"
            editors_yaml.write_text(
                "editors:\n"
                "  - id: words\n"
                "    title: 测试词表\n"
                f"    path: {wordlist.as_posix()}\n"
                "    type: line_list\n",
                encoding="utf-8",
            )
            old_path = page_module.editors_config_path
            page_module.editors_config_path = lambda: editors_yaml
            try:
                page = page_module.WordlistEditorPage(self.root)
                self.root.update()
                self.assertEqual(page._editor_kind, "line_list")
                self.assertIsNotNone(page._text_widget)
                self.assertEqual(page._text_widget.get("1.0", "end-1c"), "甲\n乙\n")

                page._text_widget.delete("1.0", "end")
                page._text_widget.insert("1.0", "甲\n乙\n丙\n")
                page._set_dirty(True)
                page._save()
                self.assertFalse(page._dirty)
                self.assertEqual(
                    wordlist.read_bytes(),
                    b"\xef\xbb\xbf\xe7\x94\xb2\r\n\xe4\xb9\x99\r\n\xe4\xb8\x99\r\n",
                )

                page.destroy()
                reopened = page_module.WordlistEditorPage(self.root)
                self.root.update()
                self.assertEqual(
                    reopened._text_widget.get("1.0", "end-1c"),
                    "甲\n乙\n丙\n",
                )
            finally:
                page_module.editors_config_path = old_path

    def test_advanced_mode_analyze_recommend_conflicts_and_run(self) -> None:
        import ui.pages.advanced_mode as page_module
        from ui.services.paths import config_dir

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            cfg_dir = tmp / "config"
            shutil.copytree(config_dir(), cfg_dir)
            rules_path = cfg_dir / "rules.yaml"
            novel = tmp / "sample.txt"
            novel.write_text(
                "“你好。”她说。\n: 行首冒号台词\n「好」他说。\n",
                encoding="utf-8",
            )
            old_path = page_module.rules_config_path
            page_module.rules_config_path = lambda: rules_path
            try:
                page = page_module.AdvancedModePage(self.root)
                self.root.update()
                self.assertEqual(len(page._items), 6)
                self.assertEqual(len(page._rule_rows), 6)
                self.assertEqual(len(page._strategies), 4)
                self.assertEqual(len(page._strategy_rows), 4)
                self.assertTrue(all(not item.enabled for item in page._strategies))
                self.assertEqual(page.analysis_box.cget("wrap"), "char")
                self.assertEqual(page.output.cget("wrap"), "char")
                from ui.widgets import SplitPane

                self.assertIsInstance(page._vertical_split, SplitPane)
                self.assertEqual(page._vertical_split.orient, "vertical")
                self.assertIsInstance(page._horizontal_split, SplitPane)
                self.assertEqual(page._horizontal_split.orient, "horizontal")
                self.assertEqual(
                    [item.title for item in page._items],
                    [
                        "引号标准化",
                        "省略号标准化",
                        "引号分类",
                        "说话人归属",
                        "说话人归并",
                        "Yovoice 格式输出",
                    ],
                )
                self.assertTrue(all(item.enabled for item in page._items))
                self.assertTrue(page._rule_checkbuttons[-1].instate(["disabled"]))
                self.assertTrue(page._rule_vars[-1].get())
                first_check = page._rule_checkbuttons[0]
                self.assertIn("引号标准化", first_check.cget("text"))
                self.assertIn("统一成同一种引号风格", page._items[0].summary)

                page.path_var.set(str(novel))
                self.assertTrue(page._analyze())
                self.root.update()
                box_text = page.analysis_box.get("1.0", "end")
                self.assertIn("【格式体检】", box_text)
                self.assertIn("行首冒号台词转引号", box_text)
                self.assertIn("混合引号风格", box_text)
                self.assertIn("【文本级判定冲突（保守提示）】", box_text)
                self.assertTrue(page.analysis_box.tag_ranges("text_conflict"))
                self.assertIsNotNone(page._diagnosis)
                self.assertIsNotNone(page._analysis)
                self.assertGreater(page._analysis.quote_total, 0)
                self.assertGreater(page._diagnosis.conflicts.conflict_total, 0)
                self.assertTrue(
                    any(
                        hint.tool_id == "colon-dialogue"
                        for hint in page._analysis.special_hints
                    )
                )

                # 关闭引号标准化后推荐变为可点击的“采用”，点击后恢复勾选。
                quote_norm_index = 0
                page._rule_vars[quote_norm_index].set(False)
                page._on_toggle_rule(quote_norm_index)
                self.assertFalse(page._items[quote_norm_index].enabled)
                adopt_button = next(
                    button
                    for button, _adopted in page._recommendation_buttons
                    if "采用：启用引号标准化" in button.cget("text")
                )
                adopt_button.invoke()
                self.root.update()
                self.assertTrue(page._items[quote_norm_index].enabled)
                self.assertTrue(page._rule_vars[quote_norm_index].get())

                # 关闭说话人归属触发静态硬冲突，运行按钮被禁用。
                speaker_index = next(
                    index
                    for index, item in enumerate(page._items)
                    if item.entry.endswith("SpeakerAttributionRule")
                )
                page._rule_vars[speaker_index].set(False)
                page._on_toggle_rule(speaker_index)
                self.root.update()
                self.assertTrue(page._static_conflicts)
                self.assertTrue(page.run_button.instate(["disabled"]))
                self.assertTrue(page.analysis_box.tag_ranges("static_conflict"))
                self.assertIn(
                    "YoVoice 故事模式需要「说话人归属」区分角色",
                    page.analysis_box.get("1.0", "end"),
                )
                page._rule_vars[speaker_index].set(True)
                page._on_toggle_rule(speaker_index)
                self.root.update()
                self.assertFalse(page._static_conflicts)

                # 把说话人归属移到引号分类之前触发顺序冲突；移回后恢复。
                speaker_index = next(
                    index
                    for index, item in enumerate(page._items)
                    if item.entry.endswith("SpeakerAttributionRule")
                )
                page._move_rule(speaker_index, -1)
                self.root.update()
                self.assertTrue(
                    any(
                        conflict.code == "classify_before_attribution"
                        for conflict in page._static_conflicts
                    )
                )
                self.assertTrue(page.run_button.instate(["disabled"]))
                page._move_rule(speaker_index - 1, 1)
                self.root.update()
                self.assertFalse(page._static_conflicts)

                # 查看说明复用规则详情窗口。
                detail_button = page._row_widget_groups[0][-1]
                self.assertEqual(detail_button.cget("text"), "查看说明")
                detail_button.invoke()
                self.root.update()
                dialog = page._detail_dialog
                self.assertIsNotNone(dialog)
                self.assertIn("引号标准化", dialog.title())
                self.assertIn("第 1 / 6 条", dialog.meta_var.get())
                self.assertIn("当前已启用", dialog.meta_var.get())
                self.assertIn(
                    "class QuoteNormalizeRule",
                    dialog.source_widget.get("1.0", "end"),
                )
                dialog.destroy()

                # 按当前草稿真实运行并保存输出。
                page._start_run()
                deadline = time.time() + 10
                while page._running and time.time() < deadline:
                    self.root.update()
                    time.sleep(0.02)
                self.assertFalse(page._running)
                self.assertTrue(page.save_button.instate(["!disabled"]))
                output = page.output.get("1.0", "end")
                self.assertIn("运行报告", output)
                self.assertIn("输出格式   : YoVoice 故事模式", output)
                self.assertIn("规则链     : 引号标准化 -> 省略号标准化", output)

                with tempfile.TemporaryDirectory() as save_raw:
                    target = Path(save_raw) / "advanced_out.txt"
                    with mock.patch.object(
                        page_module.filedialog,
                        "asksaveasfilename",
                        return_value=str(target),
                    ):
                        returned = page._save_output()
                    self.assertEqual(returned, target)
                    self.assertEqual(
                        target.read_text(encoding="utf-8"),
                        page._last_result.output,
                    )
                page.destroy()
            finally:
                page_module.rules_config_path = old_path

    def test_advanced_mode_blocks_conflicted_draft(self) -> None:
        import ui.pages.advanced_mode as page_module

        page = page_module.AdvancedModePage(self.root)
        self.root.update()
        page.path_var.set("dummy.txt")
        speaker_index = next(
            index
            for index, item in enumerate(page._items)
            if item.entry.endswith("SpeakerAttributionRule")
        )
        page._move_rule(speaker_index, -1)
        self.root.update()
        with (
            mock.patch.object(page_module.messagebox, "showwarning") as showwarning,
            mock.patch.object(page_module, "run_advanced_result") as run_mock,
        ):
            page._start_run()
        showwarning.assert_called_once()
        run_mock.assert_not_called()
        self.assertFalse(page._running)
        self.assertIn("静态冲突", page.status_var.get())
        page.destroy()

    def test_advanced_mode_strategy_draft_recommendation_and_conflict(self) -> None:
        import ui.pages.advanced_mode as page_module
        from ui.services.paths import config_dir

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            cfg_dir = tmp / "config"
            shutil.copytree(config_dir(), cfg_dir)
            rules_path = cfg_dir / "rules.yaml"
            novel = tmp / "strategy.txt"
            novel.write_text("「你来了。」\n\n许嘉怡低声道。\n", encoding="utf-8")
            old_path = page_module.rules_config_path
            page_module.rules_config_path = lambda: rules_path
            try:
                page = page_module.AdvancedModePage(self.root)
                self.root.update()
                page.path_var.set(str(novel))
                self.assertTrue(page._analyze())
                self.root.update()

                # 分析后给出可点击采用策略的建议。
                strategy_button = next(
                    button
                    for button, adopted in page._recommendation_buttons
                    if "采用策略：空行后纯言语标签段回接" in button.cget("text")
                    and not adopted
                )
                strategy_button.invoke()
                self.root.update()
                self.assertTrue(page._strategies[0].enabled)
                self.assertTrue(page._strategy_vars[0].get())
                box_text = page.analysis_box.get("1.0", "end")
                self.assertIn("[已启用] 空行后纯言语标签段回接", box_text)
                self.assertFalse(page._static_conflicts)

                # 关闭说话人归属后，已启用策略触发静态冲突并禁止运行。
                speaker_index = next(
                    index
                    for index, item in enumerate(page._items)
                    if item.entry.endswith("SpeakerAttributionRule")
                )
                page._rule_vars[speaker_index].set(False)
                page._on_toggle_rule(speaker_index)
                self.root.update()
                self.assertTrue(
                    any(
                        conflict.code == "strategy_needs_attribution"
                        for conflict in page._static_conflicts
                    )
                )
                self.assertTrue(page.run_button.instate(["disabled"]))
                page._rule_vars[speaker_index].set(True)
                page._on_toggle_rule(speaker_index)
                self.root.update()
                self.assertFalse(page._static_conflicts)

                # 用启用的策略真实运行，报告里出现策略命中。
                page._start_run()
                deadline = time.time() + 10
                while page._running and time.time() < deadline:
                    self.root.update()
                    time.sleep(0.02)
                self.assertFalse(page._running)
                output = page.output.get("1.0", "end")
                self.assertIn("细化策略命中    : post_quote_tag_rejoin×1", output)
                page.destroy()
            finally:
                page_module.rules_config_path = old_path

    def test_scrollable_frame_coalesces_size_updates(self) -> None:
        from types import SimpleNamespace

        from ui.widgets import ScrollableFrame

        frame = ScrollableFrame(self.root)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame.inner, text="行" * 120).pack()
        self.root.geometry("420x260")
        self.root.update()
        self.root.update_idletasks()
        self.assertIsNone(frame._width_job)
        self.assertIsNone(frame._scrollregion_job)
        bbox = frame.canvas.bbox("all")
        self.assertIsNotNone(bbox)
        self.assertEqual(
            str(frame.canvas.cget("scrollregion")),
            " ".join(str(part) for part in bbox),
        )

        # 连续多次宽度变化只保留最后一次，并且合并到空闲回调里应用。
        frame._on_canvas_configure(SimpleNamespace(width=333))
        first_job = frame._width_job
        self.assertIsNotNone(first_job)
        frame._on_canvas_configure(SimpleNamespace(width=356))
        self.assertEqual(frame._width_job, first_job)
        self.assertEqual(frame._pending_width, 356)
        self.root.update_idletasks()
        self.assertIsNone(frame._width_job)
        self.assertEqual(
            float(frame.canvas.itemcget(frame._window, "width")), 356.0
        )

        # 宽度没变时不重复触发 itemconfigure；滚动区域也合并刷新。
        frame._on_canvas_configure(SimpleNamespace(width=356))
        self.assertIsNone(frame._width_job)
        frame._on_inner_configure(SimpleNamespace())
        scroll_job = frame._scrollregion_job
        self.assertIsNotNone(scroll_job)
        frame._on_inner_configure(SimpleNamespace())
        self.assertEqual(frame._scrollregion_job, scroll_job)
        self.root.update_idletasks()
        self.assertIsNone(frame._scrollregion_job)
        frame.destroy()

    def test_split_pane_applies_on_release_without_moving_overlay(self) -> None:
        from types import SimpleNamespace

        from ui.widgets import SplitPane

        split = SplitPane(
            self.root,
            orient="horizontal",
            sash_width=6,
            initial_ratio=0.5,
            min_first=100,
            min_second=100,
        )
        split.place(x=0, y=0, width=600, height=300)
        left = ttk.Frame(split)
        right = ttk.Frame(split)
        split.add(left, minsize=100)
        split.add(right, minsize=100)
        self.root.update()
        self.root.update_idletasks()
        left_width = left.winfo_width()
        right_width = right.winfo_width()
        self.assertGreater(left_width, 100)
        self.assertGreater(right_width, 100)
        self.assertEqual(split.sash.winfo_width(), 6)

        root_x = split.winfo_rootx()
        root_y = split.winfo_rooty()
        split._on_drag_start(
            SimpleNamespace(x_root=root_x + left_width + 2, y_root=root_y + 20)
        )
        self.root.update_idletasks()
        self.assertEqual(left.winfo_width(), left_width)
        self.assertFalse(hasattr(split, "_preview"))
        self.assertEqual(str(split.sash.cget("background")), "#7aa7e8")

        # 拖动过程中不移动任何覆盖在内容上的控件，两栏实际宽度保持不变。
        split._on_drag_motion(
            SimpleNamespace(x_root=root_x + 400, y_root=root_y + 20)
        )
        self.root.update_idletasks()
        self.assertEqual(left.winfo_width(), left_width)
        self.assertEqual(right.winfo_width(), right_width)

        split._on_drag_end(SimpleNamespace())
        self.root.update_idletasks()
        self.assertAlmostEqual(left.winfo_width(), 400 - 3, delta=4)
        self.assertGreaterEqual(right.winfo_width(), 100)
        self.assertEqual(str(split.sash.cget("background")), "#c9c9c9")

        # 拖到超过另一栏最小宽度时会被夹在 min_second 之内。
        split._on_drag_start(
            SimpleNamespace(
                x_root=root_x + left.winfo_width() + 2, y_root=root_y + 20
            )
        )
        split._on_drag_motion(
            SimpleNamespace(x_root=root_x + 900, y_root=root_y + 20)
        )
        split._on_drag_end(SimpleNamespace())
        self.root.update_idletasks()
        self.assertEqual(right.winfo_width(), 100)
        split.destroy()

    def test_kv_and_yaml_text_editor_types(self) -> None:
        import ui.pages.wordlist_editor as page_module

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            kv_file = tmp / "pairs.yaml"
            kv_file.write_text("name: old\ncount: 2\n", encoding="utf-8")
            yaml_file = tmp / "raw.yaml"
            yaml_file.write_text("x: 1\n", encoding="utf-8")
            cfg = tmp / "editors.yaml"
            cfg.write_text(
                "editors:\n"
                "  - id: pairs\n"
                "    title: 键值文件\n"
                f"    path: {kv_file.as_posix()}\n"
                "    type: kv\n"
                "  - id: raw\n"
                "    title: YAML 文本\n"
                f"    path: {yaml_file.as_posix()}\n"
                "    type: yaml_text\n",
                encoding="utf-8",
            )
            old_path = page_module.editors_config_path
            page_module.editors_config_path = lambda: cfg
            try:
                page = page_module.WordlistEditorPage(self.root)
                self.root.update()
                self.assertEqual(page._editor_kind, "kv")
                self.assertEqual(len(page._kv_tree.get_children()), 2)

                page._kv_tree.selection_set("row-0")
                page._on_kv_select()
                page._kv_value_var.set("new")
                page._kv_update()
                page._save()
                self.assertEqual(
                    __import__("yaml").safe_load(kv_file.read_text(encoding="utf-8")),
                    {"name": "new", "count": 2},
                )

                page._select_index(1)
                self.root.update()
                self.assertEqual(page._editor_kind, "yaml_text")
                page._text_widget.delete("1.0", "end")
                page._text_widget.insert("1.0", "x: [1, 2]\n")
                page._save()
                self.assertEqual(yaml_file.read_text(encoding="utf-8"), "x: [1, 2]\n")
            finally:
                page_module.editors_config_path = old_path

    def test_special_format_page_preview_convert_and_no_hit_warning(self) -> None:
        import ui.pages.special_format_page as page_module
        from ui.services.app_state import AppState

        with tempfile.TemporaryDirectory() as raw:
            root_dir = Path(raw)
            source = root_dir / "raw.txt"
            target = root_dir / "raw_标准格式.txt"
            no_hit = root_dir / "normal.txt"
            source.write_text("她走近。\n: 你好\n： 第二句\n", encoding="utf-8")
            no_hit.write_text("普通文本，没有冒号台词。\n", encoding="utf-8")

            state = AppState()
            page = page_module.SpecialFormatPage(self.root, state=state)
            self.root.update()
            self.assertEqual(
                page.tool_var.get(), "行首冒号台词转引号"
            )
            self.assertIn(
                "固定行宽软换行合并", page.tool_combo.cget("values")
            )
            page.path_var.set(str(source))
            page._preview()
            preview_text = page.output.get("1.0", "end")
            self.assertIn("可转换 2 行", preview_text)
            self.assertIn("「你好」", preview_text)
            self.assertIn("「第二句」", preview_text)
            self.assertEqual(page._last_preview.preview.matched_count, 2)

            with (
                mock.patch.object(
                    page_module.filedialog,
                    "asksaveasfilename",
                    return_value=str(target),
                ) as save_dialog,
                mock.patch.object(page_module.messagebox, "showinfo") as showinfo,
            ):
                returned = page._convert_as()
            self.assertEqual(returned, target)
            save_dialog.assert_called_once()
            showinfo.assert_called_once()
            self.assertEqual(
                target.read_text(encoding="utf-8"),
                "她走近。\n「你好」\n「第二句」\n",
            )
            self.assertEqual(state.current_novel, str(target))
            self.assertEqual(page.path_var.get(), str(target))
            self.assertIn("转换完成", page.status_var.get())
            self.assertIn("已转换 2 行", page.output.get("1.0", "end"))

            page.path_var.set(str(no_hit))
            with (
                mock.patch.object(
                    page_module.messagebox, "showwarning"
                ) as showwarning,
                mock.patch.object(
                    page_module.filedialog, "asksaveasfilename"
                ) as save_dialog2,
            ):
                self.assertIsNone(page._convert_as())
            showwarning.assert_called_once()
            save_dialog2.assert_not_called()
            self.assertIn("没有命中", page.status_var.get())
            page.destroy()

    def test_runner_page_async_disable_and_real_report(self) -> None:
        import ui.pages.runner_page as page_module

        page = page_module.RunnerPage(self.root)
        self.root.update()
        self.assertEqual(page_module.TITLE, "一键处理")
        self.assertEqual(
            list(page.output_format_combo.cget("values")),
            ["YoVoice 故事模式"],
        )
        self.assertEqual(page.output_format_var.get(), "YoVoice 故事模式")
        self.assertTrue(page.save_button.instate(["disabled"]))

        def slow_pipeline(*args: object, **kwargs: object) -> object:
            path = str(args[0])
            time.sleep(0.15)
            return page_module.PipelineResult(
                report=f"FAKE REPORT for {path}",
                output=f"FAKE OUTPUT for {path}",
                output_encoding="utf-8",
            )

        with mock.patch.object(
            page_module, "run_pipeline_result", side_effect=slow_pipeline
        ) as run_mock:
            page.path_var.set("dummy.txt")
            page._start_run()
            self.assertTrue(page._running)
            self.assertTrue(page.run_button.instate(["disabled"]))
            self.assertTrue(page.save_button.instate(["disabled"]))
            deadline = time.time() + 3
            while page._running and time.time() < deadline:
                self.root.update()
                time.sleep(0.02)
            self.assertFalse(page._running)
            self.assertTrue(page.run_button.instate(["!disabled"]))
            self.assertTrue(page.save_button.instate(["!disabled"]))
            self.assertIn("FAKE REPORT for dummy.txt", page.output.get("1.0", "end"))
            self.assertEqual(run_mock.call_args.kwargs["output_format_title"], "YoVoice 故事模式")
            self.assertEqual(
                run_mock.call_args.kwargs["config_overrides"],
                {
                    "yovoice_formatter": {"mode": "story"},
                    "speaker_attribution": {
                        "post_quote_tag_rejoin": False,
                        "narrative_subject_persistence": False,
                        "turn_alternation_dialogue": False,
                        "inherit_previous_speaker": False,
                    },
                },
            )

        sample = NORMAL_SAMPLE
        page.path_var.set(str(sample))
        page._start_run()
        deadline = time.time() + 10
        while page._running and time.time() < deadline:
            self.root.update()
            time.sleep(0.02)
        self.assertFalse(page._running)
        self.assertTrue(page.save_button.instate(["!disabled"]))
        output = page.output.get("1.0", "end")
        self.assertIn("dialogue        : 29", output)
        self.assertIn("standalone_line : 2", output)
        self.assertIn("line_start_quote: 12", output)
        self.assertIn("输出格式   : YoVoice 故事模式", output)

        expected = run_pipeline_result(sample)
        with tempfile.TemporaryDirectory() as raw:
            target = Path(raw) / "saved.txt"
            with mock.patch.object(
                page_module.filedialog,
                "asksaveasfilename",
                return_value=str(target),
            ):
                returned = page._save_output()
            self.assertEqual(returned, target)
            self.assertEqual(
                target.read_text(encoding="utf-8"), expected.output
            )
            self.assertIn("已保存输出", page.status_var.get())

            with mock.patch.object(
                page_module.filedialog, "asksaveasfilename", return_value=""
            ):
                self.assertIsNone(page._save_output())
        page.destroy()

    def test_runner_page_failure_keeps_save_disabled(self) -> None:
        import ui.pages.runner_page as page_module

        page = page_module.RunnerPage(self.root)
        self.root.update()

        def boom(*args: object, **kwargs: object) -> object:
            raise ValueError("bad input")

        with mock.patch.object(page_module, "run_pipeline_result", side_effect=boom):
            page.path_var.set("dummy.txt")
            page._start_run()
            deadline = time.time() + 3
            while page._running and time.time() < deadline:
                self.root.update()
                time.sleep(0.02)
        self.assertFalse(page._running)
        self.assertTrue(page.save_button.instate(["disabled"]))
        self.assertIsNone(page._last_result)
        output = page.output.get("1.0", "end")
        self.assertIn("运行失败", output)
        self.assertIn("bad input", output)
        page.destroy()

    def test_runner_page_save_output_respects_output_encoding(self) -> None:
        import ui.pages.runner_page as page_module

        page = page_module.RunnerPage(self.root)
        self.root.update()
        page.path_var.set("输入.txt")
        page._last_result = page_module.PipelineResult(
            report="报告", output="中文输出\r\n", output_encoding="gb18030"
        )
        try:
            with tempfile.TemporaryDirectory() as raw:
                target = Path(raw) / "out.txt"
                with mock.patch.object(
                    page_module.filedialog,
                    "asksaveasfilename",
                    return_value=str(target),
                ):
                    returned = page._save_output()
                self.assertEqual(returned, target)
                self.assertEqual(target.read_bytes(), "中文输出\r\n".encode("gb18030"))
                self.assertIn("已保存输出", page.status_var.get())

                with (
                    mock.patch.object(
                        page_module.filedialog,
                        "asksaveasfilename",
                        return_value=str(target),
                    ),
                    mock.patch.object(
                        page_module, "write_text", side_effect=OSError("disk full")
                    ),
                    mock.patch.object(page_module.messagebox, "showerror") as showerror,
                ):
                    self.assertIsNone(page._save_output())
                showerror.assert_called_once()
                self.assertEqual(page.status_var.get(), "保存失败")
        finally:
            page.destroy()


if __name__ == "__main__":
    unittest.main()
