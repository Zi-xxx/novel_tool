"""说话人归并：配置校验、链式收敛、规则输出与服务层单测。"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.pipeline import Pipeline
from core.speaker_alias import (
    AliasError,
    apply_aliases,
    collect_speaker_occurrences,
    load_groups,
    merge_groups,
    normalize_groups,
    parse_groups_yaml,
    resolve_alias_map,
    save_groups,
    serialize_groups_yaml,
    summarize_speakers,
)
from ui.services.app_state import AppState
from ui.services.paths import config_dir, rules_config_path
from ui.services.speaker_alias_service import (
    analyze_novel,
    export_alias_groups,
    import_alias_groups,
    load_alias_groups,
    save_alias_groups,
)


def _speakers(*pairs: tuple[str, str]) -> list[dict[str, object]]:
    return [
        {"start": index * 10, "end": index * 10 + 4, "speaker": name, "matched_rule": rule}
        for index, (name, rule) in enumerate(pairs)
    ]


class SpeakerAliasLogicTests(unittest.TestCase):
    def test_normalize_and_serialize_roundtrip(self) -> None:
        groups = normalize_groups(
            {
                "groups": [
                    {"canonical": "小明", "aliases": ["李明", "同桌", "李明"]},
                    {"canonical": "唐妩", "aliases": []},
                ]
            }
        )
        self.assertEqual(
            groups,
            [
                {"canonical": "小明", "aliases": ["李明", "同桌"]},
                {"canonical": "唐妩", "aliases": []},
            ],
        )
        restored = parse_groups_yaml(serialize_groups_yaml(groups))
        self.assertEqual(restored, groups)
        self.assertEqual(parse_groups_yaml(""), [])
        self.assertEqual(parse_groups_yaml("groups: []\n"), [])

    def test_resolve_chain_and_conflicts(self) -> None:
        groups = [
            {"canonical": "小明", "aliases": ["李明", "同桌"]},
            {"canonical": "男主", "aliases": ["小明"]},
        ]
        self.assertEqual(
            resolve_alias_map(groups),
            {"李明": "男主", "同桌": "男主", "小明": "男主"},
        )
        with self.assertRaises(AliasError):
            resolve_alias_map(
                [
                    {"canonical": "小明", "aliases": ["同桌"]},
                    {"canonical": "男主", "aliases": ["同桌"]},
                ]
            )
        with self.assertRaises(AliasError):
            resolve_alias_map(
                [
                    {"canonical": "小明", "aliases": ["李明"]},
                    {"canonical": "李明", "aliases": ["小明"]},
                ]
            )

    def test_unknown_and_bracket_names_are_rejected(self) -> None:
        for payload in (
            {"groups": [{"canonical": "[未知]", "aliases": ["小明"]}]},
            {"groups": [{"canonical": "小明", "aliases": ["[未知]"]}]},
            {"groups": [{"canonical": "[小明]", "aliases": ["李明"]}]},
            {"groups": [{"canonical": "小明", "aliases": ["  "]}]},
        ):
            with self.subTest(payload=payload), self.assertRaises(AliasError):
                normalize_groups(payload)

    def test_apply_aliases_keeps_input_and_reports_stats(self) -> None:
        original = _speakers(("李明", "explicit_name"), ("同桌", "pronoun"), ("唐妩", "explicit_name"))
        alias_map = resolve_alias_map(
            [{"canonical": "小明", "aliases": ["李明", "同桌"]}]
        )
        updated, stats = apply_aliases(original, alias_map)
        self.assertEqual(
            [item["speaker"] for item in updated], ["小明", "小明", "唐妩"]
        )
        self.assertEqual(updated[0]["original_speaker"], "李明")
        self.assertEqual(original[0]["speaker"], "李明")
        self.assertEqual(stats["mapped_total"], 2)
        self.assertEqual(stats["by_alias"], {"李明 -> 小明": 1, "同桌 -> 小明": 1})

    def test_occurrences_and_summary(self) -> None:
        text = "小明说：「走吧。」\n李明点点头：「一起去。」\n"
        speakers = [
            {"start": 4, "end": 9, "speaker": "小明", "matched_rule": "explicit_name"},
            {"start": 16, "end": 22, "speaker": "李明", "matched_rule": "explicit_name"},
        ]
        grouped = collect_speaker_occurrences(text, speakers)
        self.assertEqual(grouped["小明"][0]["line"], 1)
        self.assertEqual(grouped["小明"][0]["content"], "「走吧。」")
        self.assertIn("小明说：", grouped["小明"][0]["previous"])
        self.assertEqual(grouped["李明"][0]["line"], 2)
        self.assertEqual(
            summarize_speakers(speakers),
            [
                {"speaker": "小明", "count": 1, "rules": {"explicit_name": 1}},
                {"speaker": "李明", "count": 1, "rules": {"explicit_name": 1}},
            ],
        )

    def test_merge_groups_replace_and_combine(self) -> None:
        current = [{"canonical": "小明", "aliases": ["李明"]}]
        incoming = [{"canonical": "小明", "aliases": ["同桌"]}]
        merged = merge_groups(current, incoming)
        self.assertEqual(merged, [{"canonical": "小明", "aliases": ["李明", "同桌"]}])
        replaced = merge_groups(current, incoming, replace=True)
        self.assertEqual(replaced, [{"canonical": "小明", "aliases": ["同桌"]}])

    def test_save_and_load_groups(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "speaker_aliases.yaml"
            self.assertEqual(load_groups(path), [])
            saved = save_groups(
                path, [{"canonical": "小明", "aliases": ["李明", "同桌"]}]
            )
            self.assertEqual(load_groups(path), saved)


class SpeakerAliasPipelineTests(unittest.TestCase):
    def test_alias_rule_rewrites_output_via_config_file(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            cfg = Path(raw) / "config"
            shutil.copytree(config_dir(), cfg)
            chars = cfg / "wordlists" / "characters.txt"
            chars.write_text(
                chars.read_text(encoding="utf-8") + "小明\n李明\n同桌\n",
                encoding="utf-8",
            )
            save_groups(
                cfg / "speaker_aliases.yaml",
                [{"canonical": "小明", "aliases": ["李明", "同桌"]}],
            )
            pipeline = Pipeline.from_config(cfg / "rules.yaml")
            output = pipeline.run(
                "小明说：「走吧。」\n李明说：「一起去。」\n同桌说：「等等。」\n"
            )
            self.assertIn("[小明] 走吧。", output)
            self.assertIn("[小明] 一起去。", output)
            self.assertIn("[小明] 等等。", output)
            self.assertNotIn("[李明]", output)
            self.assertNotIn("[同桌]", output)
            report = pipeline.context.report["speaker_alias"]
            self.assertEqual(report["mapped_total"], 2)
            self.assertEqual(
                report["by_alias"], {"李明 -> 小明": 1, "同桌 -> 小明": 1}
            )

    def test_inline_groups_and_unknown_never_mapped(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            cfg = Path(raw) / "config"
            shutil.copytree(config_dir(), cfg)
            path = cfg / "rules.yaml"
            text = path.read_text(encoding="utf-8").replace(
                "    aliases_file: speaker_aliases.yaml   # 相对本配置文件；[未知] 禁止参与归并",
                "    groups:\n"
                "      - canonical: 小明\n"
                "        aliases: ['[未知]', '李明']",
            )
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(AliasError):
                Pipeline.from_config(path).run("李明说：「走吧。」")


class SpeakerAliasServiceTests(unittest.TestCase):
    def test_analyze_novel_offsets_match_normalized_text(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            novel = Path(raw) / "novel.txt"
            novel.write_text('许嘉怡说："走吧。"\n', encoding="utf-8")
            text, speakers = analyze_novel(novel, rules_config_path())
            self.assertTrue(speakers)
            start, end = speakers[0]["start"], speakers[0]["end"]
            self.assertEqual(text[start], "「")
            self.assertEqual(text[start + 1 : end - 1], "走吧。")

    def test_service_import_export_and_shared_state(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            cfg = Path(raw) / "config"
            cfg.mkdir()
            with mock.patch(
                "ui.services.speaker_alias_service.config_write_dir", return_value=cfg
            ):
                external = Path(raw) / "book_aliases.yaml"
                save_alias_groups(
                    [{"canonical": "小明", "aliases": ["李明", "同桌"]}]
                )
                export_alias_groups(external)
                self.assertEqual(load_groups(external), load_alias_groups())
                save_alias_groups([{"canonical": "女主", "aliases": ["唐妩"]}])
                import_alias_groups(external, replace=True)
                self.assertEqual(
                    load_alias_groups(),
                    [{"canonical": "小明", "aliases": ["李明", "同桌"]}],
                )

        state = AppState()
        seen: list[str] = []
        state.subscribe(seen.append)
        state.set_novel("a.txt")
        state.set_novel("a.txt")
        state.set_novel("b.txt")
        self.assertEqual(seen, ["a.txt", "b.txt"])
        self.assertEqual(state.current_novel, "b.txt")


if __name__ == "__main__":
    unittest.main()
