#!/usr/bin/env python3
"""
Dominion Dispatch Manager — Unified cross-machine requests tool.
Handles scheduling, parsing, status, and execution of dispatches.
Adheres strictly to Dominion Constitution Article V schema and lifecycle.
Supports timezone-aware date/time triggers (e.g. ICT, IST, UTC).
"""
import argparse
import hashlib
import json
import logging
import os
import platform
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger("dominion.dispatch")

TIMEZONE_OFFSETS = {
    "ICT": 7.0,       # Indochina Time (Bangkok, Thailand)
    "BKK": 7.0,
    "THAILAND": 7.0,
    "IST": 5.5,       # Indian Standard Time (Delhi, India)
    "UTC": 0.0,
    "GMT": 0.0,
    "Z": 0.0,
    "EST": -5.0,
    "EDT": -4.0,
    "CST": -6.0,
    "CDT": -5.0,
    "MST": -7.0,
    "MDT": -6.0,
    "PST": -8.0,
    "PDT": -7.0,
    "SGT": 8.0,
    "HKT": 8.0,
    "JST": 9.0,
}


def find_default_dispatch_file() -> Path:
    env_file = os.environ.get("DISPATCH_FILE")
    if env_file:
        return Path(env_file)
    candidates = [
        Path(__file__).resolve().parent.parent / "DISPATCH.md",
        Path("/mnt/hdd/notes/Dominion/DISPATCH.md"),
        Path.home() / ".notes/Dominion/DISPATCH.md",
        Path.home() / ".ai/DISPATCH.md",
        Path.home() / ".ai/knowledge/DISPATCH.md",
    ]
    for c in candidates:
        if c.exists():
            return c
    return candidates[0]


def parse_trigger_datetime(trigger: str) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[datetime]]:
    """
    Parse a trigger string into (due_date, due_time, due_tz, due_datetime_utc).
    Handles dates ('YYYY-MM-DD'), times ('HH:MM'), and timezones ('ICT', 'IST', '+07:00', etc.).
    """
    if not trigger:
        return None, None, None, None

    date_m = re.search(r"(\d{4}-\d{2}-\d{2})", trigger)
    if not date_m:
        return None, None, None, None

    due_date = date_m.group(1)
    time_m = re.search(r"(\d{1,2}:\d{2}(?::\d{2})?)", trigger)
    due_time = None
    due_tz = None
    due_datetime_utc = None

    if time_m:
        raw_time = time_m.group(1)
        parts = raw_time.split(":")
        hh = int(parts[0])
        mm = int(parts[1])
        ss = int(parts[2]) if len(parts) > 2 else 0
        due_time = f"{hh:02d}:{mm:02d}"

        trailing = trigger[time_m.end():]
        offset_m = re.search(r"([+-]\d{1,2}:?\d{2})", trailing)
        tz_m = re.search(r"\b([A-Za-z]{2,8})\b", trailing)

        offset_hours = None
        if offset_m:
            raw_off = offset_m.group(1).replace(":", "")
            sign = 1 if raw_off[0] == "+" else -1
            off_h = int(raw_off[1:3])
            off_m = int(raw_off[3:5]) if len(raw_off) > 3 else 0
            offset_hours = sign * (off_h + off_m / 60.0)
            due_tz = offset_m.group(1)
        elif tz_m and tz_m.group(1).upper() in TIMEZONE_OFFSETS:
            due_tz = tz_m.group(1).upper()
            offset_hours = TIMEZONE_OFFSETS[due_tz]
        else:
            due_tz = "IST"
            offset_hours = 5.5

        tz_obj = timezone(timedelta(hours=offset_hours))
        local_dt = datetime(int(due_date[:4]), int(due_date[5:7]), int(due_date[8:10]), hh, mm, ss, tzinfo=tz_obj)
        due_datetime_utc = local_dt.astimezone(timezone.utc)

    return due_date, due_time, due_tz, due_datetime_utc


@dataclass
class Dispatch:
    id: str
    target: str
    title: str
    filed: str
    trigger: str
    due_date: Optional[str]  # ISO format YYYY-MM-DD
    what: str
    raw_block: str
    trigger_type: str = "date"  # "date" or "topic"
    topic: Optional[str] = None
    attachments: List[str] = field(default_factory=list)
    due_time: Optional[str] = None
    due_tz: Optional[str] = None
    due_datetime_utc: Optional[datetime] = None

    @property
    def is_due(self) -> bool:
        """Check if dispatch is due based on current date and time."""
        if self.trigger_type != "date" or not self.due_date:
            return False

        if self.due_datetime_utc:
            return datetime.now(timezone.utc) >= self.due_datetime_utc

        try:
            d = date.fromisoformat(self.due_date)
            return d <= date.today()
        except ValueError:
            return False

    def matches_target(self, target_name: str) -> bool:
        t = self.target.strip().lower()
        tn = target_name.strip().lower()
        return t == tn or tn in t or t in ("all", "any")

    def matches_topic(self, text: str) -> bool:
        """Check if the provided text mentions/touches on this dispatch's topic."""
        if self.trigger_type != "topic" or not self.topic:
            return False
        t_clean = self.topic.strip().lower()
        text_clean = text.lower()
        if t_clean in text_clean:
            return True
        words = [w for w in re.findall(r"\w+", t_clean) if len(w) >= 3]
        if words and all(w in text_clean for w in words):
            return True
        return False


def extract_attachments(block: str) -> List[str]:
    """Parse file paths ending in .img, .bin, .zip, .pdf, .tar.gz, etc., or explicitly marked attach/attachment."""
    found: List[str] = []

    explicit_m = re.findall(r"-\s+\*\*(?:attachment|attachments|attach):\*\*\s*([^\n]+)", block, re.IGNORECASE)
    for m in explicit_m:
        parts = re.split(r"[,;]\s*", m)
        for part in parts:
            clean = part.strip().strip("`'\"*")
            if clean and clean not in found:
                found.append(clean)

    ext_pattern = re.compile(
        r'(?:(?<=[\s"\'`\(\[])|^)((?:/[^\s"\'`\(\)]+|[A-Za-z0-9_.~/-]+)\.(?:img|bin|zip|pdf|tar\.gz|tgz|gz|png|jpe?g))\b',
        re.IGNORECASE
    )
    for match in ext_pattern.finditer(block):
        p = match.group(1).strip().strip("`'\",:;)*")
        if p and p not in found:
            found.append(p)

    inline_attach = re.findall(r"\battach(?:ment)?:\s*(?:\*\*)?\s*([^\s,;`'\"]+)", block, re.IGNORECASE)
    for p in inline_attach:
        clean = p.strip().strip("`'\",:;)*")
        if clean and clean not in found and "." in clean:
            found.append(clean)

    final_paths = []
    for p in found:
        if any(other != p and other.endswith("/" + p) for other in found):
            continue
        final_paths.append(p)

    return final_paths


def clean_dispatch_for_message(text: str) -> str:
    """Strip wikilinks and convert robotic dispatch instructions into natural assistant text."""
    if not text:
        return ""
    cleaned = re.sub(r"\[\[(?:[^\]|]+\|)?([^\]]+)\]\]", r"\1", text)
    cleaned = re.sub(
        r"^(?:Ask\s+(?:Piyush|the\s+sovereign|user)\s+(?:via\s+Discord\s+)?)(how|whether|if|about|on)?\s*",
        lambda m: f"Checking in on {m.group(1)} " if m.group(1) else "Checking in: ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\n*_(?:Reply\s+directly[^\n]*|\([^\n]*reply[^\n]*\))_\s*$", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


class DispatchManager:
    def __init__(self, dispatch_path: Optional[Path] = None, state_path: Optional[Path] = None, confirmed_path: Optional[Path] = None):
        self.dispatch_path = Path(dispatch_path or find_default_dispatch_file())
        default_ai_dir = self.dispatch_path.parent / ".ai"
        if not default_ai_dir.exists():
            default_ai_dir = Path.home() / ".ai"
        self.state_path = Path(state_path or (default_ai_dir / "dispatches_sent.json"))
        self.confirmed_path = Path(confirmed_path or (default_ai_dir / "dispatches_confirmed.json"))

    def load_state(self) -> Dict[str, Any]:
        if self.state_path.exists():
            try:
                return json.loads(self.state_path.read_text(encoding="utf-8"))
            except Exception as e:
                log.warning("Failed to load dispatch state %s: %s", self.state_path, e)
                return {}
        return {}

    def save_state(self, state: Dict[str, Any]) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
        except Exception as e:
            log.error("Failed to save dispatch state %s: %s", self.state_path, e)

    def is_dispatched(self, dispatch_id: str) -> bool:
        state = self.load_state()
        return dispatch_id in state

    def load_confirmed_state(self) -> Dict[str, Any]:
        if self.confirmed_path.exists():
            try:
                return json.loads(self.confirmed_path.read_text(encoding="utf-8"))
            except Exception as e:
                log.warning("Failed to load confirmed state %s: %s", self.confirmed_path, e)
                return {}
        return {}

    def save_confirmed_state(self, state: Dict[str, Any]) -> None:
        try:
            self.confirmed_path.parent.mkdir(parents=True, exist_ok=True)
            self.confirmed_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
        except Exception as e:
            log.error("Failed to save confirmed state %s: %s", self.confirmed_path, e)

    def is_confirmed(self, dispatch_id: str) -> bool:
        state = self.load_confirmed_state()
        return dispatch_id in state

    def mark_confirmed(self, dispatch: Dispatch, details: Optional[Dict[str, Any]] = None) -> None:
        state = self.load_confirmed_state()
        state[dispatch.id] = {
            "title": dispatch.title,
            "target": dispatch.target,
            "trigger": dispatch.trigger,
            "trigger_type": dispatch.trigger_type,
            "confirmed_at": datetime.now().isoformat(),
            **(details or {})
        }
        self.save_confirmed_state(state)
        log.info("Marked dispatch %s as confirmed", dispatch.id)

    def get_unconfirmed_for(self, target: str = "oracle") -> List[Dispatch]:
        pending = self.get_pending_for(target)
        confirmed_state = self.load_confirmed_state()
        return [d for d in pending if d.id not in confirmed_state and not self.is_dispatched(d.id)]

    def get_topic_dispatches_for(self, target: str = "oracle") -> List[Dispatch]:
        pending = self.get_pending_for(target)
        return [d for d in pending if d.trigger_type == "topic" and not self.is_dispatched(d.id)]

    def mark_dispatched(self, dispatch: Dispatch, channel_id: Optional[str] = None, message_id: Optional[int] = None) -> None:
        state = self.load_state()
        state[dispatch.id] = {
            "target": dispatch.target,
            "title": dispatch.title,
            "due_date": dispatch.due_date,
            "trigger": dispatch.trigger,
            "trigger_type": dispatch.trigger_type,
            "sent_at": datetime.now().isoformat(),
            "channel_id": channel_id,
            "message_id": message_id,
        }
        self.save_state(state)
        log.info("Marked dispatch %s as sent", dispatch.id)

        self.record_completion_in_changelog(dispatch)
        self.remove_dispatch(dispatch)

    def record_completion_in_changelog(self, dispatch: Dispatch) -> bool:
        changelog_path = self.dispatch_path.parent / "CHANGELOG.md"
        if not changelog_path.exists():
            log.warning("Changelog file does not exist: %s", changelog_path)
            return False

        try:
            content = changelog_path.read_text(encoding="utf-8")
            today_str = date.today().isoformat()
            trigger_info = f", due {dispatch.due_date}" if dispatch.due_date else (f", trigger: topic: {dispatch.topic}" if dispatch.topic else (f", trigger: {dispatch.trigger}" if dispatch.trigger else ""))
            filed_str = f"filed {dispatch.filed}" if dispatch.filed else "auto lane"

            entry = (
                f"## {today_str} — Auto dispatch delivered: {dispatch.title}\n\n"
                f"Routine act — auto lane dispatch completed by [[oracle]]:\n"
                f"- **Completed:** `→ {dispatch.target} — {dispatch.title}` ({filed_str}{trigger_info}). "
                f"Delivered to sovereign via Discord DM; request removed from `DISPATCH.md`.\n\n"
            )

            first_h2 = re.search(r"^##\s+", content, re.MULTILINE)
            if first_h2:
                idx = first_h2.start()
                new_content = content[:idx] + entry + content[idx:]
            else:
                new_content = content + "\n\n" + entry

            changelog_path.write_text(new_content, encoding="utf-8")
            log.info("Recorded completion of dispatch [%s] to %s", dispatch.id, changelog_path)
            return True
        except Exception as e:
            log.error("Failed to record completion to changelog %s: %s", changelog_path, e)
            return False

    def remove_dispatch(self, dispatch: Dispatch) -> bool:
        if not self.dispatch_path.exists():
            log.warning("Dispatch file does not exist: %s", self.dispatch_path)
            return False

        try:
            content = self.dispatch_path.read_text(encoding="utf-8")
            escaped_target = re.escape(dispatch.target)
            escaped_title = re.escape(dispatch.title)

            pattern = re.compile(
                rf"^###\s+→\s*{escaped_target}\s*[—–-]\s*{escaped_title}\b.*?(?=(?:\n###\s+→|\n##\s+|\Z))",
                re.MULTILINE | re.DOTALL
            )

            match = pattern.search(content)
            if match:
                start, end = match.span()
                new_content = content[:start] + content[end:]
                new_content = re.sub(r"\n{3,}", "\n\n", new_content).rstrip() + "\n"
                self.dispatch_path.write_text(new_content, encoding="utf-8")
                log.info("Removed dispatch [%s] (%s) from %s", dispatch.id, dispatch.title, self.dispatch_path)
                return True

            if dispatch.raw_block and dispatch.raw_block in content:
                new_content = content.replace(dispatch.raw_block, "")
                new_content = re.sub(r"\n{3,}", "\n\n", new_content).rstrip() + "\n"
                self.dispatch_path.write_text(new_content, encoding="utf-8")
                log.info("Removed dispatch [%s] via raw_block from %s", dispatch.id, self.dispatch_path)
                return True

            log.warning("Could not find dispatch [%s] (%s) in %s to remove", dispatch.id, dispatch.title, self.dispatch_path)
            return False
        except Exception as e:
            log.error("Failed to remove dispatch [%s] from %s: %s", dispatch.id, self.dispatch_path, e)
            return False

    def add_dispatch(
        self,
        target: str,
        title: str,
        trigger: str,
        what: str,
        filed_from: Optional[str] = None,
        attachments: Optional[List[str]] = None,
    ) -> Dispatch:
        """
        Schedule a new dispatch adhering to Dominion Constitution Article V schema.
        Appends cleanly under ## Pending in DISPATCH.md.
        """
        if not target or not title or not what:
            raise ValueError("target, title, and what are required to schedule a dispatch")

        today_str = date.today().isoformat()
        if not filed_from:
            node = platform.node().split(".")[0].lower()
            filed_from = node or "spartan"

        attachments = attachments or []
        attach_str = ""
        if attachments:
            clean_att = [a.strip() for a in attachments if a.strip()]
            if clean_att:
                attach_str = f"\n- **attach:** {', '.join(clean_att)}"

        new_entry = (
            f"### → {target} — {title}\n\n"
            f"- **filed:** {today_str}, from `{filed_from}`\n"
            f"- **trigger:** {trigger}\n"
            f"- **what:** {what}{attach_str}\n\n"
        )

        if not self.dispatch_path.exists():
            content = "# Dispatch — cross-machine requests\n\n## Pending\n\n" + new_entry
            self.dispatch_path.write_text(content, encoding="utf-8")
        else:
            content = self.dispatch_path.read_text(encoding="utf-8")
            pending_match = re.search(r"^##\s+Pending\s*$", content, re.MULTILINE)
            if pending_match:
                insert_idx = pending_match.end()
                new_content = content[:insert_idx] + "\n\n" + new_entry + content[insert_idx:].lstrip("\n")
            else:
                new_content = content.rstrip() + "\n\n## Pending\n\n" + new_entry
            self.dispatch_path.write_text(new_content, encoding="utf-8")

        dispatches = self.parse_dispatches()
        for d in dispatches:
            if d.target == target and d.title == title and d.filed.startswith(today_str):
                return d
        return dispatches[-1] if dispatches else None

    def parse_dispatches(self) -> List[Dispatch]:
        """Parse pending dispatches from DISPATCH.md."""
        if not self.dispatch_path.exists():
            log.warning("Dispatch file does not exist: %s", self.dispatch_path)
            return []

        try:
            content = self.dispatch_path.read_text(encoding="utf-8")
        except Exception as e:
            log.error("Failed to read %s: %s", self.dispatch_path, e)
            return []

        pending_match = re.search(r"^##\s+Pending\s*$", content, re.MULTILINE)
        if not pending_match:
            return []

        pending_text = content[pending_match.end():]
        next_h2 = re.search(r"^##\s+[^\n]+", pending_text, re.MULTILINE)
        if next_h2:
            pending_text = pending_text[:next_h2.start()]

        dispatches = []
        entry_pattern = re.compile(
            r"^###\s+→\s*([a-zA-Z0-9_\.-]+)\s*[—–-]\s*([^\n]+)",
            re.MULTILINE
        )

        matches = list(entry_pattern.finditer(pending_text))
        for i, match in enumerate(matches):
            target = match.group(1).strip()
            title = match.group(2).strip()
            start_pos = match.start()
            end_pos = matches[i + 1].start() if i + 1 < len(matches) else len(pending_text)
            block = pending_text[start_pos:end_pos].strip()

            filed_m = re.search(r"-\s+\*\*filed:\*\*\s*([^\n]+)", block, re.IGNORECASE)
            filed = filed_m.group(1).strip() if filed_m else ""

            trigger_m = re.search(r"-\s+\*\*(?:trigger|due|trigger\s*/\s*due):\*\*\s*([^\n]+)", block, re.IGNORECASE)
            trigger = trigger_m.group(1).strip() if trigger_m else ""

            trigger_type = "date"
            topic = None
            due_date = None
            due_time = None
            due_tz = None
            due_datetime_utc = None

            if trigger:
                topic_m = re.search(r"(?:^|[\s;,-])topic:\s*([^\n;]+)", trigger, re.IGNORECASE)
                if topic_m:
                    trigger_type = "topic"
                    topic = topic_m.group(1).strip()
                else:
                    due_date, due_time, due_tz, due_datetime_utc = parse_trigger_datetime(trigger)
                    if due_date:
                        trigger_type = "date"

            what_m = re.search(r"-\s+\*\*what:\*\*\s*(.+?)(?=\n-\s+\*\*|\Z)", block, re.DOTALL | re.IGNORECASE)
            what = what_m.group(1).strip() if what_m else ""

            attachments = extract_attachments(block)

            slug_seed = f"{target}:{title}:{filed}"
            disp_id = hashlib.sha256(slug_seed.encode("utf-8")).hexdigest()[:12]

            dispatches.append(Dispatch(
                id=disp_id,
                target=target,
                title=title,
                filed=filed,
                trigger=trigger,
                due_date=due_date,
                what=what,
                raw_block=block,
                trigger_type=trigger_type,
                topic=topic,
                attachments=attachments,
                due_time=due_time,
                due_tz=due_tz,
                due_datetime_utc=due_datetime_utc,
            ))

        return dispatches

    def get_pending_for(self, target: str = "oracle") -> List[Dispatch]:
        all_d = self.parse_dispatches()
        return [d for d in all_d if d.matches_target(target)]

    def get_due_for(self, target: str = "oracle", ignore_already_sent: bool = True) -> List[Dispatch]:
        pending = self.get_pending_for(target)
        due = [d for d in pending if d.is_due]
        if ignore_already_sent:
            due = [d for d in due if not self.is_dispatched(d.id)]
        return due

    def format_discord_message(self, dispatch: Dispatch) -> str:
        clean_what = clean_dispatch_for_message(dispatch.what)
        if clean_what:
            return clean_what

        clean_title = clean_dispatch_for_message(dispatch.title)
        clean_title = re.sub(r"\s*via\s+Discord\s*", " ", clean_title, flags=re.IGNORECASE).strip()
        return clean_title


_manager = DispatchManager()

def get_due_oracle_dispatches(dispatch_file: Optional[Path] = None) -> List[Dispatch]:
    mgr = DispatchManager(dispatch_path=dispatch_file) if dispatch_file else _manager
    return mgr.get_due_for("oracle", ignore_already_sent=True)

def mark_oracle_dispatch_sent(dispatch: Dispatch, channel_id: Optional[str] = None, message_id: Optional[int] = None, state_path: Optional[Path] = None) -> None:
    mgr = DispatchManager(state_path=state_path) if state_path else _manager
    mgr.mark_dispatched(dispatch, channel_id=channel_id, message_id=message_id)


def main():
    parser = argparse.ArgumentParser(description="Dominion Dispatch Manager — Cross-machine requests tool")
    parser.add_argument("action", choices=["list", "due", "show", "add", "schedule"], default="list", nargs="?")
    parser.add_argument("--target", default="oracle", help="Target machine or service (default: oracle)")
    parser.add_argument("--title", help="Dispatch title")
    parser.add_argument("--trigger", help="Dispatch trigger condition (e.g. '2026-12-05 06:00 ICT' or 'topic: foo')")
    parser.add_argument("--what", help="Full description of the dispatch task")
    parser.add_argument("--from-node", "--from", dest="from_node", help="Source node/device ID (defaults to current hostname)")
    parser.add_argument("--attach", nargs="*", default=[], help="Attachments (file paths)")
    parser.add_argument("--id", help="Dispatch ID for 'show' action")
    parser.add_argument("--file", help="Custom DISPATCH.md path")
    args = parser.parse_args()

    dm = DispatchManager(dispatch_path=Path(args.file) if args.file else None)

    if args.action in ("add", "schedule"):
        if not args.title or not args.trigger or not args.what:
            print("Error: --title, --trigger, and --what are required for 'add/schedule'", file=sys.stderr)
            sys.exit(1)
        dispatch = dm.add_dispatch(
            target=args.target,
            title=args.title,
            trigger=args.trigger,
            what=args.what,
            filed_from=args.from_node,
            attachments=args.attach,
        )
        print(f"Scheduled dispatch: [{dispatch.id}] → {dispatch.target}: {dispatch.title}")
        print(f"  Trigger: {dispatch.trigger}")
        if dispatch.due_datetime_utc:
            print(f"  Due (UTC): {dispatch.due_datetime_utc.isoformat()}")
        return

    if args.action == "list":
        if args.target == "all":
            items = dm.parse_dispatches()
        else:
            items = dm.get_pending_for(args.target)
        print(f"Pending Dispatches ({len(items)}):")
        for idx, item in enumerate(items, 1):
            sent_tag = " [SENT]" if dm.is_dispatched(item.id) else ""
            if item.trigger_type == "topic":
                due_tag = f" (Topic: {item.topic})"
            elif item.due_time:
                due_tag = f" (Due: {item.due_date} {item.due_time} {item.due_tz or ''})"
            elif item.due_date:
                due_tag = f" (Due: {item.due_date})"
            else:
                due_tag = f" ({item.trigger})"
            att_tag = f" [Attach: {len(item.attachments)}]" if item.attachments else ""
            print(f" {idx}. [{item.id}] → {item.target}: {item.title}{due_tag}{sent_tag}{att_tag}")

    elif args.action == "due":
        target = "oracle" if args.target == "all" else args.target
        items = dm.get_due_for(target)
        print(f"Due Dispatches for {target} ({len(items)}):")
        for item in items:
            t_str = f"{item.due_date} {item.due_time}" if item.due_time else str(item.due_date)
            print(f" - [{item.id}] {item.title} (Due: {t_str})")

    elif args.action == "show":
        items = dm.parse_dispatches()
        matched = [i for i in items if i.id == args.id or (args.id and args.id.lower() in i.title.lower())]
        if not matched:
            print(f"No dispatch matching '{args.id}'")
            sys.exit(1)
        item = matched[0]
        print(dm.format_discord_message(item))


if __name__ == "__main__":
    main()
