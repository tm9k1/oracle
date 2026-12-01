#!/usr/bin/env python3
"""master_control.py — Master Control autonomous security and maintenance auditor.

Supreme supervisory agent for homelab security and system health, answering
only to the Sovereign (Piyush). Created by sovereign decree on 2026-11-09.

Core Mandates:
  1. Security Auditing: Prevent cyberattacks (such as the October 2026 breach)
     by auditing 0.0.0.0 service exposures, Syncthing private key leaks,
     and SSH boundary controls.
  2. Maintenance Auditing: Detect and unblock Syncthing stalls (<100%),
     monitor disk headroom on /mnt/hdd, and verify backup integrity.
  3. Extensible Framework: Easily add checks as new fleet nodes or failure
     modes emerge.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

# Setup logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("master_control")

SYNCTHING_API_URL = "http://172.18.0.29:8384"
CONFIG_XML_PATH = Path("/etc/container_configs/baadal/syncthing/config/config.xml")
DOMINION_INBOX = Path("/mnt/hdd/notes/Dominion/mind/inbox")
COMPOSE_ROOT = Path("/home/tm9k1/docker/compose-files/requiem")
AI_DIR = Path(os.environ.get("ORACLE_DIR") or Path(__file__).resolve().parent.parent)
ENV_PATH = AI_DIR / ".env"
CONFIG_PATH = AI_DIR / "config.json"


@dataclass
class AuditFinding:
    category: str       # "SECURITY" or "MAINTENANCE"
    level: str          # "OK", "WARN", "CRITICAL"
    title: str
    details: str
    remediation: Optional[str] = None


@dataclass
class AuditReport:
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    status: str = "HEALTHY"  # "HEALTHY", "WARNING", "CRITICAL"
    findings: List[AuditFinding] = field(default_factory=list)

    def add(self, finding: AuditFinding):
        self.findings.append(finding)
        if finding.level == "CRITICAL":
            self.status = "CRITICAL"
        elif finding.level == "WARN" and self.status != "CRITICAL":
            self.status = "WARNING"


class MasterControlAuditor:
    def __init__(self):
        self.report = AuditReport()
        self.api_key = self._load_syncthing_api_key()

    def _load_syncthing_api_key(self) -> Optional[str]:
        if not CONFIG_XML_PATH.exists():
            return None
        try:
            import xml.etree.ElementTree as ET
            tree = ET.parse(CONFIG_XML_PATH)
            root = tree.getroot()
            elem = root.find(".//apikey")
            return elem.text if elem is not None else None
        except Exception as e:
            log.warning("Could not load Syncthing API key: %s", e)
            return None

    # ──────────────────────────────────────────────────────────────────────────
    # SECURITY AUDITS
    # ──────────────────────────────────────────────────────────────────────────

    def audit_security(self):
        """Audit fleet security, port bindings, and key hygiene."""
        self._audit_private_key_leakage()
        self._audit_ssh_permissions()
        self._audit_open_ports()
        self._audit_oracle_nodes_isolation()

    def _audit_private_key_leakage(self):
        """Ensure no private SSH keys are stored in Syncthing folders."""
        key_patterns = ["id_rsa", "id_ed25519", "id_ecdsa", "*.pem", "*.key"]
        search_dirs = [
            Path("/mnt/hdd/notes"),
            Path("/home/tm9k1/.files"),
        ]

        leaks = []
        for d in search_dirs:
            if not d.exists():
                continue
            for pattern in key_patterns:
                for match in d.rglob(pattern):
                    # Exclude sample or public keys
                    if match.name.endswith(".pub") or "example" in match.name.lower():
                        continue
                    # Check if it actually contains private key headers
                    try:
                        if match.is_file() and match.stat().st_size > 0:
                            content = match.read_text(errors="ignore")
                            if "PRIVATE KEY" in content:
                                leaks.append(str(match))
                    except Exception:
                        pass

        if leaks:
            self.report.add(AuditFinding(
                category="SECURITY",
                level="CRITICAL",
                title="Private SSH Key Detected in Synced Directory",
                details=f"Found {len(leaks)} private key(s) in sync folders: {', '.join(leaks[:3])}. This violates the post-October breach hardening policy.",
                remediation="Remove private keys from synchronized directories immediately. Store keys locally in ~/.ssh with 600 permissions."
            ))
        else:
            self.report.add(AuditFinding(
                category="SECURITY",
                level="OK",
                title="Synced Folders Key Hygiene",
                details="No private SSH keys or credentials detected in Syncthing shared folders."
            ))

    def _audit_ssh_permissions(self):
        """Verify SSH keys directory permissions."""
        ssh_dir = Path("/home/tm9k1/.ssh")
        if not ssh_dir.exists():
            return

        mode = oct(ssh_dir.stat().st_mode)[-3:]
        if mode not in ["700", "750"]:
            self.report.add(AuditFinding(
                category="SECURITY",
                level="WARN",
                title="Permissive ~/.ssh Permissions",
                details=f"~/.ssh has permission mode {mode} (expected 700).",
                remediation="Run `chmod 700 ~/.ssh`."
            ))
        else:
            self.report.add(AuditFinding(
                category="SECURITY",
                level="OK",
                title="~/.ssh Permissions",
                details=f"~/.ssh is properly restricted ({mode})."
            ))

    def _audit_open_ports(self):
        """Check for sensitive admin services listening on 0.0.0.0."""
        # High-risk management ports that should never be open to 0.0.0.0 without auth
        critical_ports = {
            "8384": "Syncthing GUI",
            "9696": "Prowlarr",
            "8989": "Sonarr",
            "7878": "Radarr",
            "9000": "Portainer",
            "9443": "Portainer HTTPS",
        }

        try:
            res = subprocess.run(["ss", "-tuln"], capture_output=True, text=True, timeout=5)
            open_critical = []
            for line in res.stdout.splitlines():
                if "LISTEN" in line and ("0.0.0.0:" in line or "[::]:" in line):
                    for port, svc in critical_ports.items():
                        if f":{port} " in line or f":{port}\t" in line:
                            open_critical.append(f"{svc} (port {port})")

            if open_critical:
                self.report.add(AuditFinding(
                    category="SECURITY",
                    level="WARN",
                    title="Management Ports Bound to 0.0.0.0",
                    details=f"The following services are bound to 0.0.0.0: {', '.join(set(open_critical))}. Ensure they are protected behind reverse proxy or firewall.",
                    remediation="Bind web GUIs to 127.0.0.1 or Tailscale/LAN interface only, or ensure strong HTTP authentication is active."
                ))
            else:
                self.report.add(AuditFinding(
                    category="SECURITY",
                    level="OK",
                    title="Management Port Exposure",
                    details="No high-risk unauthenticated management ports found exposed to 0.0.0.0."
                ))
        except Exception as e:
            log.warning("Could not execute port audit: %s", e)

    def _audit_oracle_nodes_isolation(self):
        """Verify Oracle Cloud edge nodes have dotfiles set to Receive-Only."""
        nodes = ["bastion", "genesis"]
        for node in nodes:
            try:
                cmd = [
                    "ssh", "-o", "ConnectTimeout=4", "-o", "BatchMode=yes", node,
                    "python3 /home/tm9k1/.scripts/syncthing_guard.py"
                ]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=6)
                if res.returncode == 0:
                    self.report.add(AuditFinding(
                        category="SECURITY",
                        level="OK",
                        title=f"Oracle Node Isolation ({node.upper()})",
                        details=f"{node.upper()} dotfiles verified: Receive-Only enforced, 0 local drift."
                    ))
                else:
                    self.report.add(AuditFinding(
                        category="SECURITY",
                        level="WARN",
                        title=f"Oracle Node Guard Warning ({node.upper()})",
                        details=f"{node.upper()} syncthing_guard failed ({res.returncode}): {res.stderr[:150]}",
                        remediation=f"Inspect /home/tm9k1/.scripts/syncthing_guard.py on {node}."
                    ))
            except Exception as e:
                self.report.add(AuditFinding(
                    category="SECURITY",
                    level="WARN",
                    title=f"Oracle Node Connectivity ({node.upper()})",
                    details=f"Could not reach {node.upper()} for isolation audit: {e}",
                    remediation=f"Check {node.upper()} Tailscale/SSH connectivity."
                ))

    # ──────────────────────────────────────────────────────────────────────────
    # MAINTENANCE AUDITS
    # ──────────────────────────────────────────────────────────────────────────

    def audit_maintenance(self):
        """Audit storage headroom, Syncthing sync, and backup status."""
        self._audit_disk_headroom()
        self._audit_syncthing_sync()
        self._audit_backups()

    def _audit_disk_headroom(self):
        """Ensure /mnt/hdd and / have ample free disk cushion."""
        hdd_path = Path("/mnt/hdd")
        if hdd_path.exists():
            usage = shutil.disk_usage(hdd_path)
            free_gb = usage.free / (1024 ** 3)
            free_pct = (usage.free / usage.total) * 100

            # Below 18 GB (~1%), Syncthing halts all writes
            if free_gb < 20.0 or free_pct < 2.0:
                self.report.add(AuditFinding(
                    category="MAINTENANCE",
                    level="CRITICAL",
                    title="Storage Headroom Exhaustion on /mnt/hdd",
                    details=f"/mnt/hdd has only {free_gb:.1f} GB ({free_pct:.1f}%) free. Below 1%, Syncthing stalls all file synchronization.",
                    remediation="Run backup migration to INFINITY or prune redundant daily container archives immediately."
                ))
            elif free_gb < 50.0:
                self.report.add(AuditFinding(
                    category="MAINTENANCE",
                    level="WARN",
                    title="Low Storage Headroom on /mnt/hdd",
                    details=f"/mnt/hdd free space is {free_gb:.1f} GB ({free_pct:.1f}%).",
                    remediation="Consider running backup migration to INFINITY before weekly system backup."
                ))
            else:
                self.report.add(AuditFinding(
                    category="MAINTENANCE",
                    level="OK",
                    title="Storage Headroom (/mnt/hdd)",
                    details=f"/mnt/hdd has {free_gb:.1f} GB ({free_pct:.1f}%) free space available."
                ))

        root_usage = shutil.disk_usage("/")
        root_free_gb = root_usage.free / (1024 ** 3)
        if root_free_gb < 15.0:
            self.report.add(AuditFinding(
                category="MAINTENANCE",
                level="WARN",
                title="Low Root Disk Space (/)",
                details=f"Root filesystem / has {root_free_gb:.1f} GB free.",
                remediation="Run `docker system prune` and clean journal logs."
            ))

    def _audit_syncthing_sync(self):
        """Query Syncthing REST API to check folder status, errors, and device sync."""
        if not self.api_key:
            self.report.add(AuditFinding(
                category="MAINTENANCE",
                level="WARN",
                title="Syncthing API Unreachable",
                details="API key not found; cannot query Syncthing REST status."
            ))
            return

        headers = {"X-API-Key": self.api_key}

        # 1. Check folder errors and status
        try:
            req = urllib.request.Request(f"{SYNCTHING_API_URL}/rest/config", headers=headers)
            with urllib.request.urlopen(req, timeout=5) as resp:
                cfg = json.loads(resp.read().decode())

            folders = [f["id"] for f in cfg.get("folders", [])]
            errored_folders = []

            for fid in folders:
                # Check errors
                try:
                    req_err = urllib.request.Request(f"{SYNCTHING_API_URL}/rest/folder/errors?folder={fid}", headers=headers)
                    with urllib.request.urlopen(req_err, timeout=3) as resp_err:
                        err_data = json.loads(resp_err.read().decode())
                        errors = err_data.get("errors") or []
                        if errors:
                            errored_folders.append((fid, len(errors)))
                except Exception:
                    pass

            if errored_folders:
                desc = ", ".join(f"{fid} ({count} errs)" for fid, count in errored_folders)
                self.report.add(AuditFinding(
                    category="MAINTENANCE",
                    level="CRITICAL",
                    title="Syncthing Folder Sync Errors Detected",
                    details=f"The following folders have active sync errors: {desc}.",
                    remediation="Check folder disk quotas, file permissions, or rescan database via REST API."
                ))
            else:
                self.report.add(AuditFinding(
                    category="MAINTENANCE",
                    level="OK",
                    title="Syncthing Local Folders",
                    details="All local Syncthing folders report zero sync errors."
                ))

            # 2. Check connected devices completion
            req_conns = urllib.request.Request(f"{SYNCTHING_API_URL}/rest/system/connections", headers=headers)
            with urllib.request.urlopen(req_conns, timeout=3) as resp_conns:
                conns = json.loads(resp_conns.read().decode()).get("connections", {})

            devices = {d["deviceID"]: d.get("name", d["deviceID"][:7]) for d in cfg.get("devices", [])}
            stalled_devices = []

            for did, conn in conns.items():
                if conn.get("connected"):
                    name = devices.get(did, did[:7])
                    req_comp = urllib.request.Request(f"{SYNCTHING_API_URL}/rest/db/completion?device={did}", headers=headers)
                    with urllib.request.urlopen(req_comp, timeout=3) as resp_comp:
                        comp = json.loads(resp_comp.read().decode())
                        pct = comp.get("completion", 100)
                        if pct < 99.0 and comp.get("needBytes", 0) > 0:
                            stalled_devices.append(f"{name} ({pct:.1f}%, need {comp.get('needBytes')} B)")

            if stalled_devices:
                self.report.add(AuditFinding(
                    category="MAINTENANCE",
                    level="WARN",
                    title="Connected Peer Syncthing Completion < 100%",
                    details=f"Connected peers not fully in sync: {', '.join(stalled_devices)}.",
                    remediation="Trigger folder rescan or verify remote ignore patterns and storage."
                ))
            else:
                self.report.add(AuditFinding(
                    category="MAINTENANCE",
                    level="OK",
                    title="Connected Peer Synchronization",
                    details="All actively connected Syncthing peers are synchronized at ~100%."
                ))

        except Exception as e:
            self.report.add(AuditFinding(
                category="MAINTENANCE",
                level="WARN",
                title="Syncthing Diagnostics Interrupted",
                details=f"REST call failed: {e}."
            ))

    def _audit_backups(self):
        """Check for corrupted/aborted backup archives."""
        backup_root = Path("/mnt/hdd/backups")
        if not backup_root.exists():
            return

        aborted_archives = []
        for gz in backup_root.rglob("*.tar.gz"):
            # Check for zero-byte or suspiciously truncated files
            if gz.stat().st_size == 0:
                aborted_archives.append(str(gz))

        if aborted_archives:
            self.report.add(AuditFinding(
                category="MAINTENANCE",
                level="WARN",
                title="Corrupted/Aborted Backup Archives Detected",
                details=f"Found 0-byte archive files: {', '.join(aborted_archives)}.",
                remediation="Remove aborted archive files to reclaim space and run backup routine."
            ))
        else:
            self.report.add(AuditFinding(
                category="MAINTENANCE",
                level="OK",
                title="Backup Archive Integrity",
                details="No zero-byte or obviously aborted backup tarballs found in /mnt/hdd/backups."
            ))

    # ──────────────────────────────────────────────────────────────────────────
    # CONTAINER AUDITS (WEEKLY)
    # ──────────────────────────────────────────────────────────────────────────

    def _parse_compose_containers(self) -> Set[str]:
        """Collect all service and container names defined in active compose files."""
        defined: Set[str] = set()
        if not COMPOSE_ROOT.exists():
            return defined

        for compose_file in COMPOSE_ROOT.rglob("*.yml"):
            if "archive" in compose_file.parts:
                continue
            try:
                text = compose_file.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            for m in re.finditer(r"container_name:\s*[\"']?([A-Za-z0-9_.-]+)", text):
                defined.add(m.group(1))
            in_services = False
            for line in text.splitlines():
                if re.match(r"^services:\s*$", line):
                    in_services = True
                    continue
                if in_services and re.match(r"^[A-Za-z]", line):
                    in_services = False
                if in_services:
                    sm = re.match(r"^  ([A-Za-z0-9_.-]+):\s*(?:#.*)?$", line)
                    if sm:
                        defined.add(sm.group(1))
        return defined

    def _inspect_all_containers(self) -> List[Dict[str, Any]]:
        """Return docker inspect metadata for all containers in one batch call."""
        res = subprocess.run(["docker", "ps", "-aq"], capture_output=True, text=True, timeout=10)
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or "docker ps failed")
        ids = res.stdout.split()
        if not ids:
            return []
        insp = subprocess.run(["docker", "inspect"] + ids, capture_output=True, text=True, timeout=20)
        if insp.returncode != 0:
            raise RuntimeError(insp.stderr.strip() or "docker inspect failed")
        return json.loads(insp.stdout)

    def _audit_docker_disk(self):
        """Check for excessive reclaimable Docker image/build-cache disk usage."""
        try:
            res = subprocess.run(
                ["docker", "system", "df", "--format", "{{json .}}"],
                capture_output=True, text=True, timeout=15
            )
            if res.returncode != 0:
                return
            reclaimable_summary = []
            high_bloat = False
            for line in res.stdout.splitlines():
                if not line.strip():
                    continue
                entry = json.loads(line)
                rtype = entry.get("Type", "")
                recl = entry.get("Reclaimable", "")
                reclaimable_summary.append(f"{rtype}: {recl}")
                m = re.match(r"([\d.]+)\s*GB", recl, re.IGNORECASE)
                if m and float(m.group(1)) >= 5.0:
                    high_bloat = True
            if high_bloat:
                self.report.add(AuditFinding(
                    category="CONTAINERS",
                    level="WARN",
                    title="Reclaimable Docker Disk Bloat Detected",
                    details=f"Docker reclaimable space: {', '.join(reclaimable_summary)}.",
                    remediation="Run `docker image prune -f` or `docker system prune` to reclaim space."
                ))
        except Exception as e:
            log.warning("Could not check docker system df: %s", e)

    def audit_containers(self):
        """Audit running and stopped Docker containers for health, crash loops, and compose drift."""
        try:
            containers = self._inspect_all_containers()
        except Exception as e:
            self.report.add(AuditFinding(
                category="CONTAINERS",
                level="WARN",
                title="Docker Container Inspection Failed",
                details=f"Could not inspect Docker containers: {e}"
            ))
            return

        defined_in_compose = self._parse_compose_containers()
        running = [c for c in containers if c.get("State", {}).get("Status") == "running"]
        restarting = [c for c in containers if c.get("State", {}).get("Restarting")]
        unhealthy = [
            c for c in running
            if c.get("State", {}).get("Health", {}).get("Status") == "unhealthy"
        ]
        high_restarts = [
            c for c in running
            if not c.get("State", {}).get("Restarting") and c.get("RestartCount", 0) >= 3
        ]
        exited_bad = [
            c for c in containers
            if c.get("State", {}).get("Status") in ("exited", "dead")
            and c.get("State", {}).get("ExitCode", 0) != 0
        ]

        if restarting or unhealthy:
            items = [
                f"{c['Name'].lstrip('/')} (restarting, {c.get('RestartCount', 0)} restarts)"
                for c in restarting
            ] + [
                f"{c['Name'].lstrip('/')} (unhealthy)"
                for c in unhealthy
            ]
            self.report.add(AuditFinding(
                category="CONTAINERS",
                level="CRITICAL",
                title="Unhealthy or Crash-Looping Containers",
                details=f"Detected {len(items)} failing container(s): {', '.join(items)}.",
                remediation="Inspect container logs (`docker logs <name>`) and either repair or stop the failing service."
            ))

        if high_restarts:
            items = [f"{c['Name'].lstrip('/')} ({c.get('RestartCount', 0)} restarts)" for c in high_restarts]
            self.report.add(AuditFinding(
                category="CONTAINERS",
                level="WARN",
                title="Containers with Elevated Restart Counts",
                details=f"Running containers that restarted multiple times: {', '.join(items)}.",
                remediation="Review logs for transient crashes or OOM events."
            ))

        if exited_bad:
            items = [
                f"{c['Name'].lstrip('/')} (exit {c.get('State', {}).get('ExitCode')})"
                for c in exited_bad
            ]
            self.report.add(AuditFinding(
                category="CONTAINERS",
                level="WARN",
                title="Exited Containers with Non-Zero Exit Code",
                details=f"Stopped containers requiring review: {', '.join(items)}.",
                remediation="Inspect logs or remove stale containers (`docker rm <name>`)."
            ))

        # Check for orphaned / unmanaged containers not in active compose files
        if defined_in_compose:
            orphans = []
            for c in running + restarting:
                cname = c["Name"].lstrip("/")
                if cname in defined_in_compose:
                    continue
                labels = c.get("Config", {}).get("Labels") or {}
                cfg_file = labels.get("com.docker.compose.project.config_files", "")
                if cfg_file and not Path(cfg_file.split(",")[0]).exists():
                    reason = "compose file missing"
                elif cfg_file:
                    reason = "removed from compose file"
                else:
                    reason = "no compose project label"
                orphans.append(f"{cname} ({reason})")

            if orphans:
                self.report.add(AuditFinding(
                    category="CONTAINERS",
                    level="WARN",
                    title="Orphaned / Unmanaged Running Containers",
                    details=f"{len(orphans)} running container(s) are not defined in active compose files: {', '.join(sorted(orphans))}.",
                    remediation="Verify whether each service is still actively used; restore its compose entry or stop & remove unused ones."
                ))

        self._audit_docker_disk()

        if not (restarting or unhealthy or high_restarts or exited_bad):
            self.report.add(AuditFinding(
                category="CONTAINERS",
                level="OK",
                title="Container Runtime Health",
                details=f"All {len(running)} running containers are up with no active crash loops or unhealthy checks."
            ))

    # ──────────────────────────────────────────────────────────────────────────
    # EXECUTION & STAGING
    # ──────────────────────────────────────────────────────────────────────────

    def run_all(self) -> AuditReport:
        self.audit_security()
        self.audit_maintenance()
        self.audit_containers()
        return self.report

    def stage_findings_to_dominion(self, suffix: str = "master-control-audit"):
        """If warnings or criticals exist, stage a report into Dominion/mind/inbox/."""
        issues = [f for f in self.report.findings if f.level in ["WARN", "CRITICAL"]]
        if not issues:
            return

        today = datetime.now().strftime("%Y-%m-%d")
        inbox_file = DOMINION_INBOX / f"{today}-{suffix}.md"

        content = [
            f"# Master Control Audit Findings — {today}",
            f"> Status: **{self.report.status}** · Generated: {self.report.timestamp}",
            "",
            "## Findings requiring sovereign or steward attention:",
        ]

        for item in issues:
            content.append(f"### [{item.level}] {item.title}")
            content.append(f"- **Category:** {item.category}")
            content.append(f"- **Details:** {item.details}")
            if item.remediation:
                content.append(f"- **Remediation:** {item.remediation}")
            content.append("")

        try:
            DOMINION_INBOX.mkdir(parents=True, exist_ok=True)
            inbox_file.write_text("\n".join(content))
            log.info("Staged audit report to %s", inbox_file)
        except Exception as e:
            log.error("Failed to stage findings to Dominion inbox: %s", e)

    def _load_discord_credentials(self) -> Tuple[str, List[str]]:
        token = ""
        recipients = ["383632814181974016", "1199447208844599317"]
        if ENV_PATH.exists():
            for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
                if line.startswith("DISCORD_TOKEN="):
                    token = line.split("=", 1)[1].strip()
                elif line.startswith("ALLOWED_USER_IDS="):
                    ids = [i.strip() for i in line.split("=", 1)[1].split(",") if i.strip()]
                    if ids:
                        recipients = ids
        if not token and CONFIG_PATH.exists():
            try:
                cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                token = cfg.get("discord", {}).get("token", "")
            except Exception:
                pass
        return token, recipients

    def notify_discord(self) -> bool:
        """Send a concise Discord DM to the sovereign if WARN/CRITICAL findings exist."""
        issues = [f for f in self.report.findings if f.level in ("WARN", "CRITICAL")]
        if not issues:
            return False

        token, recipients = self._load_discord_credentials()
        if not token or token.startswith("YOUR_"):
            log.warning("No valid DISCORD_TOKEN found for Master Control alert.")
            return False

        lines = [f"🛡️ **Master Control Audit — {self.report.status}**\n"]
        for item in issues:
            icon = "🚨" if item.level == "CRITICAL" else "⚠️"
            lines.append(f"• {icon} **{item.title}** ({item.category}): {item.details}")
        message = "\n".join(lines)[:1950]

        headers = {
            "Authorization": f"Bot {token}",
            "Content-Type": "application/json",
            "User-Agent": "Oracle-MasterControl",
        }
        sent_any = False
        for uid in recipients:
            try:
                req = urllib.request.Request(
                    "https://discord.com/api/v10/users/@me/channels",
                    data=json.dumps({"recipient_id": uid}).encode("utf-8"),
                    headers=headers,
                )
                with urllib.request.urlopen(req, timeout=10) as r:
                    chan_id = json.loads(r.read().decode("utf-8")).get("id")
                if chan_id:
                    msg_req = urllib.request.Request(
                        f"https://discord.com/api/v10/channels/{chan_id}/messages",
                        data=json.dumps({"content": message}).encode("utf-8"),
                        headers=headers,
                    )
                    with urllib.request.urlopen(msg_req, timeout=10) as mr:
                        if mr.status in (200, 201):
                            sent_any = True
            except Exception as e:
                log.warning("Failed to send Master Control DM to %s: %s", uid, e)
        return sent_any


def print_formatted_report(report: AuditReport):
    colors = {
        "HEALTHY": "\033[92m",
        "WARNING": "\033[93m",
        "CRITICAL": "\033[91m",
        "RESET": "\033[0m",
        "OK": "\033[92m[OK]\033[0m",
        "WARN": "\033[93m[WARN]\033[0m",
        "CRIT": "\033[91m[CRIT]\033[0m",
    }

    status_color = colors.get(report.status, "")
    reset = colors["RESET"]

    print("=================================================================")
    print(f"  MASTER CONTROL SYSTEM AUDIT REPORT — {status_color}{report.status}{reset}")
    print(f"  Timestamp: {report.timestamp}")
    print("=================================================================\n")

    for f in report.findings:
        badge = colors.get(f.level if f.level != "CRITICAL" else "CRIT", f"[{f.level}]")
        print(f" {badge} {f.category:<11} | {f.title}")
        print(f"       Details: {f.details}")
        if f.remediation:
            print(f"       Remediation: {f.remediation}")
        print()

    print("=================================================================")


def main():
    parser = argparse.ArgumentParser(description="Master Control: Autonomous System & Security Auditor")
    parser.add_argument("--check", action="store_true", help="Run full audit and print report")
    parser.add_argument("--security", action="store_true", help="Run security audit")
    parser.add_argument("--maintenance", action="store_true", help="Run maintenance audit")
    parser.add_argument("--containers", action="store_true", help="Run Docker containers audit")
    parser.add_argument("--json", action="store_true", help="Output audit report as JSON")
    parser.add_argument("--stage", action="store_true", help="Stage findings into Dominion inbox if issues found")
    parser.add_argument("--notify", action="store_true", help="Send Discord DM if issues found")
    args = parser.parse_args()

    auditor = MasterControlAuditor()

    scoped = args.security or args.maintenance or args.containers
    if scoped:
        if args.security:
            auditor.audit_security()
        if args.maintenance:
            auditor.audit_maintenance()
        if args.containers:
            auditor.audit_containers()
    else:
        auditor.run_all()

    if args.stage:
        suffix = "master-control-containers" if (args.containers and not args.security and not args.maintenance) else "master-control-audit"
        auditor.stage_findings_to_dominion(suffix=suffix)

    if args.notify:
        auditor.notify_discord()

    if args.json:
        data = asdict(auditor.report)
        print(json.dumps(data, indent=2))
    else:
        print_formatted_report(auditor.report)

    sys.exit(0 if auditor.report.status == "HEALTHY" else (1 if auditor.report.status == "CRITICAL" else 0))


if __name__ == "__main__":
    main()
