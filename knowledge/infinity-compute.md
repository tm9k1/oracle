---
id: infinity-compute
type: operational-runbook
date: 2026-11-24
tags: [infinity, compute, remote-execution, power-management, agy]
importance: high
---

# Leveraging INFINITY for Heavy Compute

Operational runbook for offloading compute-intensive workloads from REQUIEM to the desktop rig (**INFINITY**).

## When to Offload
INFINITY features an AMD Ryzen 9 9900X and NVIDIA GeForce RTX 4080 FE, providing significantly higher compute and GPU horsepower than the host server. Use it for heavy compilation, machine learning/model inference, video transcoding, or large dataset batch jobs.

## Workflow

### 1. Boot to Linux & Disarm Auto-Shutdown
Linux on INFINITY has a 60-second safety poweroff timer triggered on boot. The `infinity` wrapper handles waking and cancelling automatically:
```bash
infinity -l
```
If waking manually or inspecting an active boot:
```bash
ssh -o StrictHostKeyChecking=no tm9k1@infinity.local 'bash -c "source /home/tm9k1/.zsh/rc_scripts/custom.zsh; cancel-auto-shutdown"'
```

### 2. Remote Operation
- **Interactive SSH**: `ssh tm9k1@infinity.local` (or `192.168.100.100`).
- **Headless Antigravity**:
  ```bash
  ssh tm9k1@infinity.local "agy -p '<task description>' --dangerously-skip-permissions"
  ```
- **Data Sync**: Use Syncthing shares or `rsync -avz` over LAN.

### 3. Power Off Upon Completion
To conserve energy and keep thermals low, cleanly shut down INFINITY once tasks finish:
```bash
infinity -s
```
Or via SSH:
```bash
ssh tm9k1@infinity.local 'zsh -c "echo pp | sudo -S systemctl poweroff"'
```
