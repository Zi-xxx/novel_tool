"""代词/称谓词匹配器：长词优先，供各类证据来源共用。"""

from __future__ import annotations

import re
from collections.abc import Iterable


class _PronounMatcher:
    """代词/称谓词匹配器：长词优先，返回实际识别到的词（如 ``我``/``爸爸``/``老师``）。"""

    def __init__(self, words: Iterable[str]) -> None:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in words:
            word = item.strip()
            if word and word not in seen:
                seen.add(word)
                cleaned.append(word)
        self.words = tuple(sorted(cleaned, key=len, reverse=True))
        self.word_set = frozenset(self.words)
        self._regex = (
            re.compile("|".join(re.escape(word) for word in self.words))
            if self.words
            else None
        )

    def prefix_token(self, text: str) -> str | None:
        for word in self.words:
            if text.startswith(word):
                return word
        return None

    def extract(self, text: str) -> str | None:
        """从清洗后的候选片语中提取代词/称谓词，保留最长的实际词形。"""
        candidate = text.strip()
        if not candidate:
            return None
        if candidate in self.word_set:
            return candidate
        token = self.prefix_token(candidate)
        if token is not None:
            return token
        for word in self.words:
            if not candidate.endswith(word):
                continue
            extra = len(candidate) - len(word)
            if extra > (3 if len(word) == 1 else 2):
                continue
            start = len(candidate) - len(word)
            if word in ("他", "它") and start > 0 and candidate[start - 1] == "其":
                continue
            return word
        return None

    def finditer(self, fragment: str) -> Iterable[re.Match[str]]:
        if self._regex is None:
            return ()
        return self._regex.finditer(fragment)
