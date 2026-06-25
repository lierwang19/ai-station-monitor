#!/bin/bash
# SwiftBar 插件: Mac 菜单栏显示工作站状态
# 文件名后缀 .5s.sh 表示每 5 秒刷新一次。
# 数据来自工作站监控服务 ws-monitor 的 /metrics 接口。
#
# 安装: 复制到 SwiftBar 插件目录并 chmod +x。
# ↓↓↓ 改这里: 填你工作站的 IP / 用户名 ↓↓↓
WS_HOST="192.168.1.100"        # 工作站局域网 IP
WS_PORT="19900"                # 与服务端 WS_MONITOR_PORT 一致
SSH_USER="youruser"            # SSH 登录用户名
TS_HOST=""                     # 可选: 外网回退地址(如 Tailscale 100.x.x.x); 没有就留空
WS_TOKEN=""                    # 可选: 与服务端 WS_MONITOR_TOKEN 一致(开了鉴权才填)
DISPLAY_NAME="AI-Server"       # 面板标题显示名
COMFY_PORT="8188"              # 可选 Web UI(如 ComfyUI)端口; 留空则不显示该入口
# ↑↑↑ 一般只改上面几行 ↑↑↑

TOKEN_Q="${WS_TOKEN:+?token=$WS_TOKEN}"
LAN_URL="http://$WS_HOST:$WS_PORT/metrics$TOKEN_Q"
TS_URL="${TS_HOST:+http://$TS_HOST:$WS_PORT/metrics$TOKEN_Q}"

PY="$(command -v python3 || echo /usr/bin/python3)"

# 取数据并校验是合法 JSON: -fsS 让 HTTP 错误码(500/404)算失败,
# 再用 python 校验 JSON 完整(防半截/HTML), 任一不过就回退下一个源。
fetch() {  # $1=url  $2=timeout
  local body
  body="$(curl -fsS --max-time "$2" "$1" 2>/dev/null)" || return 1
  printf '%s' "$body" | "$PY" -c 'import sys,json; json.load(sys.stdin)' >/dev/null 2>&1 || return 1
  printf '%s' "$body"
}

# 先局域网, 失败/坏数据回退外网; 记录实际连上的 host, 供 SSH / Web UI 链接使用
JSON=""; OK_HOST="$WS_HOST"
if JSON="$(fetch "$LAN_URL" 3)"; then OK_HOST="$WS_HOST"
elif [ -n "$TS_URL" ] && JSON="$(fetch "$TS_URL" 4)"; then OK_HOST="$TS_HOST"
else JSON=""; fi

SSH_HREF="ssh://$SSH_USER@$OK_HOST"
COMFY_HREF="${COMFY_PORT:+http://$OK_HOST:$COMFY_PORT}"

if [ -z "$JSON" ]; then
  echo "🔴 工作站离线"
  echo "---"
  echo "无法连接 ws-monitor (19900)"
  echo "SSH 进工作站 | href=$SSH_HREF"
  echo "刷新 | refresh=true"
  exit 0
fi

# 用环境变量传 JSON / href, stdin 只留 python 代码(避免 `python3 -` 与管道抢 stdin)
WS_JSON="$JSON" WS_SSH_HREF="$SSH_HREF" WS_COMFY_HREF="$COMFY_HREF" WS_DISPLAY_NAME="$DISPLAY_NAME" "$PY" <<'PYEOF'
import json, os, sys

ssh_href = os.environ.get("WS_SSH_HREF", "")
comfy_href = os.environ.get("WS_COMFY_HREF", "")
display_name = os.environ.get("WS_DISPLAY_NAME", "AI-Server")

def f(v):
    if v is None: return "N/A"
    if isinstance(v, float) and v.is_integer(): return str(int(v))
    return str(v)

try:
    d = json.loads(os.environ.get("WS_JSON", ""))
except Exception:
    print("🟡 数据解析失败"); print("---"); print("刷新 | refresh=true"); sys.exit(0)

gpus = d.get("gpus") or []
host = d.get("host", "")
alerts = set(d.get("alerts") or [])

# 信息行 trailer: 平时黑色 / 告警红色 + refresh=true(让行可点击, 否则 macOS 灰显)。
# 不设 font: 用系统默认菜单字体(与 "SSH 进工作站" 等一致)。
def clr(*keys):
    c = "#ff3b30" if any(k in alerts for k in keys) else "black"
    return f"color={c} refresh=true"

def padw(s, width):
    # 按显示宽度补空格(汉字算2宽), 近似对齐 CPU/系统盘/数据盘 的"温度"列。
    w = sum(2 if ord(ch) > 0x2e80 else 1 for ch in s)
    return s + " " * max(0, width - w)

# ---- 菜单栏标题(从左到右): 显存占比% / 温度° / 占用%; 告警时整条变红 ----
if gpus:
    g0 = gpus[0]
    title_alert = ("GPU0_temp" in alerts) or ("GPU0_vram" in alerts)
    title = f"🟢 {f(g0.get('vram_pct'))}% {f(g0.get('temp_c'))}° {f(g0.get('util_pct'))}%"
    print(f"{title} | color=#ff3b30" if title_alert else title)
else:
    print(f"🟢 {host}")

print("---")
print(f"**{display_name}** | md=true {clr()}")
print("---")

# ---- 显卡(单卡, 不再单列标题) ----
if gpus:
    for i, g in enumerate(gpus):
        print(f"{g.get('name','')} | {clr(f'GPU{i}_temp', f'GPU{i}_vram')}")
        print(f"显存 {f(g.get('mem_used_mb'))}/{f(g.get('mem_total_mb'))} MB "
              f"({f(g.get('vram_pct'))}%) | {clr(f'GPU{i}_vram')}")
        print(f"占用 {f(g.get('util_pct'))}%  温度 {f(g.get('temp_c'))}°C  "
              f"功耗 {f(g.get('power_w'))}W | {clr(f'GPU{i}_temp')}")
else:
    print(f"(读不到 nvidia-smi) | {clr()}")

# ---- 内存 ----
print("---")
mem = d.get("mem") or {}
if mem:
    print(f"内存 {f(mem.get('used_gb'))}/{f(mem.get('total_gb'))} GB "
          f"(可用 {f(mem.get('avail_gb'))} GB) | {clr('mem_low')}")
else:
    print(f"内存 (读不到) | {clr()}")

# ---- CPU / 硬盘(系统盘/数据盘: 温度 + 已用比例); padw 近似对齐"温度"列 ----
print("---")
print(f"{padw('CPU', 7)}温度 {f(d.get('cpu_temp_c'))}°C | {clr('cpu_temp')}")
for disk in (d.get("disks") or []):
    label = disk.get("label", "盘")
    print(f"{padw(label, 7)}温度 {f(disk.get('temp_c'))}°C  已用 {f(disk.get('used_pct'))}% "
          f"| {clr(f'disk_{label}_temp')}")

# ---- 快捷操作 ----
print("---")
print(f"SSH 进工作站 | href={ssh_href}")
if comfy_href:
    print(f"打开 Web UI | href={comfy_href}")
print("刷新 | refresh=true")
print(f"更新时间 {d.get('time','')} | {clr()}")
PYEOF
