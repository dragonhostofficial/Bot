#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
echo "===================================="
echo "       DRAGON SPAM GUARD V2"
echo "===================================="
if [ "$EUID" -eq 0 ]; then SUDO=""; else SUDO="sudo"; fi
$SUDO apt-get update
$SUDO apt-get install -y python3 python3-venv python3-pip
python3 -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.txt
echo
echo "Enter configuration:"
read -r -p "Discord Bot Token: " BOT_TOKEN
read -r -p "Admin User ID: " ADMIN_ID
if [ -z "$BOT_TOKEN" ] || ! [[ "$ADMIN_ID" =~ ^[0-9]+$ ]]; then
  echo "Valid bot token and numeric Admin ID are required."
  exit 1
fi
cat > .env <<EOF
DISCORD_TOKEN=$BOT_TOKEN
ADMIN_ID=$ADMIN_ID
EOF
chmod 600 .env
echo
echo "Installation complete. Start with: ./start.sh"
echo "Whitelist, warnings, settings and lockdown restore data are stored in spam_guard.db."
