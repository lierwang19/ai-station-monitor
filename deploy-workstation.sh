#!/bin/bash
# 在工作站部署 ws-monitor 服务。需 sudo。
# 用法(在工作站本机, 或 scp 整个 monitor 目录过去后):
#   sudo bash deploy-workstation.sh
#
# 前置: 已把 monitor.env 配好(尤其 TG_BOT_TOKEN / TG_CHAT_ID)。
#       若还没配, 脚本会从 monitor.env.example 生成一份让你填。

set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="/opt/ws-monitor"
ENV_FILE="/etc/ws-monitor/monitor.env"
UNIT="/etc/systemd/system/ws-monitor.service"

# 必须 root(写 /opt、/etc/systemd)
[ "$(id -u)" -eq 0 ] || { echo "✗ 请用 sudo 运行: sudo bash $0"; exit 1; }

# 服务以普通用户跑(温度/GPU 无需 root)。优先 RUN_USER 环境, 其次 sudo 调用者。
RUN_USER="${RUN_USER:-${SUDO_USER:-}}"
if [ -z "$RUN_USER" ] || [ "$RUN_USER" = "root" ]; then
  echo "✗ 检测不到普通用户(不建议让服务以 root 跑)。"
  echo "  请用: sudo bash $0   (经 sudo 会带上你的用户名)"
  echo "  或显式指定: RUN_USER=你的用户名 sudo -E bash $0"
  exit 1
fi
if ! id "$RUN_USER" >/dev/null 2>&1; then
  echo "✗ 用户 '$RUN_USER' 不存在, 请检查 RUN_USER"; exit 1
fi

echo "==> 安装服务文件到 $APP_DIR"
install -d "$APP_DIR"
install -m 644 "$SRC/ws_monitor.py" "$APP_DIR/ws_monitor.py"

echo "==> 准备配置 $ENV_FILE"
install -d -m 700 "$(dirname "$ENV_FILE")"
if [ ! -f "$ENV_FILE" ]; then
  cp "$SRC/monitor.env.example" "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  echo "!! 已生成 $ENV_FILE。如需 Telegram 告警, 请填 TG_BOT_TOKEN / TG_CHAT_ID 后重跑;"
  echo "   不需要告警则把 ALERT_ENABLED 设为 0, 然后重跑本脚本。"
  echo "   (本次先停在这里, 让你确认配置)"
  exit 1
fi

echo "==> 写 systemd unit (运行用户: $RUN_USER)"
sed "s/^User=.*/User=$RUN_USER/" "$SRC/ws-monitor.service" > "$UNIT"

echo "==> 启用并启动"
systemctl daemon-reload
systemctl enable ws-monitor
systemctl restart ws-monitor
sleep 1
systemctl --no-pager status ws-monitor | head -12 || true

echo ""
echo "✅ 完成。验证:"
echo "  curl -s http://127.0.0.1:19900/dashboard"
echo "  (从其它机器) curl -s http://<工作站IP>:19900/dashboard"
