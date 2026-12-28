#!/usr/bin/env bash
# Starts a throwaway headless GNOME Shell (own HOME, own D-Bus session) and runs
# runner.py inside it. Your real desktop session and settings are never touched.
# Usage: run_headless.sh OUT_DIR
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
out="$(mkdir -p "$1" && cd "$1" && pwd)"
root="$out/env"
rm -rf "$root"
mkdir -p "$root/home/.local/share/gnome-shell/extensions"
# Wayland socket paths are limited to 108 bytes, so the runtime dir must be short.
run_dir="$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/otpb-it.XXXXXX")"
chmod 700 "$run_dir"
cleanup() {
  # Desktop services of the throwaway session may have mounted FUSE dirs here.
  for m in "$run_dir/doc" "$run_dir/gvfs"; do
    fusermount3 -uz "$m" 2>/dev/null || fusermount -uz "$m" 2>/dev/null || true
  done
  rm -rf "$run_dir" 2>/dev/null || true
}
trap cleanup EXIT

ext_dir="$root/home/.local/share/gnome-shell/extensions"
cp -r "$here/../../src/otp_bridge/desktop/extension" "$ext_dir/otp-bridge@xxx-aria.github.io"
cp -r "$here/helper-extension" "$ext_dir/test-helper@otp-bridge.test"

python="${PYTHON:-$(command -v python3)}"

env -i \
  HOME="$root/home" \
  XDG_CONFIG_HOME="$root/home/.config" \
  XDG_DATA_HOME="$root/home/.local/share" \
  XDG_CACHE_HOME="$root/home/.cache" \
  XDG_STATE_HOME="$root/home/.local/state" \
  XDG_RUNTIME_DIR="$run_dir" \
  XDG_CURRENT_DESKTOP=GNOME \
  LANG=C.UTF-8 \
  PATH="$PATH" \
  dbus-run-session -- "$python" "$here/runner.py" "$out"
