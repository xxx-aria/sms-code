#!/usr/bin/env bash
# Installs (or updates) OTP Bridge on this laptop:
#   - the `otp` command (in ~/.local/bin, via uv)
#   - the GNOME Shell extension for popups and the clipboard
#   - the background service with autostart at login
# Run it again any time to update to the current version of this folder.
set -euo pipefail

cd "$(dirname "$0")"

bold=$'\e[1m'; cyan=$'\e[36m'; red=$'\e[31m'; reset=$'\e[0m'

if ! command -v uv >/dev/null 2>&1; then
  echo "${red}uv is not installed.${reset}"
  echo "Install it with:  curl -LsSf https://astral.sh/uv/install.sh | sh"
  exit 1
fi

echo "${cyan}${bold}Installing the otp command…${reset}"
uv tool install --force --reinstall --quiet ./laptop

OTP="$HOME/.local/bin/otp"
if [[ ! -x "$OTP" ]]; then
  OTP="$(command -v otp)"
fi

"$OTP" setup --source "$(pwd)"
