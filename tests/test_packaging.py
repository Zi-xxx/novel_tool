"""项目工程文件回归测试：构建脚本、依赖清单、.gitignore 与 README。"""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class BuildScriptTests(unittest.TestCase):
    def test_build_script_resolves_python_portably(self) -> None:
        script = (ROOT / "build.bat").read_bytes().decode("utf-8")

        self.assertNotIn("C:\\Python", script)
        self.assertIn("if defined PYTHON", script)
        self.assertIn("py -3", script)
        self.assertIn("-m PyInstaller", script)
        self.assertIn("requirements-dev.txt", script)

    def test_requirements_dev_lists_pyinstaller_and_runtime_requirements(self) -> None:
        text = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
        lines = [line.strip() for line in text.splitlines() if line.strip()]

        self.assertIn("-r requirements.txt", lines)
        self.assertTrue(
            any(line.lower().startswith("pyinstaller") for line in lines)
        )

    def test_gitignore_has_no_bom_and_keeps_needed_text_files(self) -> None:
        raw = (ROOT / ".gitignore").read_bytes()

        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        lines = raw.decode("utf-8").splitlines()
        for expected in (
            "*.txt",
            "!requirements.txt",
            "!requirements-dev.txt",
            "!config/wordlists/*.txt",
            "!test_samples/*.txt",
        ):
            self.assertIn(expected, lines)

    def test_readme_documents_usage_and_build(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")

        self.assertGreater(len(readme), 500)
        for expected in (
            "python main.py",
            "python ui/app.py",
            "requirements-dev.txt",
            "unittest discover",
            "build.bat",
        ):
            self.assertIn(expected, readme)

    def test_gitattributes_pins_line_endings(self) -> None:
        path = ROOT / ".gitattributes"
        self.assertTrue(path.is_file())
        lines = path.read_text(encoding="utf-8").splitlines()

        # 源码/配置统一 LF，批处理 CRLF，回归样例逐字节保真
        self.assertIn("* text=auto eol=lf", lines)
        self.assertIn("*.bat text eol=crlf", lines)
        self.assertIn("test_samples/** -text -eol", lines)


if __name__ == "__main__":
    unittest.main()
