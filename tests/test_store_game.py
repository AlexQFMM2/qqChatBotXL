from __future__ import annotations

import os
import unittest
from dataclasses import replace
from unittest.mock import patch

from app.config import Settings
from app.domain import ChatLine
from app.store_game import (
    is_store_game_start,
    should_inject_store_game,
    store_game_rules,
    store_game_state,
)
import test_wechat_chat as wechat_tests


CARD = (
    "**《测试》 · 第 1 回合 · 渡口**\n\n"
    "船夫催你上船。\n\n"
    "**信任** 50　**时间** 70\n\n"
    "**左**　先送信。\n\n"
    "**右**　直接上船。"
)
ENDING = (
    "**结局 · 有人来接**\n\n"
    "船靠岸时，老人举起了草帽。\n\n"
    "**信任** 80　**时间** 40"
)


class StoreGamePromptTests(unittest.TestCase):
    def test_prompt_is_complete_and_prompt_sized(self) -> None:
        rules = store_game_rules()
        for text in (
            "可选技能：短篇互动小说",
            "恰好四个能反复影响决定的变量",
            "玩家决定自己做什么",
            "玩家怎么选",
            "选项加做法",
            "另出主意",
            "0～100 的整数",
            "**左**",
            "**右**",
            "**结局",
            "按实际行动结算",
            "先听完玩家的打算",
            "以上只示范收尾文字",
            "你是**刚接手小面馆的老板**",
            "主线和支线都不做悬疑、查案或解谜",
            "暂停、重开和复盘",
            "玩家追问时",
            "没交代的别事后编造",
            "一小段就让人想选",
        ):
            self.assertIn(text, rules)
        self.assertGreater(len(rules), 5000)
        self.assertLess(len(rules), 10000)
        self.assertNotIn("references/", rules)

    def test_start_detection_and_state_detection(self) -> None:
        for text in ("来一局", "来一局文字游戏", "想玩互动小说", "左右二选一",
                     "请用 store_game", "重开", "续玩",
                     "来一场故事冒险，背景你随机吧", "来场故事冒险",
                     "开始一场冒险", "故事冒险，背景你随机吧", "随机开局"):
            with self.subTest(text=text):
                self.assertTrue(is_store_game_start(text))
        for text in ("今天天气怎么样", "帮我解读 unhappy", "画张图",
                     "讲个冒险故事", "来场雨吧"):
            with self.subTest(text=text):
                self.assertFalse(is_store_game_start(text))

        card = ChatLine("夏莉", CARD, is_bot=True)
        ending = ChatLine("夏莉", ENDING, is_bot=True)
        user = ChatLine("老师", "左")
        self.assertEqual(store_game_state([user, card]), "active")
        self.assertEqual(store_game_state([card, ending]), "ended")
        self.assertEqual(store_game_state([ChatLine("夏莉", "普通回复", is_bot=True)]), "inactive")
        self.assertTrue(should_inject_store_game("左", [card, user]))
        self.assertTrue(should_inject_store_game("来一局", [ending, user]))
        self.assertFalse(should_inject_store_game("左", [ending, user]))
        self.assertTrue(should_inject_store_game("没太看懂这个故事，讲讲思路", [ending, user]))
        self.assertTrue(should_inject_store_game("他们什么关系", [ending, user]))
        self.assertFalse(should_inject_store_game("今天天气不错", [ending, user]))

    def test_config_defaults_and_switches(self) -> None:
        required = {
            "QQ_APP_ID": "test-app", "QQ_APP_SECRET": "test-secret",
            "LLM_BASE_URL": "https://example.test", "LLM_API_KEY": "test-key",
            "LLM_MODEL": "test-model",
        }
        with patch.dict(os.environ, required, clear=True):
            settings = Settings.from_env()
        self.assertTrue(settings.store_game_enabled)
        self.assertEqual(settings.store_game_context_messages, 60)
        with patch.dict(os.environ, {**required, "STORE_GAME_ENABLED": "false",
                                     "STORE_GAME_CONTEXT_MESSAGES": "30"}, clear=True):
            settings = Settings.from_env()
        self.assertFalse(settings.store_game_enabled)
        self.assertEqual(settings.store_game_context_messages, 30)


class StoreGameControllerTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = wechat_tests.WeChatCoreTests.asyncSetUp
    asyncTearDown = wechat_tests.WeChatCoreTests.asyncTearDown
    process = wechat_tests.WeChatCoreTests.process
    sent_text = wechat_tests.WeChatCoreTests.sent_text

    def last_text(self):
        return self.client.send.await_args_list[-1].args[2].get("text_item", {}).get("text", "")

    async def test_start_injects_rules_once_and_plain_chat_does_not(self) -> None:
        await self.process(wechat_tests.message("你好", identity=1))
        system, _ = self.llm.complete_with_tools.await_args.args[:2]
        self.assertNotIn("可选技能：短篇互动小说", system)

        self.llm.complete_with_tools.reset_mock()
        self.llm.complete_with_tools.return_value = CARD
        await self.process(wechat_tests.message("来一局文字游戏", identity=2))
        system, _ = self.llm.complete_with_tools.await_args.args[:2]
        self.assertIn("可选技能：短篇互动小说", system)
        self.assertEqual(self.last_text().strip(), CARD)

    async def test_followup_choice_keeps_rules_and_expanded_history(self) -> None:
        conversation = self.transport.conversation_id
        for index in range(12):
            await self.store.add(conversation, "u", "群友", f"旧消息{index}")
        self.llm.complete_with_tools.return_value = CARD
        await self.process(wechat_tests.message("来一局文字游戏", identity=1))
        self.llm.complete_with_tools.reset_mock()
        self.llm.complete_with_tools.return_value = "船离岸了。"
        await self.process(wechat_tests.message("左", identity=2))
        system, prompt = self.llm.complete_with_tools.await_args.args[:2]
        self.assertIn("可选技能：短篇互动小说", system)
        self.assertIn("旧消息0", prompt)
        self.assertIn(CARD, prompt)
        self.assertEqual(self.last_text().strip(), "船离岸了。")

    async def test_ending_stops_injection_until_restart(self) -> None:
        self.llm.complete_with_tools.return_value = CARD
        await self.process(wechat_tests.message("来一局文字游戏", identity=1))
        self.llm.complete_with_tools.return_value = ENDING
        await self.process(wechat_tests.message("左", identity=2))
        self.llm.complete_with_tools.reset_mock()
        self.llm.complete_with_tools.return_value = "好的。"
        await self.process(wechat_tests.message("今天天气不错", identity=3))
        system, _ = self.llm.complete_with_tools.await_args.args[:2]
        self.assertNotIn("可选技能：短篇互动小说", system)
        self.llm.complete_with_tools.reset_mock()
        await self.process(wechat_tests.message("重开一局", identity=4))
        system, _ = self.llm.complete_with_tools.await_args.args[:2]
        self.assertIn("可选技能：短篇互动小说", system)

    async def test_post_ending_review_keeps_rules_and_expanded_history(self) -> None:
        conversation = self.transport.conversation_id
        for index in range(12):
            await self.store.add(conversation, "u", "群友", f"旧消息{index}")
        self.llm.complete_with_tools.return_value = CARD
        await self.process(wechat_tests.message("来一局文字游戏", identity=1))
        self.llm.complete_with_tools.return_value = ENDING
        await self.process(wechat_tests.message("左", identity=2))
        self.llm.complete_with_tools.reset_mock()
        self.llm.complete_with_tools.return_value = "复盘说明。"
        await self.process(wechat_tests.message("没太看懂这个故事，你写这个故事的思路是啥呢", identity=3))
        system, prompt = self.llm.complete_with_tools.await_args.args[:2]
        self.assertIn("可选技能：短篇互动小说", system)
        self.assertIn("旧消息0", prompt)
        self.assertIn(ENDING, prompt)
        self.assertEqual(self.last_text().strip(), "复盘说明。")

    async def test_disabled_switch_skips_prompt_and_history_expansion(self) -> None:
        self.bot._settings = replace(self.bot._settings, store_game_enabled=False)
        conversation = self.transport.conversation_id
        for index in range(12):
            await self.store.add(conversation, "u", "群友", f"旧消息{index}")
        await self.process(wechat_tests.message("来一局文字游戏", identity=1))
        system, prompt = self.llm.complete_with_tools.await_args.args[:2]
        self.assertNotIn("可选技能：短篇互动小说", system)
        self.assertNotIn("旧消息0", prompt)


if __name__ == "__main__":
    unittest.main()
