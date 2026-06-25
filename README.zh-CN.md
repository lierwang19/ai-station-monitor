# AI Station Monitor（AI 工作站监控）

在你的 **Mac 菜单栏**里盯着一台**远程** AI / GPU 工作站——显卡、内存、CPU 与硬盘温度——支持 **Telegram 告警**，还能被 **LLM agent 调用**。单文件 Python，零依赖。

> 🌐 English: [README.md](README.md)

像 [Stats](https://github.com/exelban/stats) 这类工具只能看它**所在的那台 Mac**。本项目看的是一台**远程 Linux 机器**——你那台跑本地大模型 / ComfyUI / 训练任务的 4090（或魔改卡）炼丹炉——并把状态显示在 Mac 菜单栏里。

```
┌────────────────────────── Mac 菜单栏 ──────────────────────────┐
│  🟢 74.8% 64° 98%                                              │
│  ──────────────────────                                        │
│  AI-Server 监控 (加粗)                                          │
│  NVIDIA GeForce RTX 4090                                       │
│    显存 36778/49140 MB (74.8%)                                 │
│    占用 98%  温度 64°C  功耗 398W                               │
│  内存 8/123 GB (可用 115 GB)                                    │
│  CPU    温度 62°C                                              │
│  系统盘  温度 36°C  已用 2%                                      │
│  数据盘  温度 33°C  已用 3%                                      │
└────────────────────────────────────────────────────────────────┘
```
<img width="598" height="974" alt="image" src="https://github.com/user-attachments/assets/b8bbc667-0c1b-406b-87b5-edeb4e02dda2" />


## 功能

- 🖥️ **菜单栏一眼看**：显存占比 / 显卡温度 / 显卡占用，常驻可见。
- 📊 **下拉面板**：显卡（显存 / 占用 / 温度 / 功耗）、内存、CPU 温度，以及系统盘/数据盘的温度 + 已用比例。
- 🔔 **Telegram 告警**：超阈值（显卡/CPU/硬盘温度、显存占比、低内存）自动发消息，带冷却防刷屏 + 自动「已恢复」通知，可选代理。
- 🤖 **LLM agent 友好**：提供纯文本 `/dashboard` 接口，并自带一个技能，让 agent（如 [Hermes](https://github.com/NousResearch/hermes-agent)）能回答「工作站现在怎么样？」。
- 🪶 **零依赖**：工作站端是单文件 Python（仅标准库）；Mac 端是一个 [SwiftBar](https://github.com/swiftbar/SwiftBar) 插件。
- 🔴 **颜色提示**：平时黑色，某项告警时变**红**（连菜单栏顶部标题一起变红）。

## 工作原理

```
工作站 (Linux, 例如 192.168.1.100)
  └─ ws-monitor 服务 (systemd, 端口 19900, 标准库 Python)
        ├─ 采集: nvidia-smi · /proc/meminfo · /sys/class/hwmon (CPU 与 NVMe 温度)
        ├─ HTTP: /metrics (JSON) · /dashboard (文本) · /healthz
        └─ 告警线程 → Telegram (阈值 + 冷却 + 恢复)
            ▲                                    ▲
   Mac SwiftBar 插件 (curl /metrics)     LLM agent 技能 (curl /dashboard)
```

温度全部从 `/sys/class/hwmon` 读取——**无需 root、无需装 lm-sensors**（CPU 用 `k10temp`/`coretemp`，硬盘用 `nvme` hwmon；系统盘在 LVM 上时通过 `slaves` 反查物理盘）。

## 环境要求

- **工作站**：Linux，Python 3.8+，一张 NVIDIA 显卡（`nvidia-smi`）。CPU/硬盘温度对 AMD/Intel 平台同样适用。
- **Mac**：[SwiftBar](https://github.com/swiftbar/SwiftBar)（`brew install --cask swiftbar`）和 `python3`（插件用它解析 JSON；macOS 大多自带，或通过 Xcode 命令行工具安装）。
- **可选**：Telegram bot（告警）；Hermes 等 agent（状态技能）。
- **网络**：Mac 能访问到工作站（局域网，或 Tailscale 这类 VPN）。

## 快速开始

### 1. 工作站起服务

```bash
# 把本仓库拷到工作站, 然后:
sudo bash deploy-workstation.sh          # 首次会生成 /etc/ws-monitor/monitor.env 并停下
sudo nano /etc/ws-monitor/monitor.env    # 配置告警(或把 ALERT_ENABLED 设为 0), 见下方"配置"
sudo bash deploy-workstation.sh          # 再跑一次, 启用并启动 systemd 服务
curl -s http://127.0.0.1:19900/dashboard # 应打印出面板
```

### 2. Mac 菜单栏

```bash
brew install --cask swiftbar
open -a SwiftBar                          # 选一个插件目录, 例如 ~/SwiftBar
# 改 workstation.5s.sh 顶部: WS_HOST / SSH_USER (用 VPN 的话再填 TS_HOST)
cp workstation.5s.sh ~/SwiftBar/ && chmod +x ~/SwiftBar/workstation.5s.sh
# SwiftBar → Refresh All; 菜单栏出现 🟢 显存% 温度° 占用%
```

> 文件名后缀 `.5s.sh` 表示每 5 秒刷新一次, 改后缀即可改间隔。

### 3. Telegram 告警（可选）

找 [@BotFather](https://t.me/BotFather) 建一个 bot 拿到 token，再拿到告警目标的 chat id（频道 `@名字`，或数字 id）。把两者填进 `monitor.env` 后重启服务。详见[配置](#配置)。

### 4. Agent 技能（可选）

`install-hermes-skill.sh` 会给 [Hermes](https://github.com/NousResearch/hermes-agent) 装一个「查工作站状态」技能（本质就是 `curl /dashboard`）。任何能跑 shell/`curl` 的 agent 都能用同一个接口。

## 配置

所有配置都是 `monitor.env` 里的环境变量（见 [`monitor.env.example`](monitor.env.example)）：

| 变量 | 默认 | 含义 |
|---|---|---|
| `WS_MONITOR_HOST` | `0.0.0.0` | 监听地址 |
| `WS_MONITOR_PORT` | `19900` | 监听端口 |
| `WS_POLL_INTERVAL` | `4` | 采集间隔（秒） |
| `HOSTNAME_LABEL` | 主机名 | 面板里显示的名字 |
| `WS_MONITOR_TOKEN` | — | 可选鉴权 token；设置后 `/metrics`、`/dashboard` 需带 `?token=` 或 `Bearer` |
| `WS_DISK_TARGETS` | `系统盘:/,数据盘:/data` | 要显示的盘：`名称:挂载点,名称:挂载点` |
| `TG_BOT_TOKEN` | — | Telegram bot token（告警用） |
| `TG_CHAT_ID` | — | 告警目标：`@频道` 或数字 id |
| `TG_PROXY` | — | Telegram 可选代理，例 `http://127.0.0.1:7890` |
| `ALERT_ENABLED` | `1` | 设 `0` 完全关闭告警 |
| `ALERT_COOLDOWN_SEC` | `600` | 单条告警冷却（防刷屏） |
| `RECOVER_OK_COUNT` | `2` | 连续 N 次正常才发「已恢复」 |
| `GPU_TEMP_WARN` | `85` | 显卡温度阈值（°C） |
| `CPU_TEMP_WARN` | `90` | CPU 温度阈值（°C） |
| `NVME_TEMP_WARN` | `70` | 硬盘温度阈值（°C） |
| `VRAM_PCT_WARN` | `95` | 显存占用阈值（%） |
| `MEM_AVAIL_MIN_GB` | `4` | 低内存阈值（可用 GB） |

Mac 插件的主机/用户名在 `workstation.5s.sh` 顶部设置（`WS_HOST`、`SSH_USER`、可选 `TS_HOST`）。

## HTTP 接口

| 接口 | 返回 |
|---|---|
| `GET /metrics` | 全部指标的 JSON + 一个 `alerts` 数组 |
| `GET /dashboard` | 纯文本面板（给人/agent 看） |
| `GET /healthz` | `ok`，数据过期则返回 `503` |

## 安全

服务默认监听 `0.0.0.0:19900` 且**无鉴权**——请只放在局域网 / VPN 内，**不要暴露到公网**。如需多一层保护，可设置 `WS_MONITOR_TOKEN`（之后客户端需带 `?token=` 或 `Bearer` 头）。`monitor.env` 含 bot token，请保持 `chmod 600` 且不要进 git（`.gitignore` 已排除 `*.env`）。

## 许可证

[MIT](LICENSE)
