# AI Station Monitor

Watch a **remote** AI / GPU workstation from your **Mac menu bar** — GPU, memory, CPU & disk temperatures — with **Telegram alerts** and an **LLM-agent skill**. Single-file Python, zero dependencies.

> 🇨🇳 中文文档：[README.zh-CN.md](README.zh-CN.md)

Tools like [Stats](https://github.com/exelban/stats) monitor the Mac they run on. This monitors a **remote Linux box** — your 4090 / modded-card rig running local LLMs, ComfyUI, training jobs — and surfaces it right in your Mac menu bar.

```
┌────────────────────────── Mac menu bar ──────────────────────────┐
│  🟢 74.8% 64° 98%                                                │
│  ──────────────────────                                          │
│  AI-Server Monitor (bold)                                        │
│  NVIDIA GeForce RTX 4090                                         │
│    VRAM 36778/49140 MB (74.8%)                                   │
│    util 98%  temp 64°C  power 398W                               │
│  RAM 8/123 GB (free 115 GB)                                      │
│  CPU    temp 62°C                                                │
│  System disk  temp 36°C  used 2%                                 │
│  Data disk    temp 33°C  used 3%                                 │
└──────────────────────────────────────────────────────────────────┘
```
<img width="598" height="974" alt="image" src="https://github.com/user-attachments/assets/3a2df877-2c08-4cc8-8026-162d728ae9aa" />

## Features

- 🖥️ **Menu bar glance**: VRAM% / GPU temp / GPU util, always visible.
- 📊 **Dropdown panel**: GPU (VRAM / util / temp / power), RAM, CPU temp, and per-disk (system & data) temperature + usage.
- 🔔 **Telegram alerts** when a threshold is crossed (GPU/CPU/NVMe temp, VRAM %, low RAM), with cooldown + auto "recovered" notice, optional proxy.
- 🤖 **LLM-agent friendly**: a plain-text `/dashboard` endpoint plus a ready-made skill so an agent (e.g. [Hermes](https://github.com/NousResearch/hermes-agent)) can answer "how's the workstation doing?".
- 🪶 **Zero dependencies**: the workstation service is a single-file Python (stdlib only); the Mac side is one [SwiftBar](https://github.com/swiftbar/SwiftBar) plugin.
- 🔴 **Color cues**: normal text in black, turns **red** (incl. the menu-bar title) when a metric is in alert.

## How it works

```
Workstation (Linux, e.g. 192.168.1.100)
  └─ ws-monitor service  (systemd, port 19900, stdlib Python)
        ├─ collect: nvidia-smi · /proc/meminfo · /sys/class/hwmon (CPU & NVMe temps)
        ├─ HTTP: /metrics (JSON) · /dashboard (text) · /healthz
        └─ alert thread → Telegram (threshold + cooldown + recovery)
            ▲                                   ▲
   Mac SwiftBar plugin (curl /metrics)   LLM agent skill (curl /dashboard)
```

Temperatures are read from `/sys/class/hwmon` — **no root, no lm-sensors needed** (CPU via `k10temp`/`coretemp`, disks via the `nvme` hwmon; the system disk on LVM is resolved through its `slaves`).

## Requirements

- **Workstation**: Linux, Python 3.8+, an NVIDIA GPU (`nvidia-smi`). Optional: AMD/Intel works for CPU/disk temps too.
- **Mac**: [SwiftBar](https://github.com/swiftbar/SwiftBar) (`brew install --cask swiftbar`) and `python3` (the plugin uses it to parse JSON; preinstalled on most Macs, or via Xcode Command Line Tools).
- **Optional**: a Telegram bot (alerts); an agent like Hermes (the status skill).
- **Network**: the Mac must reach the workstation (LAN or a VPN such as Tailscale).

## Quick start

### 1. Workstation service

```bash
# copy this repo to the workstation, then:
sudo bash deploy-workstation.sh          # first run creates /etc/ws-monitor/monitor.env and stops
sudo nano /etc/ws-monitor/monitor.env    # set alerts (or ALERT_ENABLED=0), see Configuration
sudo bash deploy-workstation.sh          # run again to enable + start the systemd service
curl -s http://127.0.0.1:19900/dashboard # should print the panel
```

### 2. Mac menu bar

```bash
brew install --cask swiftbar
open -a SwiftBar                          # pick a plugin folder, e.g. ~/SwiftBar
# edit the top of workstation.5s.sh: WS_HOST / SSH_USER (and TS_HOST if you use a VPN)
cp workstation.5s.sh ~/SwiftBar/ && chmod +x ~/SwiftBar/workstation.5s.sh
# SwiftBar → Refresh All; the menu bar shows 🟢 VRAM% temp° util%
```

> The `.5s.sh` suffix tells SwiftBar to refresh every 5 seconds. Rename to change the interval.

### 3. Telegram alerts (optional)

Create a bot with [@BotFather](https://t.me/BotFather), get its token, and the chat id of where alerts should go (a channel `@name`, or a numeric id). Put both in `monitor.env` and restart the service. See [Configuration](#configuration).

### 4. Agent skill (optional)

`install-hermes-skill.sh` installs a "check workstation status" skill for [Hermes](https://github.com/NousResearch/hermes-agent) (it just calls `curl /dashboard`). Any agent that can run shell/`curl` can use the same endpoint.

## Configuration

All settings are env vars read from `monitor.env` (see [`monitor.env.example`](monitor.env.example)):

| Variable | Default | Meaning |
|---|---|---|
| `WS_MONITOR_HOST` | `0.0.0.0` | Listen address |
| `WS_MONITOR_PORT` | `19900` | Listen port |
| `WS_POLL_INTERVAL` | `4` | Sampling interval (s) |
| `HOSTNAME_LABEL` | hostname | Name shown in the panel |
| `WS_MONITOR_TOKEN` | — | Optional auth token; if set, `/metrics` & `/dashboard` require `?token=` or `Bearer` |
| `WS_DISK_TARGETS` | `系统盘:/,数据盘:/data` | Disks to show: `Label:mount,Label:mount` |
| `TG_BOT_TOKEN` | — | Telegram bot token (for alerts) |
| `TG_CHAT_ID` | — | Alert target: `@channel` or numeric id |
| `TG_PROXY` | — | Optional proxy for Telegram, e.g. `http://127.0.0.1:7890` |
| `ALERT_ENABLED` | `1` | Set `0` to disable alerts entirely |
| `ALERT_COOLDOWN_SEC` | `600` | Per-alert cooldown (anti-spam) |
| `RECOVER_OK_COUNT` | `2` | Consecutive normal reads before "recovered" |
| `GPU_TEMP_WARN` | `85` | GPU temp threshold (°C) |
| `CPU_TEMP_WARN` | `90` | CPU temp threshold (°C) |
| `NVME_TEMP_WARN` | `70` | Disk temp threshold (°C) |
| `VRAM_PCT_WARN` | `95` | VRAM usage threshold (%) |
| `MEM_AVAIL_MIN_GB` | `4` | Low-RAM threshold (GB available) |

The Mac plugin's host/user are set at the top of `workstation.5s.sh` (`WS_HOST`, `SSH_USER`, optional `TS_HOST`).

## HTTP endpoints

| Endpoint | Returns |
|---|---|
| `GET /metrics` | JSON with all metrics + an `alerts` array |
| `GET /dashboard` | Plain-text panel (for humans / agents) |
| `GET /healthz` | `ok`, or `503` if data is stale |

## Security

The service listens on `0.0.0.0:19900`. By default there is **no authentication** — keep it on your LAN / VPN and **do not expose it to the public internet**. For an extra layer, set `WS_MONITOR_TOKEN` (clients then must pass `?token=` or a `Bearer` header). `monitor.env` holds your bot token; keep it `chmod 600` and out of git (`.gitignore` excludes `*.env`).

## License

[MIT](LICENSE)
