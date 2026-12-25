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
    def from_config(cls, config_path: str | Path) -> "Pipeline":
        """读取 YAML，动态导入并实例化 ``模块路径:类名`` 形式的规则。"""
        path = Path(config_path)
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

        output_encoding = data.get("output_encoding", "utf-8")
        if not isinstance(output_encoding, str):
            raise PipelineConfigError("output_encoding 必须是字符串")
        try:
            codecs.lookup(output_encoding)
        except LookupError as exc:
            raise PipelineConfigError(f"不支持的输出编码: {output_encoding}") from exc

        config = data.get("config", {})
        if config is None:
            config = {}
        if not isinstance(config, Mapping):
            raise PipelineConfigError("config 必须是映射")

        try:
            wordlists = load_wordlists(
                data.get("wordlists", {}), path.resolve().parent
            )
        except (OSError, ValueError) as exc:
            raise PipelineConfigError(f"词表加载失败: {exc}") from exc

        entries = data.get("pipeline")
        if not isinstance(entries, list) or not entries:
            raise PipelineConfigError("pipeline 必须是非空列表")
        rules = [
            cls._load_rule(entry, index)
            for index, entry in enumerate(entries, start=1)
        ]

        context = Context(
            config=dict(config),
            wordlists=wordlists,
            config_dir=path.resolve().parent,
        )
        return cls(rules, context, output_encoding=output_encoding)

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
