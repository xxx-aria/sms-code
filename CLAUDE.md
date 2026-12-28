# OTP Bridge — project notes for Claude

Personal utility: one-time codes (OTP) that arrive on the owner's phone appear
automatically on their laptop(s). Not a product; built for the owner's own devices.

## Working agreements (from the owner)

- **Talk to the owner in Ukrainian**, simply; they are new to Claude Code.
- **Everything in the project is English**: app UI, terminal commands/menus, popups,
  notifications, code comments, README, this file, commit messages.
- Work in stages. After each stage: run tests, explain in Ukrainian how to verify it
  by hand, commit with a clear English message, `git push`, then **wait for "далі"**.
- Git only inside this folder. Keys, `.env`, keystores must never be committed
  (`.gitignore` covers them). Codes and keys are never logged.
- Keep this file up to date with every decision, so later requests like
  "change the look / the menu" can be done quickly.

## Devices

- Phone: Samsung Galaxy S26 Ultra, Android 16 (One UI). App installed manually (APK via ADB).
- Laptop: Ubuntu 26.04 LTS, **GNOME Shell 50, Wayland** (verified). Second laptop later; Mac later.

## Stages

| Stage | Scope | Status |
|---|---|---|
| а | Laptop: daemon, 3 modes, clipboard auto-clear, popup (GNOME extension), `otp` CLI + menu, autostart | done |
| б | Pairing (QR + backup code with SAS words), libsodium encryption, replay/age checks, `otp pair/devices/unpair`, `otp dev fake-phone` | next |
| в | Android app: SMS → laptop over Wi-Fi, QR scanner, QS tile, permission checklist, `otp phone setup/update/check` | |
| г | App notifications (Viber etc.), source list with checkboxes, optional dismissal from the shade | |
| ґ | ntfy.sh relay (fallback only when direct LAN fails), still end-to-end encrypted | |
| д | macOS preparation: platform layer for clipboard/popup/autostart | |
| — | Final README: install, pairing, modes, pause, removal | |

## Key decisions (and why)

- **Command name `otp`.** Ubuntu has an obscure, uninstalled `otp` package; ours lives in
  `~/.local/bin`, which comes first in PATH.
- **GNOME Shell extension for popup + clipboard.** On GNOME Wayland normal apps cannot
  position windows or stay on top, and Mutter does not implement `ext-data-control`, so a
  background service cannot use the clipboard without focus-stealing hacks. The extension
  runs inside the shell: free positioning, focus-free clipboard, lock-screen awareness.
  Fallback without it: transient `org.freedesktop.Notifications` popup; clipboard only if
  `wl-clipboard` exists (works on KDE etc., flaky on GNOME).
- **Default mode `both`** (copy + popup). Clear-after default **45 s**, and only clear if the
  clipboard **still contains that code** (`ClearClipboardIf`).
- **Popups never appear on the lock screen.** The extension declares `unlock-dialog` session
  mode only so the clipboard keeps working while locked; a popup that arrives while locked is
  shown after unlock if it is < 2 min old. The clear countdown is counted from arrival.
- **No code storage anywhere.** Codes live only in memory (daemon: until clear/popup close;
  extension: while the popup is visible). `Popup.__repr__` hides the code. Tests assert that
  codes never reach logs. Fallback notifications are `transient` (not kept in the tray).
- **Settings are re-read for every code**, so `otp set …` needs no restart (except `port`).
- **Relay policy (stage ґ):** ntfy only when direct LAN delivery fails (ntfy sees less metadata).
- **Android targetSdk 36** (stage в): Android 17 delays all SMS OTPs by 3 h only for apps
  targeting 37; WebOTP/SMS-Retriever-format SMS are delayed for everyone → fall back to reading
  the default SMS app's notification. Hidden OTPs in notifications (Android 15+) need
  `adb shell cmd appops set --user 0 <pkg> RECEIVE_SENSITIVE_NOTIFICATIONS allow`.
- **Crypto (stage б):** libsodium on both sides (PyNaCl / Android binding), `crypto_box`
  (X25519 + XSalsa20-Poly1305). No home-made algorithms.

## Layout

```
install.sh                         install/update: uv tool install ./laptop, then `otp setup`
laptop/                            Python package (uv project), Python ≥ 3.12
  src/otp_bridge/
    cli.py                         Typer app: every `otp …` command
    menu.py                        interactive menu (questionary) for bare `otp`
    actions.py                     shared actions returning Outcome (CLI + menu)
    status.py                      status snapshot + header panel
    doctor.py                      `otp doctor` checks with fixes
    installer.py                   `otp setup` / `otp uninstall`
    settings.py                    Settings dataclass, SPECS (user keys → validation), pause state
    core.py                        Bridge: modes, clear timers, popup events (platform independent)
    daemon.py                      background service (asyncio) + control commands
    ipc.py                         Unix socket JSON-lines between CLI and daemon
    paths.py                       platformdirs locations (never inside the repo)
    completion.py                  bash completion file (~/.local/share/bash-completion)
    autostart/systemd.py           user unit `otp-bridge.service` (graphical-session.target)
    desktop/base.py                DesktopBackend protocol, Popup, Appearance
    desktop/__init__.py            DesktopSelector: GNOME extension if running, else notification
    desktop/gnome.py               D-Bus client for the extension (dbus-fast)
    desktop/notify.py              fallback backend
    desktop/gnome_setup.py         install/enable/inspect the extension
    desktop/extension/             THE GNOME EXTENSION (metadata.json, extension.js, stylesheet.css)
  tests/                           pytest; tests/gnome/ = headless GNOME Shell harness
```

## The `otp` command

Everyday: `otp` (menu), `otp status`, `otp mode [copy|popup|both]`, `otp pause [30m|2h]`,
`otp resume`, `otp test [code] [-s Source]`.
Look: `otp style [card|pill|bold|minimal]`, `otp position [top-left|top|top-right|center|bottom-left|bottom|bottom-right]`.
Settings: `otp set` (table), `otp set <key> <value>`, `otp set defaults`.
Keys: `mode`, `clear` (10–600 s), `popup-time` (3–120 s), `style`, `position`, `size`
(small|normal|large), `theme` (auto|light|dark), `monitor` (active|primary), `name`, `relay`, `port`.
Service: `otp start|stop|restart`, `otp autostart on|off`, `otp logs [-f]`, `otp doctor`,
`otp uninstall [--yes] [--purge]`, `otp help`, `otp version`.
Hidden: `otp daemon` (systemd runs it), `otp setup` (install.sh runs it).
Planned: `otp pair`, `otp devices`, `otp unpair` (б); `otp phone setup|update|check` (в);
`otp dev fake-phone` (б, testing).

## Files on the laptop (outside the repo)

- `~/.config/otp-bridge/config.toml` — settings
- `~/.local/state/otp-bridge/state.json` — pause state
- `~/.local/share/otp-bridge/` — keys (stage б, mode 0700)
- `$XDG_RUNTIME_DIR/otp-bridge/daemon.sock` — control socket (0600)
- `~/.config/systemd/user/otp-bridge.service`
- `~/.local/share/gnome-shell/extensions/otp-bridge@xxx-aria.github.io/`
- D-Bus: name `io.github.xxx_aria.OtpBridge`, path `/io/github/xxx_aria/OtpBridge`,
  interface `io.github.xxx_aria.OtpBridge.Shell` (Ping, ShowCode, SetClipboard,
  ClearClipboardIf; signals Copied(id), Closed(id) — ids only, never codes).

## Changing the popup look

- Styles live in `desktop/extension/stylesheet.css` (one section per style) and the
  per-style layout in `CodePopup._build()` in `extension.js`. Digit size and popup width
  per style: `METRICS` in `extension.js`; sizes scale via `SIZE_FACTOR`.
- Adding a style: add it to `STYLES` in both `extension.js` and `settings.py`, add a case in
  `_build()`, add CSS, add a screenshot case in `tests/gnome/runner.py`.
- Verify visually without touching the real session:
  `OTP_BRIDGE_GNOME_IT=1 uv run pytest tests/test_gnome_headless.py -s` (prints the screenshot
  folder), then `/usr/bin/python3 tests/gnome/contact_sheet.py <folder>` → `styles-sheet.png`.
- A changed extension is loaded by GNOME only after **log out / log in** (Wayland).
- Bump the version in **three places** together: `laptop/pyproject.toml`,
  `otp_bridge/__init__.py`, `extension/metadata.json` + `VERSION` in `extension.js`
  (a test checks they match).

## Gotchas learned

- St (GNOME Shell toolkit) **breaks with negative margins** (huge bogus widths) and
  **under-measures text with `letter-spacing`** (digits got cut with "…"). Both are banned;
  a test checks the stylesheet, and the code label has ellipsize disabled.
- `St.BoxLayout` uses `orientation`, not the deprecated `vertical`.
- Wayland socket paths must be < 108 bytes: the headless harness puts its runtime dir under
  the real `$XDG_RUNTIME_DIR` (cleaned up, FUSE mounts unmounted).
- platformdirs ignores an `XDG_RUNTIME_DIR` that is not mode 0700 and silently falls back to
  the real one; the test fixture chmods it and asserts isolation.
- `\d` in Python regex matches non-ASCII digits; codes use `[0-9]`.
- Don't use `PrivateTmp=` in the user unit: Ubuntu restricts unprivileged user namespaces.

## Tests

```bash
cd laptop
uv run pytest -q                                   # unit tests (~1.5 s)
OTP_BRIDGE_GNOME_IT=1 uv run pytest -q             # + headless GNOME Shell end-to-end (~20 s)
```
