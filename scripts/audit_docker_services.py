#!/usr/bin/env python3
"""
Oracle Docker Services Version Auditor
Periodically checks deployed Docker services against upstream releases,
detects significant updates, breaking changes, and deprecations,
and reports actionable summaries to the sovereign via Discord.

Split into 2 monthly batches to minimize network calls and preserve AI quota:
  - Batch 1 (1st of month): Media stack, downloaders, and content tools.
  - Batch 2 (15th of month): Cloud, Home automation, productivity, and infrastructure.
"""
import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

AI_DIR = Path(os.environ.get("ORACLE_DIR") or Path(__file__).resolve().parent.parent)
STATE_DIR = Path(os.environ.get("ORACLE_STATE_DIR") or Path.home() / ".local" / "oracle")
STATE_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_PATH = AI_DIR / "config.json"
ENV_PATH = AI_DIR / ".env"
LOG_PATH = AI_DIR / "logs" / "docker_audit.log"
STATE_PATH = STATE_DIR / "docker_audit_state.json"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("docker_audit")


# ── Batch Definitions ────────────────────────────────────────────────────────

BATCHES = {
    1: {
        "name": "Media & Downloads (Batch 1)",
        "services": {
            "jellyfin": {"repo": "jellyfin/jellyfin", "display": "Jellyfin"},
            "jellyseerr": {"repo": "seerr-team/seerr", "display": "Seerr (Jellyseerr)"},
            "navidrome": {"repo": "navidrome/navidrome", "display": "Navidrome"},
            "feishin": {"repo": "jeffvli/feishin", "display": "Feishin"},
            "sonarr": {"repo": "Sonarr/Sonarr", "display": "Sonarr"},
            "radarr": {"repo": "Radarr/Radarr", "display": "Radarr"},
            "bazarr": {"repo": "morpheus65535/bazarr", "display": "Bazarr"},
            "qbittorrent": {"repo": "qbittorrent/qBittorrent", "display": "qBittorrent"},
            "pyload-ng": {"repo": "pyload/pyload", "display": "pyLoad"},
        },
    },
    2: {
        "name": "Core, Cloud, Home & Infra (Batch 2)",
        "services": {
            "immich_server": {"repo": "immich-app/immich", "display": "Immich Server"},
            "nextcloud": {"repo": "nextcloud/server", "display": "Nextcloud"},
            "vaultwarden": {"repo": "dani-garcia/vaultwarden", "display": "Vaultwarden"},
            "homeassistant": {"repo": "home-assistant/core", "display": "Home Assistant"},
            "authelia": {"repo": "authelia/authelia", "display": "Authelia"},
            "tailscale": {"repo": "tailscale/tailscale", "display": "Tailscale"},
            "headscale": {"repo": "juanfont/headscale", "display": "Headscale"},
            "pihole": {"repo": "pi-hole/pi-hole", "display": "Pi-hole"},
            "kuma": {"repo": "louislam/uptime-kuma", "display": "Uptime Kuma"},
            "dozzle": {"repo": "amir20/dozzle", "display": "Dozzle"},
            "grafana": {"repo": "grafana/grafana", "display": "Grafana"},
            "portainer": {"repo": "portainer/portainer", "display": "Portainer"},
        },
    },
}


def setup_file_logger():
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(LOG_PATH, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        log.addHandler(fh)
    except Exception as e:
        print(f"Warning: could not attach file handler to {LOG_PATH}: {e}", file=sys.stderr)


# ── Local Container Inspection ───────────────────────────────────────────────

def get_installed_version(container_name: str) -> Dict[str, str]:
    """Inspects the local running Docker container for version, image, and build metadata."""
    res = {"version": "unknown", "image": "unknown", "created": "unknown"}
    try:
        out = subprocess.check_output(
            ["docker", "inspect", container_name, "--format", "{{json .Config}}"],
            stderr=subprocess.DEVNULL,
        ).decode("utf-8")
        cfg = json.loads(out)
        res["image"] = cfg.get("Image", "unknown")
        labels = cfg.get("Labels") or {}

        ver = (
            labels.get("org.opencontainers.image.version")
            or labels.get("build_version")
            or labels.get("version")
        )
        if ver:
            # Clean up linuxserver format like 'Linuxserver.io version:- 12.4ubu2604-ls57...'
            m = re.search(r"version:?-?\s*([v\d\.]+)", ver, re.IGNORECASE)
            res["version"] = m.group(1) if m else ver.split("-")[0].replace("v", "").strip()
        else:
            # Check tag from image string
            img = res["image"]
            if ":" in img and not img.endswith(":latest") and not img.endswith(":stable"):
                tag = img.split(":")[-1]
                res["version"] = tag.replace("v", "")

        created = labels.get("org.opencontainers.image.created")
        if created:
            res["created"] = created[:10]
    except Exception as e:
        log.debug("Failed to inspect container %s: %s", container_name, e)
    return res


# ── Upstream Release Querying ────────────────────────────────────────────────

def get_upstream_release(repo: str) -> Optional[Dict[str, Any]]:
    """Queries GitHub Releases API for the latest release metadata."""
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(url, headers={"User-Agent": "Oracle-DockerAuditor/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read().decode("utf-8"))
            tag = data.get("tag_name", "").lstrip("v")
            body = data.get("body", "") or ""
            pub_date = (data.get("published_at") or "")[:10]
            return {
                "tag": tag,
                "name": data.get("name") or tag,
                "published_at": pub_date,
                "body": body[:2000],  # Truncate changelog to save memory
                "html_url": data.get("html_url", ""),
            }
    except Exception as e:
        log.warning("Could not fetch release for %s: %s", repo, e)
        return None


def clean_version(v: str) -> List[int]:
    """Extract integer version components for comparison."""
    nums = re.findall(r"\d+", v)
    return [int(n) for n in nums[:3]] if nums else [0]


def is_significant_upgrade(current: str, upstream: str) -> Tuple[bool, str]:
    """
    Returns (is_newer, upgrade_tier).
    upgrade_tier can be: 'major', 'minor', 'patch', or 'none'.
    """
    c_parts = clean_version(current)
    u_parts = clean_version(upstream)

    if not c_parts or not u_parts or current == "unknown":
        return (True, "notice")

    # Pad with zeros
    while len(c_parts) < 3:
        c_parts.append(0)
    while len(u_parts) < 3:
        u_parts.append(0)

    if u_parts[0] > c_parts[0]:
        return (True, "major")
    if u_parts[0] == c_parts[0] and u_parts[1] > c_parts[1]:
        return (True, "minor")
    if u_parts[0] == c_parts[0] and u_parts[1] == c_parts[1] and u_parts[2] > c_parts[2]:
        return (True, "patch")

    return (False, "none")


# ── AI Synthesis & Formatting ────────────────────────────────────────────────

def run_ai_synthesis(candidates: List[Dict[str, Any]]) -> str:
    """Uses the configured AI model (agy CLI) to synthesize breaking changes compactly."""
    agy_bin = shutil.which("agy") or str(Path.home() / ".local/bin/agy")
    if not os.path.exists(agy_bin):
        return ""

    prompt_data = []
    for c in candidates:
        prompt_data.append({
            "service": c["display"],
            "installed": c["installed"],
            "latest": c["upstream"],
            "tier": c["tier"],
            "release_notes_snippet": c.get("body", "")[:500],
        })

    prompt = (
        "You are Oracle, personal executive assistant. Review these Docker service updates.\n"
        "Filter strictly for items worth the operator's attention: BREAKING CHANGES, DEPRECATIONS, "
        "MIGRATION STEPS, or MAJOR NEW CAPABILITIES. Omit routine minor bugfixes.\n"
        "Format as 2-4 concise bullet points total. Terse, direct, personal assistant style.\n\n"
        f"Data:\n{json.dumps(prompt_data, indent=2)}"
    )

    try:
        res = subprocess.run(
            [agy_bin, "-p", prompt, "--model", "gemini-4-hydrogen-low"],
            capture_output=True,
            text=True,
            timeout=45,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception as e:
        log.warning("AI synthesis failed: %s", e)
    return ""


# ── Discord Delivery ─────────────────────────────────────────────────────────

def get_discord_token() -> str:
    token = os.environ.get("DISCORD_TOKEN")
    if token:
        return token
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            if line.startswith("DISCORD_TOKEN="):
                return line.split("=", 1)[1].strip()
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            return cfg.get("discord", {}).get("token", "")
        except Exception:
            pass
    return ""


def get_recipient_ids() -> List[str]:
    recipients = ["383632814181974016", "1199447208844599317"]  # Piyush tm9k1 & taskmasaala
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            if line.startswith("ALLOWED_USER_IDS="):
                ids = [i.strip() for i in line.split("=", 1)[1].split(",") if i.strip()]
                if ids:
                    return ids
    return recipients


def send_discord_dm(message: str) -> bool:
    token = get_discord_token()
    if not token or token.startswith("YOUR_"):
        log.warning("No valid DISCORD_TOKEN found to deliver update.")
        return False

    headers = {
        "Authorization": f"Bot {token}",
        "Content-Type": "application/json",
        "User-Agent": "Oracle-Bot",
    }
    recipient_ids = get_recipient_ids()
    sent_any = False

    for uid in recipient_ids:
        try:
            # 1. Open DM channel
            open_body = json.dumps({"recipient_id": uid}).encode("utf-8")
            req = urllib.request.Request(
                "https://discord.com/api/v10/users/@me/channels",
                data=open_body,
                headers=headers,
            )
            with urllib.request.urlopen(req, timeout=10) as r:
                dm_chan = json.loads(r.read().decode("utf-8"))
                chan_id = dm_chan.get("id")

            if chan_id:
                # 2. Send message
                msg_body = json.dumps({"content": message}).encode("utf-8")
                msg_req = urllib.request.Request(
                    f"https://discord.com/api/v10/channels/{chan_id}/messages",
                    data=msg_body,
                    headers=headers,
                )
                with urllib.request.urlopen(msg_req, timeout=10) as mr:
                    if mr.status in (200, 201):
                        sent_any = True
                        log.info("Delivered audit report to user %s", uid)
        except Exception as e:
            log.warning("Failed to deliver DM to user %s: %s", uid, e)

    return sent_any


# ── Core Audit Execution ─────────────────────────────────────────────────────

def audit_batch(batch_num: int, dry_run: bool = False, force_ai: bool = False) -> Dict[str, Any]:
    setup_file_logger()
    log.info("Starting Docker Services Version Audit (Batch %s)...", batch_num)

    batch_def = BATCHES.get(batch_num)
    if not batch_def:
        log.error("Unknown batch number: %s", batch_num)
        return {"status": "error", "message": f"Unknown batch {batch_num}"}

    services = batch_def["services"]
    results = []
    notable = []

    for c_name, meta in services.items():
        installed_info = get_installed_version(c_name)
        upstream_info = get_upstream_release(meta["repo"])

        installed_ver = installed_info["version"]
        upstream_ver = upstream_info["tag"] if upstream_info else "unknown"

        if upstream_info:
            is_newer, tier = is_significant_upgrade(installed_ver, upstream_ver)
            item = {
                "container": c_name,
                "display": meta["display"],
                "installed": installed_ver,
                "upstream": upstream_ver,
                "published_at": upstream_info.get("published_at"),
                "is_newer": is_newer,
                "tier": tier,
                "body": upstream_info.get("body", ""),
            }
            results.append(item)
            if is_newer and tier in ("major", "minor", "notice"):
                notable.append(item)
                log.info(
                    "[%s] Update available for %s: %s ➔ %s (%s)",
                    batch_num,
                    meta["display"],
                    installed_ver,
                    upstream_ver,
                    tier,
                )
        else:
            log.debug("Skipped %s (no upstream release found)", meta["display"])

    # Load and update state
    state = {}
    if STATE_PATH.exists():
        try:
            state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass

    state[f"last_run_batch_{batch_num}"] = datetime.now().isoformat()
    STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")

    if not notable:
        log.info("Batch %s audit complete: all services up to date.", batch_num)
        return {"status": "ok", "notable": [], "message": "All services up to date."}

    # Format notification
    lines = [f"🐳 **Docker Service Version Audit — {batch_def['name']}**\n"]
    for n in notable:
        tag_indicator = "🚨 **Major**" if n["tier"] == "major" else "✨ **Update**"
        lines.append(f"• {tag_indicator} **{n['display']}**: `{n['installed']}` ➔ `{n['upstream']}`")

    # Run AI synthesis if notable items exist to distill breaking changes
    if notable or force_ai:
        ai_summary = run_ai_synthesis(notable)
        if ai_summary:
            lines.append("\n**Key Takeaways / Attention Items:**")
            lines.append(ai_summary)

    report_text = "\n".join(lines)

    if dry_run:
        print("\n" + "=" * 50 + "\n" + report_text + "\n" + "=" * 50)
    else:
        send_discord_dm(report_text)

    return {"status": "ok", "notable": notable, "report": report_text}


def main():
    parser = argparse.ArgumentParser(description="Oracle Docker Services Version Auditor")
    parser.add_argument("--batch", type=int, choices=[1, 2], help="Run specific batch (1 or 2)")
    parser.add_argument("--all", action="store_true", help="Run both batches")
    parser.add_argument("--dry-run", action="store_true", help="Print report to stdout without sending DM")
    args = parser.parse_args()

    if args.all:
        audit_batch(1, dry_run=args.dry_run)
        audit_batch(2, dry_run=args.dry_run)
    elif args.batch:
        audit_batch(args.batch, dry_run=args.dry_run)
    else:
        # Default: auto-select batch based on day of month (<= 14 -> Batch 1, >= 15 -> Batch 2)
        day = datetime.now().day
        chosen = 1 if day <= 14 else 2
        audit_batch(chosen, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
