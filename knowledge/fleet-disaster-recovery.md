---
id: fleet-disaster-recovery
type: runbook
date: 2026-10-24
tags: [runbook, recovery, fleet, systemd, oracle, immich]
importance: high
---
# Fleet Disaster Recovery & Service Restoration Runbook

Operational procedures for recovering REQUIEM and cloud nodes after security breaches or filesystem wipes.

## 1. Scope & Triage Check
- When rm -rf * occurs in /home/tm9k1, dotfiles (.*) are not matched by bash/zsh. Check:
  ls -la /home/tm9k1
  User configs (~/.config, ~/.local, ~/.scripts, ~/.files, ~/.gemini) typically survive.
- Check both systemd tiers:
  - System: systemctl status <unit>
  - User: XDG_RUNTIME_DIR=/run/user/1000 systemctl --user status <unit>

## 2. Oracle Bot Codebase & Credentials Recovery
- The authoritative Oracle bot codebase lives on GitHub at:
  https://github.com/tm9k1/oracle.git (branch: main)
- Restore into /home/tm9k1/.ai:
  cd /home/tm9k1/.ai && git checkout -B main origin/main -f
- Python environment:
  python3 -m venv /home/tm9k1/.ai/.venv
  /home/tm9k1/.ai/.venv/bin/pip install -r /home/tm9k1/.ai/scripts/requirements.txt
- Runtime credentials:
  Populate DISCORD_TOKEN in /home/tm9k1/.ai/.env (chmod 600).
  If missing, tokens can be extracted from sqlite trajectory logs in ~/.gemini/antigravity-cli/conversations/*.db.

## 3. Immich & Method A Services
- Immich storage integrity markers:
  Ensure .immich exists in both:
  - /etc/container_configs/immich/immich_server/profile/.immich
  - /mnt/hdd/stuff/backups/container-backups/immich/.immich
- Cloud VM deployments (Genesis):
  Containers must bind 127.0.0.1:<PORT>:<PORT>.
  Tailscale exposes them:
  sudo tailscale serve --bg --tcp <PORT> tcp://127.0.0.1:<PORT>
