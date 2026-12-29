# OTP Bridge on macOS

**Status: prepared, not yet run on a Mac.** All macOS-specific code exists and its Python
side is tested on Linux with pretend macOS tools (`tests/test_macos.py`). The native popup
helper (Swift) was written without a Mac to compile it, so the first build may need small
fixes. Everything else (protocol, encryption, pairing, Wi-Fi, relay, CLI, menu) is shared
with Linux and already proven on the owner's laptop and phone.

## What is different on macOS

| Part | Linux (GNOME) | macOS |
|---|---|---|
| Popup + clipboard | GNOME Shell extension | `OTPPopup` helper (`laptop/src/otp_bridge/desktop/macos_helper/OTPPopup.swift`), built by `otp setup` |
| Without that piece | desktop notification | clipboard only via `pbcopy`/`pbpaste`, no popup (a notification would stay in Notification Center = a log of codes) |
| Autostart + logs | systemd user unit, journal | launchd LaunchAgent `~/Library/LaunchAgents/io.github.xxx-aria.otp-bridge.plist`, log `~/Library/Logs/otp-bridge.log` |
| Files | `~/.config/otp-bridge`, `~/.local/share/otp-bridge` | `~/Library/Application Support/otp-bridge` (settings, keys, helper) |
| Firewall | ufw rule (sudo) | macOS asks once to allow incoming connections: click **Allow** |
| Tab completion | bash | not yet (zsh) |

The helper keeps codes private like the extension does: the clipboard item is marked
*concealed* (`org.nspasteboard.ConcealedType`, clipboard managers skip it) and *current
host only* (no Universal Clipboard to the iPhone); popups never show on the lock screen;
a code is kept in memory only while its popup is visible.

## First run on a Mac

1. Install the Xcode Command Line Tools (for `swiftc`) and uv:
   ```bash
   xcode-select --install
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```
2. Get the project and install:
   ```bash
   git clone git@github.com:xxx-aria/sms-code.git && cd sms-code && ./install.sh
   ```
   Expected: "Popup helper built", "Background service running".
3. If the helper does not build, see the compiler's message directly:
   ```bash
   swiftc -O -o /tmp/OTPPopup laptop/src/otp_bridge/desktop/macos_helper/OTPPopup.swift -framework AppKit
   ```
   Fix the Swift file, run `./install.sh` again (it rebuilds when the source changes).
4. `otp test` → a popup at the top right, the code on the clipboard. `otp doctor` → all green.
   When macOS asks whether Python / otp may accept incoming connections, click **Allow**.
5. Pair the phone as on Linux: `otp pair`, then *Pair a laptop* in the app. The phone sends
   every code to all paired laptops. (`otp phone …` is only needed on the laptop that
   installs the app; on a Mac the Android SDK would live in `~/Library/Android/sdk`.)

## Checklist for the first test on the Mac

- [ ] The popup appears without taking keyboard focus from the app you are typing in.
- [ ] *Copy* and a click on the digits work on the first click.
- [ ] The clipboard is cleared after 45 s, but not if you copied something else meanwhile.
- [ ] A clipboard manager (e.g. Maccy, Raycast) does not keep the code.
- [ ] The code does not appear on the iPhone's clipboard (Universal Clipboard).
- [ ] No popup on the lock screen; after unlocking, a code younger than 2 minutes appears.
- [ ] Styles (`otp style`), positions and sizes look right; light and dark mode.
- [ ] `kill -9` of the service → launchd restarts it; `otp stop` → stays stopped until login.
- [ ] `otp logs` shows the log; codes never appear in it.
- [ ] The phone finds the Mac on the Wi-Fi (mDNS next to macOS's own mDNSResponder) and,
      away from home, via the relay.

## Where to change what

- Popup look and behaviour: `OTPPopup.swift` (class `Popup`); the service side is
  `laptop/src/otp_bridge/desktop/macos.py` (JSON-lines protocol at the top of the Swift file).
- Building: `laptop/src/otp_bridge/desktop/macos_setup.py`.
- Autostart: `laptop/src/otp_bridge/autostart/launchd.py`.
- System checks: `laptop/src/otp_bridge/doctor.py` (macOS branches), setup in `installer.py`.
