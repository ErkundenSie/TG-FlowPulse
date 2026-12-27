"""Tests for the 5 ported upstream feature enhancements."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock


class UpstreamEnhancementsTests(unittest.IsolatedAsyncioTestCase):
    def test_server_chan_max_and_legacy_urls(self):
        from tg_signer.notification.server_chan import build_send_url

        self.assertEqual(
            build_send_url("scx-12345-abcdef"),
            "https://12345.max.ft07.com/scx-12345-abcdef.send",
        )
        self.assertEqual(
            build_send_url("sctp987tXYZ"),
            "https://987.push.ft07.com/send/sctp987tXYZ.send",
        )
        self.assertEqual(
            build_send_url("SCT123456"),
            "https://sctapi.ftqq.com/SCT123456.send",
        )
        with self.assertRaises(ValueError):
            build_send_url("scx-invalid")
        with self.assertRaises(ValueError):
            build_send_url("   ")

    async def test_per_action_custom_prompt(self):
        from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup
        from tg_signer.ai_tools import AITools
        from tg_signer.config import (
            ChooseOptionByImageAction,
            ClickButtonByCalculationProblemAction,
            ReplyByCalculationProblemAction,
            ReplyByImageRecognitionAction,
            SignConfigV3,
        )
        from tg_signer.core import UserSigner

        raw = {
            "sign_at": "0 8 * * *",
            "chats": [
                {
                    "chat_id": -100123,
                    "actions": [
                        {"action": 4, "prompt": "只选动物图片"},
                        {"action": 5, "prompt": "只输出阿拉伯数字"},
                        {"action": 6, "prompt": "提取4位验证码"},
                        {"action": 7, "prompt": "点击正确结果按钮"},
                    ],
                }
            ],
        }
        parsed = SignConfigV3.valid(raw)
        self.assertIsNotNone(parsed)
        actions = parsed.chats[0].actions
        self.assertIsInstance(actions[0], ChooseOptionByImageAction)
        self.assertEqual(actions[0].prompt, "只选动物图片")
        self.assertIsInstance(actions[1], ReplyByCalculationProblemAction)
        self.assertEqual(actions[1].prompt, "只输出阿拉伯数字")
        self.assertIsInstance(actions[2], ReplyByImageRecognitionAction)
        self.assertEqual(actions[2].prompt, "提取4位验证码")
        self.assertIsInstance(actions[3], ClickButtonByCalculationProblemAction)
        self.assertEqual(actions[3].prompt, "点击正确结果按钮")

        ai = AITools({"api_key": "k", "model": "gpt-6-luna"})
        fake_client = MagicMock()
        fake_client.chat.completions.create = AsyncMock(
            return_value=SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"option": 0, "options": [1]}'))]
            )
        )
        ai.client = fake_client

        await ai.choose_option_by_image(b"img", "q", [(0, "A")], sys_prompt="只选猫")
        sys_msg = fake_client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
        self.assertIn("只选猫", sys_msg)

        await ai.choose_options_by_image(b"img", "q", [(1, "A")], sys_prompt="按诗句顺序点击")
        sys_msg2 = fake_client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
        self.assertIn("按诗句顺序点击", sys_msg2)

        await ai.extract_text_by_image(b"img", sys_prompt="提取4位字母")
        sys_msg3 = fake_client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
        self.assertEqual(sys_msg3, "提取4位字母")

        await ai.calculate_problem("3+4", sys_prompt="只回复数字")
        sys_msg4 = fake_client.chat.completions.create.call_args.kwargs["messages"][0]["content"]
        self.assertEqual(sys_msg4, "只回复数字")

        # Verify UserSigner forwards action.prompt
        signer = object.__new__(UserSigner)
        signer.log = MagicMock()
        signer.send_message = AsyncMock()
        fake_ai = MagicMock()
        fake_ai.calculate_problem = AsyncMock(return_value="7")
        signer.get_ai_tools = MagicMock(return_value=fake_ai)
        msg = SimpleNamespace(
            id=1,
            chat=SimpleNamespace(id=100),
            text="3+4=?",
            caption=None,
            message_thread_id=None,
            reply_markup=None,
        )
        ok = await signer._reply_by_calculation_problem(
            ReplyByCalculationProblemAction(prompt="只回复整数"), msg
        )
        self.assertTrue(ok)
        self.assertEqual(
            fake_ai.calculate_problem.call_args.kwargs["sys_prompt"], "只回复整数"
        )

    def test_folder_selection_and_dynamic_rules(self):
        from tg_signer.core import (
            ChatFolderError,
            FolderNotFound,
            _explicit_folder_chats,
            _select_chat_folder,
        )

        c1 = SimpleNamespace(id=-1001, title="Group 1")
        c2 = SimpleNamespace(id=-1002, title="Group 2")
        manual = SimpleNamespace(
            id=2,
            name="AD群",
            pinned_chats=[c1],
            included_chats=[c1, c2],
            include_contacts=False,
            include_non_contacts=False,
            include_bots=False,
            include_groups=False,
            include_channels=False,
        )
        dynamic = SimpleNamespace(
            id=3,
            name="全部群组",
            pinned_chats=[],
            included_chats=[],
            include_groups=True,
        )
        self.assertEqual([c.id for c in _explicit_folder_chats(manual)], [-1001, -1002])
        with self.assertRaises(ChatFolderError):
            _explicit_folder_chats(dynamic)

        self.assertIs(_select_chat_folder([manual, dynamic], "2"), manual)
        self.assertIs(_select_chat_folder([manual, dynamic], "AD群"), manual)
        with self.assertRaises(FolderNotFound):
            _select_chat_folder([manual, dynamic], "不存在的分组")

    def test_monitor_send_text_template_and_keyword_monitor_regex_vars(self):
        from backend.services.keyword_monitor import KeywordMonitorService
        from tg_signer.config import MatchConfig

        mc = MatchConfig(
            chat_id=-1001,
            rule="regex",
            rule_value=r"口令[:：](?P<code>[A-Z0-9]+)",
            send_text_search_regex=r"口令[:：](?P<code>[A-Z0-9]+)-(\d+)",
            send_text_template="领取 {code} / {group2} / {extracted} / {unknown}",
        )
        rendered = mc.get_send_text("今日口令：VIP88-999 请查收")
        self.assertEqual(rendered, "领取 VIP88 / 999 / VIP88 / {unknown}")

        # KeywordMonitorService regex variable extraction
        extra = KeywordMonitorService._extract_regex_variables(
            {
                "match_mode": "regex",
                "keywords": [r"口令[:：](?P<code>[A-Z0-9]+)-(\d+)"],
                "ignore_case": True,
            },
            "今日口令：VIP88-999 请查收",
        )
        self.assertEqual(extra["code"], "VIP88")
        self.assertEqual(extra["group1"], "VIP88")
        self.assertEqual(extra["group2"], "999")
        self.assertEqual(extra["extracted"], "VIP88")
        self.assertEqual(extra["match"], "口令：VIP88-999")

    def test_sqlite_sign_record_store_and_migration(self):
        from tg_signer.sign_record_store import SignRecordStore

        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            # Create TG-FlowPulse 4-part layout: signs/<account>/<task>/<user_id>/sign_record.json
            legacy_dir = workdir / "signs" / "acc_fixture" / "daily_task" / "1000001"
            legacy_dir.mkdir(parents=True)
            legacy_file = legacy_dir / "sign_record.json"
            legacy_file.write_text(
                json.dumps({"2026-12-26": "2026-12-26T00:01:00+08:00"}),
                encoding="utf-8",
            )

            store = SignRecordStore(workdir)
            summary = store.migrate_all_json_records(remove_files=False)
            self.assertEqual(summary.migrated_files, 1)
            self.assertEqual(summary.migrated_records, 1)
            self.assertTrue(legacy_file.exists())

            records = store.load_records("daily_task", "1000001")
            self.assertEqual(records["2026-12-26"], "2026-12-26T00:01:00+08:00")

            store.upsert_record("daily_task", "1000001", "2026-12-27", "2026-12-27T00:01:15+08:00", account="acc_fixture")
            recent = store.list_recent_records(limit=5, task_name="daily_task")
            self.assertEqual(len(recent), 2)
            self.assertEqual(recent[0].sign_date, "2026-12-27")
            self.assertEqual(recent[0].account, "acc_fixture")

    def test_folders_api_route_registered(self):
        from backend.main import app

        paths = app.openapi()["paths"]
        self.assertIn("/api/sign-tasks/folders/{account_name}", paths)



    async def test_login_with_folder_does_not_deadlock(self):
        import asyncio
        from tg_signer.core import BaseUserWorker, _LOGIN_USERS

        with tempfile.TemporaryDirectory() as tmp:
            fake_me = SimpleNamespace(id=55555, username="tester")
            fake_chat = SimpleNamespace(
                id=-100999,
                title="FolderChat",
                type="supergroup",
                username=None,
                first_name=None,
                last_name=None,
                is_forum=False,
            )
            fake_folder = SimpleNamespace(
                id=7,
                name="VIP",
                pinned_chats=[],
                included_chats=[fake_chat],
                include_contacts=False,
                include_non_contacts=False,
                include_bots=False,
                include_groups=False,
                include_channels=False,
            )

            class FakeApp:
                key = "test-folder-login-key"
                async def __aenter__(self):
                    return self
                async def __aexit__(self, *a):
                    return False
                async def get_me(self):
                    return fake_me
                async def get_folders(self):
                    return [fake_folder]
                async def save_session_string(self):
                    return None

            worker = object.__new__(BaseUserWorker)
            worker.app = FakeApp()
            worker._workdir = Path(tmp)
            worker.log = MagicMock()
            _LOGIN_USERS.pop(worker.app.key, None)

            # Must complete quickly without deadlocking on _API_ASYNC_LOCKS
            await asyncio.wait_for(
                worker.login(num_of_dialogs=10, print_chat=False, folder="VIP"),
                timeout=3.0,
            )
            self.assertEqual(worker.user.id, 55555)
            cached = json.loads(
                (Path(tmp) / "users" / "55555" / "latest_chats.json").read_text(encoding="utf-8")
            )
            self.assertEqual([c["id"] for c in cached], [-100999])
            _LOGIN_USERS.pop(worker.app.key, None)

if __name__ == "__main__":
    unittest.main(verbosity=2)
