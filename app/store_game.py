"""Optional store-game narrative skill prompt and lightweight session detection."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Iterable

from .domain import ChatLine


_START_RE = re.compile(
    r"(?:"
    r"(?:来|玩|开|新开|再开|重开|开始)(?:一局|一把)"
    r"|(?:来|玩|开始|开)(?:一)?场(?:.{0,8})?(?:故事|冒险|文字|互动|剧情)"
    r"|重开"
    r"|续玩"
    r"|随机(?:开局|来一局|一局|故事|冒险|文字|互动)"
    r"|文字游戏|互动小说|文字冒险|互动故事|互动冒险|故事冒险"
    r"|左右二选一|四维(?:剧情|游戏)|短篇互动小说"
    r"|store[_\s-]?game"
    r"|发第一张牌|发牌吧"
    r")",
    re.IGNORECASE,
)
_LEFT_RE = re.compile(
    r"(?m)^\s*(?:\*\*|__)?\s*左\s*(?:\*\*|__)?(?:\s|　|[：:]|$)"
)
_RIGHT_RE = re.compile(
    r"(?m)^\s*(?:\*\*|__)?\s*右\s*(?:\*\*|__)?(?:\s|　|[：:]|$)"
)
_ENDING_RE = re.compile(
    r"(?m)^\s*(?:\*\*|__)?\s*结局(?:\s*[·・:：\-—]|\s*(?:\*\*|__)?\s*$)"
)
_REVIEW_RE = re.compile(
    r"(?:"
    r"没(?:太)?看懂|看不懂|没明白|不明白|没(?:太)?理解|不理解"
    r"|什么关系|人物关系|关系|复盘|回顾|这个故事|这局|这一局|刚才的"
    r"|结局|思路|设定|剧情|角色|人物|数值|属性"
    r"|怎么回事|发生了什么|是谁|身份"
    r")"
)


def is_store_game_start(content: str) -> bool:
    """Return True when the user explicitly asks to start or restart a game."""
    return bool(_START_RE.search(content.strip()))


def _looks_like_card(content: str) -> bool:
    return bool(_LEFT_RE.search(content) and _RIGHT_RE.search(content))


def _looks_like_ending(content: str) -> bool:
    return bool(_ENDING_RE.search(content))


def store_game_state(history: Iterable[ChatLine]) -> str:
    """Infer the latest store-game state from bot messages: active, ended, inactive."""
    for line in reversed(tuple(history)):
        if not line.is_bot:
            continue
        content = line.content.strip()
        if not content:
            continue
        if _looks_like_ending(content):
            return "ended"
        if _looks_like_card(content):
            return "active"
    return "inactive"


def should_inject_store_game(content: str, history: Iterable[ChatLine]) -> bool:
    """Load the skill prompt for a start, an ongoing game, or post-ending review."""
    if is_store_game_start(content):
        return True
    state = store_game_state(history)
    if state == "active":
        return True
    return state == "ended" and bool(_REVIEW_RE.search(content.strip()))


@lru_cache(maxsize=1)
def store_game_rules() -> str:
    return (
        Path(__file__).with_name("prompts")
        .joinpath("store_game.md")
        .read_text(encoding="utf-8")
        .strip()
    )
