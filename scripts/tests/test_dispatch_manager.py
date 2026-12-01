"""
Unit and functional tests for Dominion Dispatch Manager.
"""
import json
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    from dispatch_manager import Dispatch, DispatchManager, parse_trigger_datetime, extract_attachments
except ImportError:
    from dispatch import Dispatch, DispatchManager, parse_trigger_datetime, extract_attachments


SAMPLE_DISPATCH_MD_TEMPLATE = """# Dispatch — cross-machine requests

## Pending

### → oracle — check in on Contrite Witness de-Googled setup via Discord (~1 week out)

- **filed:** 2026-09-24, from `infinity`, at the sovereign's ask (*"ask me how it's going"*).
- **trigger / due:** ~{future_date} (one week out).
- **what:** Ask user via Discord how [[contrite-witness]] is holding up under daily use:
  1. Real-world battery life & screen-on endurance.
  2. Background sync & notification reliability.

### → requiem — capture the facts the ETERNITY migration needs (read-only, ~20 min)

- **filed:** 2026-07-30, from `hb4okhz`.
- **what:** record into Dominion.

### → oracle — immediate test dispatch

- **filed:** 2026-09-24, from `infinity`.
- **trigger / due:** {past_date} (already past).
- **what:** This is an immediate test.
"""


class TestDispatchManager(unittest.TestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.dispatch_file = Path(self.temp_dir.name) / "DISPATCH.md"
        self.changelog_file = Path(self.temp_dir.name) / "CHANGELOG.md"
        self.changelog_file.write_text("# Changelog\n\n## 2026-09-24 — Prior entry\n\n- Existing item\n", encoding="utf-8")
        self.state_file = Path(self.temp_dir.name) / "dispatches_sent.json"
        self.future_date = (date.today() + timedelta(days=7)).isoformat()
        self.past_date = (date.today() - timedelta(days=4)).isoformat()
        content = SAMPLE_DISPATCH_MD_TEMPLATE.format(
            future_date=self.future_date,
            past_date=self.past_date
        )
        self.dispatch_file.write_text(content, encoding="utf-8")
        self.manager = DispatchManager(
            dispatch_path=self.dispatch_file,
            state_path=self.state_file
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_parse_dispatches(self):
        dispatches = self.manager.parse_dispatches()
        self.assertEqual(len(dispatches), 3)

        d1 = dispatches[0]
        self.assertEqual(d1.target, "oracle")
        self.assertIn("Contrite Witness", d1.title)
        self.assertEqual(d1.due_date, self.future_date)
        self.assertIn("battery life", d1.what)

        d2 = dispatches[1]
        self.assertEqual(d2.target, "requiem")
        self.assertIsNone(d2.due_date)

    def test_get_pending_for(self):
        oracle_dispatches = self.manager.get_pending_for("oracle")
        self.assertEqual(len(oracle_dispatches), 2)
        requiem_dispatches = self.manager.get_pending_for("requiem")
        self.assertEqual(len(requiem_dispatches), 1)

    def test_get_due_for(self):
        due_dispatches = self.manager.get_due_for("oracle")
        self.assertEqual(len(due_dispatches), 1)
        self.assertEqual(due_dispatches[0].title, "immediate test dispatch")

    def test_mark_dispatched_and_state_persistence(self):
        due = self.manager.get_due_for("oracle")
        self.assertEqual(len(due), 1)
        item = due[0]

        self.assertFalse(self.manager.is_dispatched(item.id))
        self.manager.mark_dispatched(item, channel_id="dm-1234", message_id=5678)
        self.assertTrue(self.manager.is_dispatched(item.id))

        due_after = self.manager.get_due_for("oracle")
        self.assertEqual(len(due_after), 0)

        pending = self.manager.get_pending_for("oracle")
        self.assertEqual(len(pending), 1)
        self.assertNotIn("immediate test dispatch", self.dispatch_file.read_text(encoding="utf-8"))

        changelog_content = self.changelog_file.read_text(encoding="utf-8")
        self.assertIn("Auto dispatch delivered: immediate test dispatch", changelog_content)
        self.assertIn("Completed:", changelog_content)

    def test_format_discord_message(self):
        dispatches = self.manager.parse_dispatches()
        msg = self.manager.format_discord_message(dispatches[0])
        self.assertNotIn("Dominion Dispatch", msg)
        self.assertNotIn("[[", msg)
        self.assertNotIn("]]", msg)
        self.assertNotIn("oracle ·", msg)
        self.assertIn("battery life", msg)
        self.assertIn("contrite-witness", msg)

    def test_extract_attachments(self):
        sample_block = """### → oracle — Test firmware update
- **what:** Send /home/tm9k1/HIFIEC90.IMG (~5.2 MB) and /var/log/backup.zip to user.
- **attach:** /tmp/manual.pdf
"""
        attachments = extract_attachments(sample_block)
        self.assertIn("/home/tm9k1/HIFIEC90.IMG", attachments)
        self.assertIn("/var/log/backup.zip", attachments)
        self.assertIn("/tmp/manual.pdf", attachments)

    def test_topic_trigger_parsing_and_matching(self):
        topic_md = """# Dispatch
## Pending
### → oracle — Discuss homelab rack setup
- **filed:** 2026-11-01, from infinity
- **trigger:** topic: homelab rack
- **what:** Check in on 10GbE switch and cable management.
- **attachment:** /mnt/hdd/rack_layout.pdf
"""
        t_file = Path(self.temp_dir.name) / "TOPIC_DISPATCH.md"
        t_file.write_text(topic_md, encoding="utf-8")
        mgr = DispatchManager(dispatch_path=t_file, state_path=self.state_file)
        dispatches = mgr.parse_dispatches()
        self.assertEqual(len(dispatches), 1)
        d = dispatches[0]
        self.assertEqual(d.trigger_type, "topic")
        self.assertEqual(d.topic, "homelab rack")
        self.assertFalse(d.is_due)
        self.assertEqual(d.attachments, ["/mnt/hdd/rack_layout.pdf"])

        self.assertTrue(d.matches_topic("Hey Oracle, how is the homelab rack looking?"))
        self.assertTrue(d.matches_topic("I spent the afternoon cleaning the homelab and organized the rack"))
        self.assertFalse(d.matches_topic("What is the weather outside?"))

    def test_timezone_aware_trigger_parsing(self):
        d_date, d_time, d_tz, d_utc = parse_trigger_datetime("2026-12-05 06:00 ICT")
        self.assertEqual(d_date, "2026-12-05")
        self.assertEqual(d_time, "06:00")
        self.assertEqual(d_tz, "ICT")
        self.assertEqual(d_utc, datetime(2026, 12, 4, 23, 0, tzinfo=timezone.utc))

        # Thai 22:00 = IST 20:30 = UTC 15:00
        d_date2, d_time2, d_tz2, d_utc2 = parse_trigger_datetime("2026-12-02 22:00 ICT")
        self.assertEqual(d_date2, "2026-12-02")
        self.assertEqual(d_time2, "22:00")
        self.assertEqual(d_tz2, "ICT")
        self.assertEqual(d_utc2, datetime(2026, 12, 2, 15, 0, tzinfo=timezone.utc))

    def test_add_dispatch_programmatically(self):
        d = self.manager.add_dispatch(
            target="oracle",
            title="Programmatic Dispatch Test",
            trigger="2026-12-05 06:00 ICT",
            what="Verifying the add_dispatch contract works cleanly.",
            filed_from="spartan"
        )
        self.assertIsNotNone(d)
        self.assertEqual(d.title, "Programmatic Dispatch Test")
        self.assertEqual(d.due_time, "06:00")
        self.assertEqual(d.due_tz, "ICT")
        content = self.dispatch_file.read_text(encoding="utf-8")
        self.assertIn("### → oracle — Programmatic Dispatch Test", content)
        self.assertIn("from `spartan`", content)
        self.assertIn("- **trigger:** 2026-12-05 06:00 ICT", content)


if __name__ == "__main__":
    unittest.main()
