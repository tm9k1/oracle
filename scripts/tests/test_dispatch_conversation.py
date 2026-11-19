"""
End-to-end sample conversation verification for Dominion dispatches via Oracle bot.
"""
import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, MagicMock, patch

import oracle_bot
from backends import BackendResult, BaseAIBackend
from dispatch_manager import Dispatch, DispatchManager


TEST_DISPATCH_CONTENT = """# Dispatch — cross-machine requests

## Pending

### → oracle — check in on Contrite Witness de-Googled setup via Discord (~1 week out)

- **filed:** 2026-09-24, from `infinity`, at the sovereign's ask (*"ask me how it's going.. ask me a week from now via discord"*).
- **trigger / due:** ~2026-10-01 (one week after the 2026-09-24 de-Googling session).
- **what:** Ask user via Discord how [[contrite-witness]] is holding up under daily use:
  1. Real-world battery life & screen-on endurance (with RAM Plus off, Wi-Fi scanning off, AOD Tap-to-Show, and telemetry stripped).
  2. Background sync & notification reliability (Syncthing, Immich photo backups, WhatsApp, Slack, and Duo Mobile 2FA approvals).
  3. General system smoothness and whether any banking app or service showed regressions.
"""


class TestDispatchConversation(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = TemporaryDirectory()
        self.dispatch_file = Path(self.temp_dir.name) / "DISPATCH.md"
        self.changelog_file = Path(self.temp_dir.name) / "CHANGELOG.md"
        self.changelog_file.write_text("# Changelog\n\n## 2026-09-24 — Prior\n\n- Prior note\n", encoding="utf-8")
        self.state_file = Path(self.temp_dir.name) / "dispatches_sent.json"
        self.dispatch_file.write_text(TEST_DISPATCH_CONTENT, encoding="utf-8")

        self.manager = DispatchManager(
            dispatch_path=self.dispatch_file,
            state_path=self.state_file
        )

    async def asyncTearDown(self):
        self.temp_dir.cleanup()

    async def test_full_dispatch_conversation_flow(self):
        """
        Verify complete dispatch lifecycle:
        1. Query /dispatch list command.
        2. Proactively deliver dispatch via /dispatch send.
        3. User replies in Discord with status report.
        4. AI backend processes user reply and responds with analysis.
        """
        mock_channel = MagicMock(spec=oracle_bot.discord.DMChannel)
        mock_channel.id = 123456789
        sent_messages = []

        async def fake_send(content=None, **kwargs):
            m = MagicMock()
            m.id = len(sent_messages) + 1000
            m.content = content
            m.author = oracle_bot.bot.user
            sent_messages.append(m)
            return m

        mock_channel.send = AsyncMock(side_effect=fake_send)

        # 1. Test /dispatch list
        with patch("oracle_bot.DispatchManager", return_value=self.manager):
            await oracle_bot._handle_dispatch_command(mock_channel, "/dispatch list")

        self.assertTrue(len(sent_messages) >= 1)
        list_msg = sent_messages[-1].content
        self.assertIn("Dominion Pending Dispatches", list_msg)
        self.assertIn("Contrite Witness", list_msg)

        # Mock AI backend for synthesis and reply
        mock_backend = MagicMock(spec=BaseAIBackend)
        mock_backend.name = "agy (gemini-3.8-flash-high)"
        mock_backend.run_turn = AsyncMock(
            return_value=BackendResult(
                result="Hey Piyush, checking in on the Contrite Witness setup — how has daily battery life and sync been holding up?",
                session_id="sample-conv-sess-123",
                usage={"total_tokens": 40}
            )
        )
        mock_backend.stream_turn = AsyncMock(
            return_value=BackendResult(
                result=(
                    "Glad to hear the S23 optimizations are holding up! "
                    "The 7.5h SOT confirms disabling RAM Plus and background Wi-Fi scanning made a measurable difference. "
                    "I will log this update into Dominion under contrite-witness."
                ),
                session_id="sample-conv-sess-123",
                usage={"total_tokens": 150}
            )
        )
        mock_backend.get_context_fraction.return_value = 0.1
        mock_backend.mirror_session = MagicMock()

        # 2. Trigger dispatch delivery
        with patch("oracle_bot.DispatchManager", return_value=self.manager), \
             patch.object(oracle_bot, "ai_backend", mock_backend):
            await oracle_bot._handle_dispatch_command(mock_channel, "/dispatch send contrite")

        dispatch_msg = sent_messages[-1]
        self.assertNotIn("Dominion Dispatch", dispatch_msg.content)
        self.assertNotIn("[[", dispatch_msg.content)
        self.assertIn("Contrite Witness", dispatch_msg.content)
        self.assertIn("battery life", dispatch_msg.content)
        self.assertEqual(len(self.manager.get_pending_for("oracle")), 0)
        self.assertIn("Auto dispatch delivered:", self.changelog_file.read_text(encoding="utf-8"))

        # 3. Simulate Sovereign replying to this dispatch message
        user_reply = MagicMock(spec=oracle_bot.discord.Message)
        user_reply.author = MagicMock()
        user_reply.author.id = 123456789012345678
        user_reply.author.bot = False
        user_reply.channel = mock_channel
        user_reply.content = (
            "Battery life has been amazing! Getting 7.5 hours SOT. "
            "Syncthing and Immich backups run instantly in the background without delay. "
            "No banking app issues either."
        )
        user_reply.reference = MagicMock()
        user_reply.reference.message_id = dispatch_msg.id
        mock_channel.fetch_message = AsyncMock(return_value=dispatch_msg)

        with patch.object(oracle_bot, "ALLOWED_IDS", {123456789012345678}), \
             patch.object(oracle_bot, "ai_backend", mock_backend), \
             patch("oracle_bot.save_sessions"), \
             patch("oracle_bot._react"), \
             patch("oracle_bot._react_done"):
            await oracle_bot.on_message(user_reply)

        # 4. Verify AI response was sent back to the user
        self.assertTrue(len(sent_messages) >= 3)
        final_reply = sent_messages[-1].content
        self.assertIn("S23 optimizations", final_reply)
        self.assertIn("7.5h SOT", final_reply)

        # Verify backend received the context of the dispatch
        call_prompt = mock_backend.stream_turn.call_args.kwargs.get("prompt", "")
        self.assertIn("Battery life has been amazing", call_prompt)
        self.assertIn("Replying to Oracle", call_prompt)
        self.assertNotIn("Dominion Dispatch", call_prompt)

    async def test_topic_dispatch_conversation_flow(self):
        """Verify that touching a topic in conversation fires the topic dispatch."""
        topic_dispatch_content = (
            "# Dispatch\n\n## Pending\n\n"
            "### → oracle — Inquire about homelab rack setup\n\n"
            "- **filed:** 2026-11-01, from infinity\n"
            "- **trigger:** topic: homelab rack\n"
            "- **what:** Check cable management progress.\n"
        )
        self.dispatch_file.write_text(topic_dispatch_content, encoding="utf-8")
        manager = DispatchManager(dispatch_path=self.dispatch_file, state_path=self.state_file)

        mock_channel = MagicMock(spec=oracle_bot.discord.DMChannel)
        mock_channel.id = 987654321
        sent_messages = []

        async def fake_send(content=None, **kwargs):
            m = MagicMock()
            m.id = len(sent_messages) + 2000
            m.content = content
            sent_messages.append(m)
            return m

        mock_channel.send = AsyncMock(side_effect=fake_send)

        mock_backend = MagicMock(spec=BaseAIBackend)
        mock_backend.name = "agy (gemini-3.8-flash-high)"
        mock_backend.stream_turn = AsyncMock(
            return_value=BackendResult(
                result="Cable management is coming along nicely!",
                session_id="topic-sess-456",
                usage={"total_tokens": 50}
            )
        )
        mock_backend.get_context_fraction.return_value = 0.1
        mock_backend.mirror_session = MagicMock()

        user_msg = MagicMock(spec=oracle_bot.discord.Message)
        user_msg.author = MagicMock()
        user_msg.author.id = 123456789012345678
        user_msg.author.bot = False
        user_msg.channel = mock_channel
        user_msg.content = "I spent some time on the homelab rack today."
        user_msg.reference = None

        with patch("oracle_bot.DispatchManager", return_value=manager), \
             patch.object(oracle_bot, "ALLOWED_IDS", {123456789012345678}), \
             patch.object(oracle_bot, "ai_backend", mock_backend), \
             patch("oracle_bot.save_sessions"), \
             patch("oracle_bot._react"), \
             patch("oracle_bot._react_done"):
            await oracle_bot.on_message(user_msg)

        # Topic context must be injected into prompt
        call_prompt = mock_backend.stream_turn.call_args.kwargs.get("prompt", "")
        self.assertIn("homelab rack", call_prompt)
        self.assertIn("Check cable management progress", call_prompt)

        # Dispatch should be marked sent and removed from DISPATCH.md
        self.assertEqual(len(manager.get_topic_dispatches_for("oracle")), 0)
        self.assertNotIn("homelab rack", self.dispatch_file.read_text(encoding="utf-8"))
        changelog = self.changelog_file.read_text(encoding="utf-8")
        self.assertIn("Auto dispatch delivered: Inquire about homelab rack setup", changelog)


if __name__ == "__main__":
    unittest.main()
