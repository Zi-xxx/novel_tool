"""GUI 各页签共享的轻量应用状态。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass
class AppState:
    """当前导入的小说路径；变更时通知已订阅的页面同步。"""

    current_novel: str = ""
    _listeners: list[Callable[[str], None]] = field(
        default_factory=list, repr=False, compare=False
    )

    def subscribe(self, callback: Callable[[str], None]) -> None:
        """订阅小说路径变更；同一回调不重复注册。"""
        if callback not in self._listeners:
            self._listeners.append(callback)

    def unsubscribe(self, callback: Callable[[str], None]) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def set_novel(self, path: str) -> None:
        """设置当前小说；路径未变时不触发通知，避免页面间回环。"""
        value = path.strip()
        if value == self.current_novel:
            return
        self.current_novel = value
        self.notify()

    def notify(self) -> None:
        for callback in list(self._listeners):
            callback(self.current_novel)
