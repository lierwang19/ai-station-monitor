#!/bin/bash
# 给 hermes 安装"查工作站状态"技能 —— 从外部以 root 操作, 改完 chown 回 hermes。
# 绝不让 hermes agent 自己改自己的文件(见部署笔记教训)。
#
# 用法(在工作站, 需 sudo):
#   sudo bash install-hermes-skill.sh
#
# 脚本会:
#   1. 探测 hermes 技能目录(优先 ~/.hermes/skills)
#   2. 备份同名旧技能(若有)
#   3. 复制 SKILL.md 进去, chown hermes:hermes
#   4. 提示重启 hermes 网关使技能生效

set -euo pipefail

HERMES_USER="${HERMES_USER:-hermes}"
[ "$(id -u)" -eq 0 ] || { echo "✗ 请用 sudo 运行: sudo bash $0"; exit 1; }
HERMES_HOME="$(getent passwd "$HERMES_USER" | cut -d: -f6)"
[ -z "$HERMES_HOME" ] && { echo "找不到用户 $HERMES_USER 的 home(可用 HERMES_USER=xxx 指定)"; exit 1; }

SKILL_NAME="workstation-status"
SRC_DIR="$(cd "$(dirname "$0")" && pwd)/hermes-skill"
[ -f "$SRC_DIR/SKILL.md" ] || { echo "缺少 $SRC_DIR/SKILL.md"; exit 1; }

# hermes 必须已安装
[ -d "$HERMES_HOME/.hermes" ] || { echo "✗ 找不到 $HERMES_HOME/.hermes, hermes 似乎未安装"; exit 1; }

# 探测技能目录(不同版本可能不同, 取已存在的; 默认 ~/.hermes/skills)
SKILLS_DIR=""
for cand in "$HERMES_HOME/.hermes/skills" "$HERMES_HOME/.hermes/Skills"; do
  if [ -d "$cand" ]; then SKILLS_DIR="$cand"; break; fi
done
[ -z "$SKILLS_DIR" ] && SKILLS_DIR="$HERMES_HOME/.hermes/skills"
mkdir -p "$SKILLS_DIR"

# 安全校验: 拒绝符号链接, 且解析后的真实路径必须在 hermes home 内
# (防止 skills 目录被替换成软链导致 root chown 影响面扩大)
[ -L "$SKILLS_DIR" ] && { echo "✗ $SKILLS_DIR 是符号链接, 拒绝操作"; exit 1; }
HERMES_HOME_REAL="$(realpath "$HERMES_HOME")"
SKILLS_REAL="$(realpath "$SKILLS_DIR")"
case "$SKILLS_REAL/" in
  "$HERMES_HOME_REAL"/*) : ;;
  *) echo "✗ 技能目录 $SKILLS_REAL 不在 $HERMES_HOME_REAL 内, 拒绝操作"; exit 1 ;;
esac

echo "技能目录: $SKILLS_DIR"
DEST="$SKILLS_DIR/$SKILL_NAME"

# 备份旧技能
if [ -e "$DEST" ]; then
  BK="$DEST.bak.$(date +%Y%m%d%H%M%S)"
  echo "备份旧技能 -> $BK"
  mv "$DEST" "$BK"
fi

mkdir -p "$DEST"
cp "$SRC_DIR/SKILL.md" "$DEST/SKILL.md"
chmod 644 "$DEST/SKILL.md"
# 只 chown 新装的技能子目录(不动整个 skills 目录)
chown -R "$HERMES_USER:$HERMES_USER" "$DEST"

echo "✅ 已安装技能到 $DEST"
echo "下一步: 重启 hermes 网关使其生效:"
echo "  sudo -u $HERMES_USER -i hermes gateway restart"
echo "然后在 Telegram 问: 工作站现在状态怎么样?"
