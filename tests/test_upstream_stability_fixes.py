"""Regression tests for upstream tg-signer 0.9.0-0.10.0 stability fixes."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch


class UpstreamStabilityFixesTests(unittest.IsolatedAsyncioTestCase):
    def test_proxy_default_ports(self):
        from backend.utils.proxy import build_proxy_dict
        from tg_signer.core import get_proxy

        self.assertEqual(get_proxy("socks5://127.0.0.1")["port"], 1080)
        self.assertEqual(get_proxy("socks4://127.0.0.1")["port"], 1080)
        self.assertEqual(get_proxy("http://127.0.0.1")["port"], 8080)
        self.assertEqual(get_proxy("socks5://127.0.0.1:10808")["port"], 10808)

        self.assertEqual(build_proxy_dict("socks5://127.0.0.1")["port"], 1080)
        self.assertEqual(build_proxy_dict("socks4://127.0.0.1")["port"], 1080)
        self.assertEqual(build_proxy_dict("http://127.0.0.1")["port"], 8080)
        self.assertEqual(build_proxy_dict("http://127.0.0.1:8888")["port"], 8888)

    def test_readable_topic_supports_name_and_title(self):
        from tg_signer.core import readable_topic

        t_new = SimpleNamespace(id=10, name="General", is_closed=False, is_pinned=True)
        t_old = SimpleNamespace(id=11, title="Legacy", is_closed=True, is_pinned=False)
        self.assertIn("title: General", readable_topic(t_new))
        self.assertIn("title: Legacy", readable_topic(t_old))

    async def test_animated_chat_photo_parser_patch(self):
        from pyrogram import raw
        from pyrogram.types import AnimatedChatPhoto
        from tg_signer._kurigram.patches import patch_animated_chat_photo_parser

        patch_animated_chat_photo_parser()

        markup_only_photo = raw.types.Photo(
            id=1,
            access_hash=2,
            file_reference=b"",
            date=0,
            sizes=[],
            dc_id=1,
            video_sizes=[
                raw.types.VideoSizeEmojiMarkup(
                    emoji_id=12345,
                    background_colors=[0xFFFFFF],
                )
            ],
        )
        res = await AnimatedChatPhoto._parse(None, markup_only_photo)
        self.assertIsNone(res)

    async def test_ai_tools_omits_temperature_by_default(self):
        from tg_signer.ai_tools import AITools

        ai = AITools({"api_key": "test-key", "model": "gpt-6-luna"})
        fake_client = MagicMock()
        fake_completion = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='{"option": 0, "options": [1]}'))]
        )
        fake_client.chat.completions.create = AsyncMock(return_value=fake_completion)
        ai.client = fake_client

        await ai.calculate_problem("1 + 1 = ?")
        kwargs1 = fake_client.chat.completions.create.call_args.kwargs
        self.assertNotIn("temperature", kwargs1)

        await ai.choose_option_by_image(b"img", "q", [(0, "A")])
        kwargs2 = fake_client.chat.completions.create.call_args.kwargs
        self.assertNotIn("temperature", kwargs2)

        await ai.choose_options_by_image(b"img", "q", [(1, "A")])
        kwargs3 = fake_client.chat.completions.create.call_args.kwargs
        self.assertNotIn("temperature", kwargs3)

        await ai.extract_text_by_image(b"img")
        kwargs4 = fake_client.chat.completions.create.call_args.kwargs
        self.assertNotIn("temperature", kwargs4)

        await ai.calculate_problem("2 + 2 = ?", temperature=0.2)
        kwargs5 = fake_client.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs5["temperature"], 0.2)

    async def test_calculation_problem_caption_and_quoted_inline_button(self):
        from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup
        from tg_signer.config import (
            ClickButtonByCalculationProblemAction,
            ReplyByCalculationProblemAction,
        )
        from tg_signer.core import UserSigner

        signer = object.__new__(UserSigner)
        signer.log = MagicMock()
        signer._click_inline_button = AsyncMock(return_value=True)
        signer.send_message = AsyncMock()
        fake_ai = MagicMock()
        fake_ai.calculate_problem = AsyncMock(return_value='"42"')
        signer.get_ai_tools = MagicMock(return_value=fake_ai)

        btn_ok = InlineKeyboardButton(text="42", callback_data="ans:42")
        btn_no = InlineKeyboardButton(text="41", callback_data="ans:41")
        msg = SimpleNamespace(
            id=99,
            chat=SimpleNamespace(id=12345),
            text=None,
            caption="请计算 40 + 2 = ?",
            message_thread_id=None,
            reply_markup=InlineKeyboardMarkup([[btn_no, btn_ok]]),
        )

        ok = await signer._reply_by_calculation_problem(
            ReplyByCalculationProblemAction(), msg
        )
        self.assertTrue(ok)
        signer._click_inline_button.assert_awaited_once_with(msg, btn_ok)
        called_query = fake_ai.calculate_problem.call_args.args[0]
        self.assertIn("40 + 2", called_query)
        self.assertIn("42", called_query)

        # Also test ClickButtonByCalculationProblemAction with Chinese quotes
        signer._click_inline_button.reset_mock()
        fake_ai.calculate_problem = AsyncMock(return_value="“42”")
        ok2 = await signer._click_button_by_calculation_problem(
            ClickButtonByCalculationProblemAction(), msg
        )
        self.assertTrue(ok2)
        signer._click_inline_button.assert_awaited_once_with(msg, btn_ok)

    async def test_worker_init_no_loop_kwarg_and_logout_initializes(self):
        from tg_signer.core import BaseUserWorker

        captured_kwargs = {}

        class FakeApp:
            key = "fake-key"
            def __init__(self):
                self.connect = AsyncMock(return_value=True)
                self.initialize = AsyncMock()
                self.log_out = AsyncMock(return_value=True)
                self.storage = SimpleNamespace(delete=AsyncMock())

        fake_app = FakeApp()

        def fake_get_client(name, proxy, **kwargs):
            captured_kwargs.update(kwargs)
            return fake_app

        with patch("tg_signer.core.get_client", side_effect=fake_get_client):
            worker = BaseUserWorker(account="acc1")

        self.assertNotIn("loop", captured_kwargs)
        self.assertIsInstance(worker.loop, asyncio.AbstractEventLoop)

        worker.log = MagicMock()
        res = await worker.logout()
        self.assertTrue(res)
        fake_app.connect.assert_awaited_once()
        fake_app.initialize.assert_awaited_once()
        fake_app.log_out.assert_awaited_once()

    def test_kurigram_version_is_2_2_27(self):
        import pyrogram
        self.assertEqual(pyrogram.__version__, "2.2.27")


if __name__ == "__main__":
    unittest.main(verbosity=2)
