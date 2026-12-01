"""
Unit and functional tests for Oracle Discord bot.
"""
import asyncio
from datetime import timedelta
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import oracle_bot
from backends import BackendResult, BaseAIBackend, register_backend


class TestOracleBotHelpers(unittest.TestCase):
    def test_fmt_elapsed(self):
        self.assertEqual(oracle_bot._fmt_elapsed(30), "30s")
        self.assertEqual(oracle_bot._fmt_elapsed(120), "2m")
        self.assertEqual(oracle_bot._fmt_elapsed(7200), "2.0h")
        self.assertEqual(oracle_bot._fmt_elapsed(172800), "2.0d")

    def test_strip_mention(self):
        mock_user = MagicMock()
        mock_user.id = 12345
        with patch.object(type(oracle_bot.bot), "user", new_callable=PropertyMock(return_value=mock_user)):
            text = "<@12345> hello <@!12345> world"
            stripped = oracle_bot._strip_mention(text)
            self.assertEqual(stripped, "hello  world")

    def test_status_text_short(self):
        text = "Hello world"
        self.assertEqual(oracle_bot._status_text(text), "Hello world")

    def test_status_text_truncate_at_newline(self):
        long_text = "line1\n" + ("x" * 2000) + "\nline3\nline4"
        truncated = oracle_bot._status_text(long_text)
        self.assertLessEqual(len(truncated), 1990)
        self.assertTrue(truncated.endswith("line4"))

    def test_format_activity_label(self):
        self.assertEqual(oracle_bot._format_activity_label(""), "")
        self.assertEqual(oracle_bot._format_activity_label("done"), "")
        self.assertEqual(oracle_bot._format_activity_label("generating"), "")
        self.assertEqual(oracle_bot._format_activity_label("thinking"), "_💭 Thinking..._")
        self.assertEqual(oracle_bot._format_activity_label("tool:run_command"), "_⚙️ running command..._")
        self.assertEqual(oracle_bot._format_activity_label("tool:read_file"), "_⚙️ reading file..._")
        self.assertEqual(oracle_bot._format_activity_label("tool:my_tool"), "_⚙️ my_tool..._")

    def test_format_streaming_status(self):
        # Empty text shows badge or thinking
        self.assertEqual(oracle_bot._format_streaming_status("", "thinking"), "_💭 Thinking..._")
        self.assertEqual(oracle_bot._format_streaming_status("", "tool:run_command"), "_⚙️ running command..._")
        self.assertEqual(oracle_bot._format_streaming_status("", ""), "_💭 Thinking..._")

        # Non-empty text with activity
        res = oracle_bot._format_streaming_status("Here is what I found", "tool:search_web")
        self.assertEqual(res, "Here is what I found\n\n_⚙️ searching web..._")

        # Non-empty text when generating / done (no badge)
        self.assertEqual(oracle_bot._format_streaming_status("Final text", "generating"), "Final text")
        self.assertEqual(oracle_bot._format_streaming_status("Final text", "done"), "Final text")

        # Long text with badge stays under 1990 chars
        long_text = "abc\n" * 500
        status_str = oracle_bot._format_streaming_status(long_text, "tool:run_command")
        self.assertLessEqual(len(status_str), 1990)
        self.assertTrue(status_str.endswith("_⚙️ running command..._"))

    def test_send_chunks_empty(self):
        res = asyncio.run(oracle_bot._send_chunks(MagicMock(), ""))
        self.assertEqual(res, [])


class TestLazyStatus(unittest.IsolatedAsyncioTestCase):
    async def test_lazy_status_flow(self):
        mock_channel = MagicMock()
        mock_sent_msg = MagicMock()
        mock_sent_msg.edit = AsyncMock()
        mock_channel.send = AsyncMock(return_value=mock_sent_msg)

        status = oracle_bot._LazyStatus(mock_channel)
        self.assertIsNone(status.msg)

        # First set should send
        await status.set("Initial text")
        mock_channel.send.assert_called_once_with("Initial text")
        self.assertEqual(status.msg, mock_sent_msg)

        # Second set should edit
        await status.set("Updated text")
        mock_sent_msg.edit.assert_called_once_with(content="Updated text")


class TestSessionStore(unittest.TestCase):
    def test_save_and_load_sessions(self):
        test_file = Path("/tmp/test_oracle_sessions.json")
        try:
            with patch("oracle_bot.SESSIONS_FILE", test_file):
                data = {"123": {"session_id": "sid-1", "last_active": 100.0}}
                oracle_bot.save_sessions(data)
                loaded = oracle_bot.load_sessions()
                self.assertEqual(loaded, data)
        finally:
            if test_file.exists():
                test_file.unlink()


class TestChannelLocks(unittest.TestCase):
    def test_lock_for_channel(self):
        lock1 = oracle_bot._lock_for("chan-1")
        lock2 = oracle_bot._lock_for("chan-1")
        lock3 = oracle_bot._lock_for("chan-2")
        self.assertIs(lock1, lock2)
        self.assertIsNot(lock1, lock3)


class TestBotDispatchAndRouting(unittest.IsolatedAsyncioTestCase):
    async def test_dispatch_flow(self):
        mock_backend = MagicMock(spec=BaseAIBackend)
        mock_backend.stream_turn = AsyncMock(
            return_value=BackendResult(
                result="Hello user!",
                session_id="new-session-789",
                usage={"total_tokens": 100},
            )
        )
        mock_backend.get_context_fraction.return_value = 0.1
        mock_backend.mirror_session = MagicMock()

        mock_channel = MagicMock()
        mock_msg = MagicMock()
        mock_msg.id = 99999
        mock_channel.send = AsyncMock(return_value=mock_msg)

        oracle_bot.sessions.clear()
        with patch.object(oracle_bot, "ai_backend", mock_backend), \
             patch("oracle_bot.save_sessions"):
            await oracle_bot._dispatch(mock_channel, "hello", None, "chan-100")

        self.assertIn("chan-100", oracle_bot.sessions)
        self.assertEqual(oracle_bot.sessions["chan-100"]["session_id"], "new-session-789")
        mock_channel.send.assert_called()


class TestPresenceManagement(unittest.IsolatedAsyncioTestCase):
    def test_format_status_activity(self):
        mock_backend = MagicMock()
        mock_backend.name = "agy (gemini-3.7-flash-high)"
        with patch.object(oracle_bot, "ai_backend", mock_backend):
            with patch.dict(oracle_bot.sessions, {}, clear=True):
                self.assertEqual(oracle_bot._format_status_activity(), "agy (gemini-3.7-flash-high) · 0 sessions")
            with patch.dict(oracle_bot.sessions, {"c1": {}}, clear=True):
                self.assertEqual(oracle_bot._format_status_activity(), "agy (gemini-3.7-flash-high) · 1 session")
            with patch.dict(oracle_bot.sessions, {"c1": {}, "c2": {}}, clear=True):
                self.assertEqual(oracle_bot._format_status_activity(), "agy (gemini-3.7-flash-high) · 2 sessions")

    async def test_update_presence_online(self):
        with patch.object(oracle_bot.bot, "change_presence", new_callable=AsyncMock) as mock_presence, \
             patch.object(oracle_bot, "_quota_reset_at", 0.0), \
             patch.dict(oracle_bot.sessions, {"c1": {}}, clear=True):
            await oracle_bot._update_presence()
            mock_presence.assert_called_once()
            call_kwargs = mock_presence.call_args[1]
            self.assertEqual(call_kwargs["status"], oracle_bot.discord.Status.online)
            self.assertIn("1 session", call_kwargs["activity"].name)

    async def test_update_presence_quota_guarded(self):
        future_time = time.time() + 1000
        with patch.object(oracle_bot.bot, "change_presence", new_callable=AsyncMock) as mock_presence, \
             patch.object(oracle_bot, "_quota_reset_at", future_time):
            await oracle_bot._update_presence()
            mock_presence.assert_not_called()

    async def test_on_ready_no_greeting_dm(self):
        mock_owner = MagicMock()
        mock_dm = MagicMock()
        mock_dm.send = AsyncMock()
        mock_owner.create_dm = AsyncMock(return_value=mock_dm)

        mock_app = MagicMock()
        mock_app.owner = mock_owner

        mock_backend = MagicMock()
        mock_backend.startup_test = AsyncMock(return_value=BackendResult(success=True, session_id="s-1"))

        with patch.object(oracle_bot.bot, "application_info", AsyncMock(return_value=mock_app)), \
             patch.object(oracle_bot, "ai_backend", mock_backend), \
             patch.object(oracle_bot, "_update_presence", new_callable=AsyncMock) as mock_update_pres, \
             patch.object(oracle_bot, "_resume_interrupted", new_callable=AsyncMock), \
             patch.object(oracle_bot, "_catch_up_offline_messages", new_callable=AsyncMock) as mock_catchup:
            await oracle_bot.on_ready()
            mock_update_pres.assert_called_once_with(oracle_bot.discord.Status.online)
            mock_catchup.assert_called_once()
            mock_dm.send.assert_not_called()


class TestImageAndAttachmentFeatures(unittest.IsolatedAsyncioTestCase):
    def test_extract_image_attachments_all_formats(self):
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".png") as f1, \
             tempfile.NamedTemporaryFile(suffix=".jpg") as f2, \
             tempfile.NamedTemporaryFile(suffix=".webp") as f3:
            
            raw_text = (
                f"Here are the options:\n"
                f"![Forerunner Sphere]({f1.name})\n"
                f"[ARTIFACT: test_avatar]\n"
                f"Path: file://{f2.name}\n"
                f"<image>{f3.name}</image>\n"
                f"[attachment: {f1.name}]\n"
                f"Check out this standalone path:\n"
                f"{f2.name}\n"
                f"And Path: {f3.name}\n"
                f"Final conclusion."
            )
            cleaned, found = oracle_bot._extract_image_attachments(raw_text)
            self.assertIn("**Forerunner Sphere**", cleaned)
            self.assertNotIn("ARTIFACT:", cleaned)
            self.assertIn("Final conclusion.", cleaned)
            self.assertEqual(len(found), 3)  # f1, f2, f3 deduplicated
            found_str = [str(p.resolve()) for p in found]
            self.assertIn(str(Path(f1.name).resolve()), found_str)
            self.assertIn(str(Path(f2.name).resolve()), found_str)
            self.assertIn(str(Path(f3.name).resolve()), found_str)

    async def test_on_message_inbound_attachment(self):
        mock_msg = MagicMock()
        mock_msg.author = MagicMock()
        mock_msg.author.bot = False
        mock_msg.author.id = 123456789012345678  # allowed
        mock_msg.channel = MagicMock(spec=oracle_bot.discord.DMChannel)
        mock_msg.channel.id = 987654321
        mock_msg.content = "What is this image?"
        
        mock_att = MagicMock()
        mock_att.filename = "homelab_rack.png"
        mock_att.size = 1024
        mock_att.save = AsyncMock()
        mock_msg.attachments = [mock_att]
        mock_msg.reference = None

        with patch.object(oracle_bot, "ALLOWED_IDS", {123456789012345678}), \
             patch("oracle_bot.save_sessions"), \
             patch.object(oracle_bot, "_dispatch_with_reactions", new_callable=AsyncMock) as mock_dispatch:
            await oracle_bot.on_message(mock_msg)
            mock_att.save.assert_called_once()
            mock_dispatch.assert_called_once()
            called_prompt = mock_dispatch.call_args[0][2]
            self.assertIn("What is this image?", called_prompt)
            self.assertIn("[Inbound Attachments]", called_prompt)
            self.assertIn("homelab_rack.png", called_prompt)

    async def test_on_message_auto_stale_new_session(self):
        mock_msg = MagicMock()
        mock_msg.author = MagicMock()
        mock_msg.author.bot = False
        mock_msg.author.id = 123456789012345678
        mock_msg.channel = MagicMock(spec=oracle_bot.discord.DMChannel)
        mock_msg.channel.id = 987654321
        mock_msg.content = "What was that task again?"
        mock_msg.attachments = []
        mock_msg.reference = None

        chan_id = "987654321"
        old_time = time.time() - (4 * 86400)  # 4 days ago (> 3 days stale threshold)
        oracle_bot.sessions[chan_id] = {
            "session_id": "old-session-12345678",
            "last_active": old_time,
            "started_at": old_time,
            "pending_prompt": None,
            "msg_ids": [],
        }

        with patch.object(oracle_bot, "ALLOWED_IDS", {123456789012345678}), \
             patch("oracle_bot.save_sessions"), \
             patch.object(oracle_bot, "_dispatch_with_reactions", new_callable=AsyncMock) as mock_dispatch:
            await oracle_bot.on_message(mock_msg)
            mock_dispatch.assert_called_once()
            call_args = mock_dispatch.call_args[0]
            # Must dispatch with fresh session (None)
            self.assertIsNone(call_args[3])
            # Must contain session context referencing previous session
            self.assertIn("old-sess", call_args[2])
            self.assertIn("Session Context", call_args[2])
            # Must store previous session info in sessions dict
            self.assertIsNotNone(oracle_bot.sessions[chan_id].get("previous_session"))
            self.assertEqual(oracle_bot.sessions[chan_id]["previous_session"]["session_id"], "old-session-12345678")

    async def test_on_message_reload_session(self):
        mock_msg = MagicMock()
        mock_msg.author = MagicMock()
        mock_msg.author.bot = False
        mock_msg.author.id = 123456789012345678
        mock_msg.channel = MagicMock(spec=oracle_bot.discord.DMChannel)
        mock_msg.channel.id = 987654321
        mock_msg.channel.send = AsyncMock()
        mock_msg.content = "/reload"
        mock_msg.attachments = []
        mock_msg.reference = None

        chan_id = "987654321"
        oracle_bot.sessions[chan_id] = {
            "session_id": "current-session-abc",
            "last_active": time.time(),
            "started_at": time.time(),
            "pending_prompt": None,
            "msg_ids": [],
            "previous_session": {
                "session_id": "prev-session-xyz",
                "last_active": time.time() - 1000,
                "started_at": time.time() - 2000,
            }
        }

        with patch.object(oracle_bot, "ALLOWED_IDS", {123456789012345678}), \
             patch("oracle_bot.save_sessions"):
            await oracle_bot.on_message(mock_msg)
            self.assertEqual(oracle_bot.sessions[chan_id]["session_id"], "prev-session-xyz")
            self.assertEqual(oracle_bot.sessions[chan_id]["previous_session"]["session_id"], "current-session-abc")
            mock_msg.channel.send.assert_called_once()
            self.assertIn("Reloaded previous session", mock_msg.channel.send.call_args[0][0])


class TestOfflineMessageCatchup(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.test_sessions_file = Path(self.tmp_dir.name) / "sessions.json"
        self._sessions_patch = patch.object(oracle_bot, "SESSIONS_FILE", self.test_sessions_file)
        self._sessions_patch.start()
        oracle_bot.sessions.clear()
        oracle_bot._processed_msg_ids.clear()

    def tearDown(self):
        self._sessions_patch.stop()
        self.tmp_dir.cleanup()
        oracle_bot.sessions.clear()
        oracle_bot._processed_msg_ids.clear()

    def test_is_sent_before_startup(self):
        now = oracle_bot._startup_time
        msg_before = MagicMock()
        msg_before.created_at = now - timedelta(minutes=5)
        self.assertTrue(oracle_bot._is_sent_before_startup(msg_before))

        msg_after = MagicMock()
        msg_after.created_at = now + timedelta(minutes=5)
        self.assertFalse(oracle_bot._is_sent_before_startup(msg_after))

        msg_naive = MagicMock()
        msg_naive.created_at = (now - timedelta(minutes=5)).replace(tzinfo=None)
        self.assertTrue(oracle_bot._is_sent_before_startup(msg_naive))

        msg_none = MagicMock()
        msg_none.created_at = None
        self.assertTrue(oracle_bot._is_sent_before_startup(msg_none))

    async def test_catch_up_offline_messages_in_chronological_order(self):
        bot_user = MagicMock()
        bot_user.id = 999
        bot_user.bot = True

        owner_user = MagicMock()
        owner_user.id = 1111
        owner_user.bot = False

        m1 = MagicMock()
        m1.id = 100
        m1.author = bot_user
        m1.created_at = oracle_bot._startup_time - timedelta(minutes=10)
        m1.reactions = []

        m2 = MagicMock()
        m2.id = 200
        m2.author = owner_user
        m2.content = "offline prompt 1"
        m2.created_at = oracle_bot._startup_time - timedelta(minutes=5)
        m2.reactions = []

        m3 = MagicMock()
        m3.id = 300
        m3.author = owner_user
        m3.content = "offline prompt 2"
        m3.created_at = oracle_bot._startup_time - timedelta(minutes=2)
        m3.reactions = []

        # History is newest first: m3, m2, m1
        messages = [m3, m2, m1]

        def _history(limit=50):
            async def _gen():
                for m in messages:
                    yield m
            return _gen()

        mock_dm = MagicMock(spec=oracle_bot.discord.DMChannel)
        mock_dm.id = 12345
        mock_dm.history = MagicMock(side_effect=_history)

        mock_owner = MagicMock()
        mock_owner.id = 1111
        mock_owner.create_dm = AsyncMock(return_value=mock_dm)

        mock_app = MagicMock()
        mock_app.owner = mock_owner

        processed_order = []
        async def fake_on_message(msg):
            processed_order.append(msg.id)

        with patch.object(oracle_bot.bot, "application_info", AsyncMock(return_value=mock_app)), \
             patch.object(type(oracle_bot.bot), "user", new_callable=PropertyMock(return_value=bot_user)), \
             patch.object(oracle_bot, "ALLOWED_IDS", {1111}), \
             patch.object(oracle_bot, "on_message", side_effect=fake_on_message):
            await oracle_bot._catch_up_offline_messages()

        # Must process in chronological order (m2 first, then m3)
        self.assertEqual(processed_order, [200, 300])

    async def test_catch_up_stops_at_bot_message(self):
        bot_user = MagicMock()
        bot_user.id = 999
        bot_user.bot = True

        m1 = MagicMock()
        m1.id = 100
        m1.author = bot_user
        m1.created_at = oracle_bot._startup_time - timedelta(minutes=5)
        m1.reactions = []

        messages = [m1]

        def _history(limit=50):
            async def _gen():
                for m in messages:
                    yield m
            return _gen()

        mock_dm = MagicMock(spec=oracle_bot.discord.DMChannel)
        mock_dm.id = 12345
        mock_dm.history = MagicMock(side_effect=_history)

        mock_owner = MagicMock()
        mock_owner.id = 1111
        mock_owner.create_dm = AsyncMock(return_value=mock_dm)

        mock_app = MagicMock()
        mock_app.owner = mock_owner

        with patch.object(oracle_bot.bot, "application_info", AsyncMock(return_value=mock_app)), \
             patch.object(type(oracle_bot.bot), "user", new_callable=PropertyMock(return_value=bot_user)), \
             patch.object(oracle_bot, "ALLOWED_IDS", {1111}), \
             patch.object(oracle_bot, "on_message", new_callable=AsyncMock) as mock_on_message:
            await oracle_bot._catch_up_offline_messages()
            mock_on_message.assert_not_called()

    async def test_catch_up_skips_post_startup_bot_messages(self):
        bot_user = MagicMock()
        bot_user.id = 999
        bot_user.bot = True

        owner_user = MagicMock()
        owner_user.id = 1111
        owner_user.bot = False

        # m3: bot message sent at/after startup (e.g. restart announcement)
        m3 = MagicMock()
        m3.id = 300
        m3.author = bot_user
        m3.created_at = oracle_bot._startup_time + timedelta(seconds=2)
        m3.reactions = []

        # m2: user message sent while offline
        m2 = MagicMock()
        m2.id = 200
        m2.author = owner_user
        m2.created_at = oracle_bot._startup_time - timedelta(minutes=5)
        m2.reactions = []

        # m1: bot message sent before offline
        m1 = MagicMock()
        m1.id = 100
        m1.author = bot_user
        m1.created_at = oracle_bot._startup_time - timedelta(minutes=10)
        m1.reactions = []

        messages = [m3, m2, m1]

        def _history(limit=50):
            async def _gen():
                for m in messages:
                    yield m
            return _gen()

        mock_dm = MagicMock(spec=oracle_bot.discord.DMChannel)
        mock_dm.id = 12345
        mock_dm.history = MagicMock(side_effect=_history)

        mock_owner = MagicMock()
        mock_owner.id = 1111
        mock_owner.create_dm = AsyncMock(return_value=mock_dm)

        mock_app = MagicMock()
        mock_app.owner = mock_owner

        processed = []
        async def fake_on_message(msg):
            processed.append(msg.id)

        with patch.object(oracle_bot.bot, "application_info", AsyncMock(return_value=mock_app)), \
             patch.object(type(oracle_bot.bot), "user", new_callable=PropertyMock(return_value=bot_user)), \
             patch.object(oracle_bot, "ALLOWED_IDS", {1111}), \
             patch.object(oracle_bot, "on_message", side_effect=fake_on_message):
            await oracle_bot._catch_up_offline_messages()

        self.assertEqual(processed, [200])

    async def test_catch_up_stops_at_bot_reaction(self):
        owner_user = MagicMock()
        owner_user.id = 1111
        owner_user.bot = False

        rx = MagicMock()
        rx.me = True

        m1 = MagicMock()
        m1.id = 200
        m1.author = owner_user
        m1.reactions = [rx]

        messages = [m1]

        def _history(limit=50):
            async def _gen():
                for m in messages:
                    yield m
            return _gen()

        mock_dm = MagicMock(spec=oracle_bot.discord.DMChannel)
        mock_dm.id = 12345
        mock_dm.history = MagicMock(side_effect=_history)

        mock_owner = MagicMock()
        mock_owner.id = 1111
        mock_owner.create_dm = AsyncMock(return_value=mock_dm)

        mock_app = MagicMock()
        mock_app.owner = mock_owner

        with patch.object(oracle_bot.bot, "application_info", AsyncMock(return_value=mock_app)), \
             patch.object(oracle_bot, "ALLOWED_IDS", {1111}), \
             patch.object(oracle_bot, "on_message", new_callable=AsyncMock) as mock_on_message:
            await oracle_bot._catch_up_offline_messages()
            mock_on_message.assert_not_called()

    async def test_catch_up_stops_at_persisted_last_user_msg_id(self):
        owner_user = MagicMock()
        owner_user.id = 1111
        owner_user.bot = False

        oracle_bot.sessions["12345"] = {"last_user_msg_id": "200"}

        m1 = MagicMock()
        m1.id = 200
        m1.author = owner_user
        m1.reactions = []

        messages = [m1]

        def _history(limit=50):
            async def _gen():
                for m in messages:
                    yield m
            return _gen()

        mock_dm = MagicMock(spec=oracle_bot.discord.DMChannel)
        mock_dm.id = 12345
        mock_dm.history = MagicMock(side_effect=_history)

        mock_owner = MagicMock()
        mock_owner.id = 1111
        mock_owner.create_dm = AsyncMock(return_value=mock_dm)

        mock_app = MagicMock()
        mock_app.owner = mock_owner

        with patch.object(oracle_bot.bot, "application_info", AsyncMock(return_value=mock_app)), \
             patch.object(oracle_bot, "ALLOWED_IDS", {1111}), \
             patch.object(oracle_bot, "on_message", new_callable=AsyncMock) as mock_on_message:
            await oracle_bot._catch_up_offline_messages()
            mock_on_message.assert_not_called()

    async def test_on_message_deduplication_and_last_user_msg_id(self):
        mock_msg = MagicMock()
        mock_msg.id = 777
        mock_msg.author = MagicMock()
        mock_msg.author.bot = False
        mock_msg.author.id = 1111
        mock_msg.channel = MagicMock(spec=oracle_bot.discord.DMChannel)
        mock_msg.channel.id = 12345
        mock_msg.content = "Test message"
        mock_msg.attachments = []
        mock_msg.reference = None

        with patch.object(oracle_bot, "ALLOWED_IDS", {1111}), \
             patch.object(oracle_bot, "_dispatch_with_reactions", new_callable=AsyncMock) as mock_dispatch:
            # First call
            await oracle_bot.on_message(mock_msg)
            self.assertEqual(mock_dispatch.call_count, 1)
            self.assertIn(777, oracle_bot._processed_msg_ids)
            self.assertEqual(oracle_bot.sessions["12345"]["last_user_msg_id"], "777")

            # Duplicate call with same message ID
            await oracle_bot.on_message(mock_msg)
            # Should NOT dispatch again
            self.assertEqual(mock_dispatch.call_count, 1)


if __name__ == "__main__":
    unittest.main()
