"""配置驱动的规则流水线。"""

from __future__ import annotations

import codecs
import importlib
import inspect
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from core.io import load_wordlists, read_text, write_text
from core.rule_base import Context, Rule


class PipelineConfigError(ValueError):
    """YAML 配置或规则注册信息不合法。"""


class Pipeline:
    """按 YAML 中 ``pipeline`` 的顺序执行规则。

    Pipeline 只负责读入、调度和写出最终字符串；输出格式由最后一条规则生成为字符串，
    因此替换输出格式不需要改这里，只需替换 YAML 的最后一项。
    """

    def __init__(
        self,
        rules: Sequence[Rule],
        context: Context | None = None,
        *,
        output_encoding: str = "utf-8",
    ) -> None:
        self.rules = list(rules)
        if not self.rules:
            raise PipelineConfigError("pipeline 至少需要一条规则")
        self.context = context if context is not None else Context()
        self.output_encoding = output_encoding

    @classmethod
    def from_config(
        cls,
        config_path: str | Path,
        *,
        rule_entries: Sequence[str] | None = None,
        config_overrides: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> Pipeline:
        """读取 YAML，动态导入并实例化 ``模块路径:类名`` 形式的规则。

        ``rule_entries`` 和 ``config_overrides`` 用于界面在运行期传入内置规则链或
        覆盖个别规则参数（例如输出格式），不会写回 YAML；省略时完全沿用文件内容。
        """
        path = Path(config_path)
        data = cls._load_config_data(path)
        output_encoding = cls._output_encoding(data)
        context = cls._build_context(path, data, config_overrides=config_overrides)

        if rule_entries is None:
            entries = data.get("pipeline")
            if not isinstance(entries, list) or not entries:
                raise PipelineConfigError("pipeline 必须是非空列表")
        else:
            if isinstance(rule_entries, (str, bytes)) or not isinstance(
                rule_entries, Sequence
            ):
                raise PipelineConfigError("rule_entries 必须是规则条目列表")
            entries = list(rule_entries)
            if not entries:
                raise PipelineConfigError("rule_entries 不能为空")
        rules = [
            cls._load_rule(entry, index)
            for index, entry in enumerate(entries, start=1)
        ]
        return cls(rules, context, output_encoding=output_encoding)

    @classmethod
    def context_from_config(
        cls,
        config_path: str | Path,
        *,
        config_overrides: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> Context:
        """只读取配置与词表构造 ``Context``，不加载 ``pipeline`` 中的规则。

        高级模式的格式诊断只需要规则参数和词表；即使 ``rules.yaml`` 的规则链被
        手工改坏，也仍能先完成体检。
        """
        path = Path(config_path)
        data = cls._load_config_data(path)
        return cls._build_context(path, data, config_overrides=config_overrides)

    @staticmethod
    def _load_config_data(path: Path) -> Mapping[str, Any]:
        try:
            config_text, _ = read_text(path)
        except OSError as exc:
            raise PipelineConfigError(f"无法读取配置文件 {path}: {exc}") from exc
        except ValueError as exc:
            raise PipelineConfigError(f"无法解码配置文件 {path}: {exc}") from exc

        try:
            data = yaml.safe_load(config_text)
        except yaml.YAMLError as exc:
            raise PipelineConfigError(f"配置文件 YAML 解析失败 {path}: {exc}") from exc
        if not isinstance(data, Mapping):
            raise PipelineConfigError("配置文件顶层必须是映射")
        return data

    @staticmethod
    def _output_encoding(data: Mapping[str, Any]) -> str:
        output_encoding = data.get("output_encoding", "utf-8")
        if not isinstance(output_encoding, str):
            raise PipelineConfigError("output_encoding 必须是字符串")
        try:
            codecs.lookup(output_encoding)
        except LookupError as exc:
            raise PipelineConfigError(f"不支持的输出编码: {output_encoding}") from exc
        return output_encoding

    @classmethod
    def _build_context(
        cls,
        path: Path,
        data: Mapping[str, Any],
        *,
        config_overrides: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> Context:
        config = data.get("config", {})
        if config is None:
            config = {}
        if not isinstance(config, Mapping):
            raise PipelineConfigError("config 必须是映射")

        merged_config: dict[str, Any] = {
            str(key): dict(value) if isinstance(value, Mapping) else value
            for key, value in config.items()
        }
        if config_overrides:
            if not isinstance(config_overrides, Mapping):
                raise PipelineConfigError("config_overrides 必须是映射")
            for name, overrides in config_overrides.items():
                if overrides is None:
                    continue
                if not isinstance(name, str) or not isinstance(overrides, Mapping):
                    raise PipelineConfigError(
                        "config_overrides 的键必须是规则名，值必须是映射"
                    )
                current = merged_config.get(name, {})
                if not isinstance(current, Mapping):
                    raise PipelineConfigError(
                        f"config.{name} 不是映射，无法叠加运行期覆盖"
                    )
                merged_config[name] = {**current, **dict(overrides)}

        try:
            wordlists = load_wordlists(
                data.get("wordlists", {}), path.resolve().parent
            )
        except (OSError, ValueError) as exc:
            raise PipelineConfigError(f"词表加载失败: {exc}") from exc

        return Context(
            config=merged_config,
            wordlists=wordlists,
            config_dir=path.resolve().parent,
        )

    @staticmethod
    def _load_rule(entry: Any, index: int) -> Rule:
        if not isinstance(entry, str) or entry.count(":") != 1:
            raise PipelineConfigError(
                f"pipeline 第 {index} 项必须是 '模块路径:类名' 格式的字符串"
            )
        module_name, class_name = (part.strip() for part in entry.split(":"))
        if not module_name or not class_name:
            raise PipelineConfigError(f"pipeline 第 {index} 项的模块路径或类名为空")

        try:
            module = importlib.import_module(module_name)
            rule_cls = getattr(module, class_name)
        except (ImportError, AttributeError) as exc:
            raise PipelineConfigError(
                f"无法加载第 {index} 条规则 {entry!r}: {exc}"
            ) from exc

        if not (isinstance(rule_cls, type) and issubclass(rule_cls, Rule)):
            raise PipelineConfigError(f"{entry!r} 不是 Rule 子类")
        if inspect.isabstract(rule_cls):
            raise PipelineConfigError(f"{entry!r} 是抽象类，不能注册")

        try:
            return rule_cls()
        except Exception as exc:
            raise PipelineConfigError(
                f"无法实例化第 {index} 条规则 {entry!r}: {exc}"
            ) from exc

    def _reset_context(self) -> None:
        """清空上一次运行留下的共享状态；``config`` 与 ``wordlists`` 保留。"""
        self.context.report.clear()
        self.context.classifications.clear()
        self.context.speakers.clear()

    def run(self, text: str) -> str:
        """按顺序把文本交给每条规则，返回最终字符串；规则可通过 ``self.context`` 共享数据。

        每次调用都会先清空 ``report`` / ``classifications`` / ``speakers``，
        因此同一 Pipeline 实例可以连续处理多份文本，不会累积上一次的条目。
        """
        self._reset_context()
        current = text
        for rule in self.rules:
            current = rule.apply(current, self.context)
            if not isinstance(current, str):
                raise TypeError(
                    f"{type(rule).__name__}.apply() 必须返回 str，"
                    f"实际为 {type(current).__name__}"
                )
        return current

    def run_file(self, input_path: str | Path, output_path: str | Path) -> str:
        """读入文件（自动检测编码）、执行规则，并把最终字符串写出。"""
        text, _ = read_text(input_path)
        output = self.run(text)
        write_text(output_path, output, encoding=self.output_encoding)
        return output
