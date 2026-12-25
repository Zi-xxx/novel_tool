"""资源路径测试：开发环境 / 模拟 PyInstaller onefile 冻结环境。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import paths
from ui.services.editors_store import load_editors


def _frozen_env(exe_dir: Path, bundle_dir: Path):
    """模拟 PyInstaller onefile 的 sys.frozen / _MEIPASS / executable。"""
    fake_exe = exe_dir / "novel_tool.exe"
    return _FrozenContext(fake_exe, bundle_dir)


class _FrozenContext:
    def __init__(self, fake_exe: Path, bundle_dir: Path) -> None:
        self._patches = [
            mock.patch.object(sys, "frozen", True, create=True),
            mock.patch.object(sys, "_MEIPASS", str(bundle_dir), create=True),
            mock.patch.object(sys, "executable", str(fake_exe)),
        ]

    def __enter__(self):
        for patch in self._patches:
            patch.start()
        return self

    def __exit__(self, *exc_info):
        for patch in reversed(self._patches):
            patch.stop()
        return False


class PathTests(unittest.TestCase):
    def test_development_paths_use_project_root(self) -> None:
        root = Path(__file__).resolve().parents[1]
        self.assertFalse(paths.is_frozen())
        self.assertEqual(
            paths.get_resource_path("config/rules.yaml"), root / "config" / "rules.yaml"
        )
        self.assertEqual(
            paths.get_writable_path("config/rules.yaml"),
            root / "config" / "rules.yaml",
        )
        self.assertEqual(
            paths.get_config_path("config/rules.yaml"),
            root / "config" / "rules.yaml",
        )
        self.assertEqual(
            paths.ensure_external_config("config"), root / "config"
        )

    def test_frozen_uses_meipass_for_resource_and_exe_dir_for_write(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            bundle = tmp / "meipass"
            exe_dir = tmp / "moved" / "dist"
            exe_dir.mkdir(parents=True)
            (bundle / "config" / "wordlists").mkdir(parents=True)
            (bundle / "config" / "rules.yaml").write_text("pipeline: []\n", encoding="utf-8")
            (bundle / "config" / "editors.yaml").write_text("editors: []\n", encoding="utf-8")
            (bundle / "config" / "wordlists" / "words.txt").write_text("甲\n", encoding="utf-8")

            with _frozen_env(exe_dir, bundle):
                self.assertTrue(paths.is_frozen())
                self.assertEqual(
                    paths.get_resource_path("config/rules.yaml"),
                    Path(os.path.join(str(bundle), "config", "rules.yaml")),
                )
                self.assertEqual(
                    paths.get_writable_path("config/rules.yaml"),
                    exe_dir / "config" / "rules.yaml",
                )
                # exe 旁还没有副本时读取回退到 _MEIPASS
                self.assertEqual(
                    paths.get_config_path("config/rules.yaml"),
                    bundle / "config" / "rules.yaml",
                )

                # 首次运行释放可编辑 config 到 exe 旁
                result = paths.ensure_external_config("config")
                self.assertEqual(result, exe_dir / "config")
                self.assertTrue((exe_dir / "config" / "rules.yaml").is_file())
                self.assertTrue((exe_dir / "config" / "wordlists" / "words.txt").is_file())
                self.assertEqual(
                    paths.get_config_path("config/rules.yaml"),
                    exe_dir / "config" / "rules.yaml",
                )

    def test_external_config_not_overwritten_and_missing_file_falls_back(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            bundle = tmp / "meipass"
            exe_dir = tmp / "dist"
            exe_dir.mkdir(parents=True)
            (bundle / "config").mkdir(parents=True)
            (bundle / "config" / "rules.yaml").write_text("pipeline: []\n", encoding="utf-8")
            (bundle / "config" / "editors.yaml").write_text("editors: []\n", encoding="utf-8")
            (exe_dir / "config").mkdir()
            (exe_dir / "config" / "rules.yaml").write_text(
                "pipeline: [edited]\n", encoding="utf-8"
            )

            with _frozen_env(exe_dir, bundle):
                # exe 旁已有文件时优先读它
                self.assertEqual(
                    paths.get_config_path("config/rules.yaml"),
                    exe_dir / "config" / "rules.yaml",
                )
                # exe 旁没有的文件逐文件回退到内置资源
                self.assertEqual(
                    paths.get_config_path("config/editors.yaml"),
                    bundle / "config" / "editors.yaml",
                )
                paths.ensure_external_config("config")
                self.assertEqual(
                    (exe_dir / "config" / "rules.yaml").read_text(encoding="utf-8"),
                    "pipeline: [edited]\n",
                )
                self.assertTrue((exe_dir / "config" / "editors.yaml").is_file())

    def test_editors_resolve_read_from_bundle_and_write_beside_exe(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            bundle = tmp / "meipass"
            exe_dir = tmp / "dist"
            exe_dir.mkdir(parents=True)
            (bundle / "config" / "wordlists").mkdir(parents=True)
            bundled_editors = bundle / "config" / "editors.yaml"
            bundled_editors.write_text(
                "editors:\n"
                "  - id: words\n"
                "    title: 词表\n"
                "    path: config/wordlists/words.txt\n"
                "    type: line_list\n",
                encoding="utf-8",
            )
            (bundle / "config" / "wordlists" / "words.txt").write_text(
                "甲\n", encoding="utf-8"
            )

            with _frozen_env(exe_dir, bundle):
                entries = load_editors(bundled_editors)
                entry = entries[0]
                # 读取：exe 旁不存在 -> _MEIPASS 中带进来的配置
                self.assertEqual(entry.path, bundle / "config" / "wordlists" / "words.txt")
                # 写回：固定到 exe 旁，绝不写 _MEIPASS 临时目录
                self.assertEqual(
                    entry.write_path, exe_dir / "config" / "wordlists" / "words.txt"
                )
                entry.write_path.parent.mkdir(parents=True, exist_ok=True)
                entry.write_path.write_text("甲\n乙\n", encoding="utf-8")
                # 写入后再次加载：优先读到 exe 旁持久化副本
                entries2 = load_editors(bundled_editors)
                self.assertEqual(entries2[0].path, entry.write_path)
                self.assertEqual(
                    entries2[0].path.read_text(encoding="utf-8"), "甲\n乙\n"
                )
                self.assertFalse((bundle / "config" / "wordlists" / "words.txt").read_text(
                    encoding="utf-8"
                ).endswith("乙\n"))

    def test_ui_path_helpers_resolve_dynamically_when_external_config_changes(self) -> None:
        from ui.services import paths as ui_paths

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            bundle = tmp / "meipass"
            exe_dir = tmp / "dist"
            exe_dir.mkdir(parents=True)
            (bundle / "config").mkdir(parents=True)
            (bundle / "config" / "rules.yaml").write_text(
                "pipeline: []\n", encoding="utf-8"
            )
            (bundle / "config" / "editors.yaml").write_text(
                "editors: []\n", encoding="utf-8"
            )
            external = exe_dir / "config" / "rules.yaml"
            external.parent.mkdir()
            external.write_text("pipeline: [edited]\n", encoding="utf-8")

            with _frozen_env(exe_dir, bundle):
                self.assertEqual(ui_paths.rules_config_path(), external)
                self.assertEqual(ui_paths.rules_write_path(), external)
                self.assertEqual(ui_paths.config_dir(), exe_dir / "config")
                self.assertEqual(ui_paths.project_root(), exe_dir)

                # exe 旁 rules.yaml 被删除：读取立刻回退内置副本，写回仍指向 exe 旁
                external.unlink()
                self.assertEqual(
                    ui_paths.rules_config_path(), bundle / "config" / "rules.yaml"
                )
                self.assertEqual(ui_paths.rules_write_path(), external)

                # 重新写回后，读取立刻命中 exe 旁副本（不会再停留在只读副本）
                external.write_text("pipeline: [saved]\n", encoding="utf-8")
                self.assertEqual(ui_paths.rules_config_path(), external)
                # 逐文件回退：editors.yaml 仍不存在于 exe 旁
                self.assertEqual(
                    ui_paths.editors_config_path(), bundle / "config" / "editors.yaml"
                )

    def test_importing_ui_paths_has_no_side_effect_and_ensure_config_is_explicit(
        self,
    ) -> None:
        import importlib

        import ui.services.paths as ui_paths

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            bundle = tmp / "meipass"
            exe_dir = tmp / "dist"
            exe_dir.mkdir(parents=True)
            (bundle / "config").mkdir(parents=True)
            (bundle / "config" / "rules.yaml").write_text(
                "pipeline: []\n", encoding="utf-8"
            )

            with _frozen_env(exe_dir, bundle):
                importlib.reload(ui_paths)
                # 仅导入/解析路径不会释放配置
                self.assertFalse((exe_dir / "config").exists())
                self.assertEqual(
                    ui_paths.rules_config_path(), bundle / "config" / "rules.yaml"
                )
                result = ui_paths.ensure_config()
                self.assertEqual(result, exe_dir / "config")
                self.assertTrue((exe_dir / "config" / "rules.yaml").is_file())
                self.assertEqual(ui_paths.rules_config_path(), exe_dir / "config" / "rules.yaml")
        importlib.reload(ui_paths)

    def test_app_main_ensures_external_config_before_creating_window(self) -> None:
        try:
            import ui.app as app_module
        except Exception as exc:  # pragma: no cover - 无 tkinter 环境
            self.skipTest(f"无法导入 ui.app: {exc}")

        events: list[str] = []
        fake_root = mock.MagicMock()

        def fake_tk() -> object:
            events.append("tk")
            return fake_root

        with (
            mock.patch.object(
                app_module,
                "ensure_config",
                side_effect=lambda: events.append("ensure"),
            ),
            mock.patch.object(app_module.tk, "Tk", side_effect=fake_tk),
            mock.patch.object(
                app_module,
                "NovelToolApp",
                side_effect=lambda root: events.append("app"),
            ),
        ):
            self.assertEqual(app_module.main(), 0)

        self.assertEqual(events, ["ensure", "tk", "app"])


if __name__ == "__main__":
    unittest.main()
