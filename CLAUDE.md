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
| б | Pairing (QR + backup code with SAS words), libsodium encryption, replay/age checks, `otp pair/devices/unpair`, `otp dev fake-phone` | done |
| в | Android app: SMS → laptop over Wi-Fi, QR scanner, QS tile, permission checklist, `otp phone setup/update/check` | done |
| г | App notifications (Viber etc.), source list with checkboxes, optional dismissal from the shade | done |
| ґ | ntfy.sh relay (fallback only when direct LAN fails), still end-to-end encrypted | done |
| д | macOS preparation: platform layer for clipboard/popup/autostart | done (prepared; not yet run on a Mac — docs/macos.md) |
| — | Final README: install, pairing, modes, pause, removal | next |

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
- **Code format:** 4–8 digits (sent without separators: "482-913" → 482913), or 4–8 Latin
  letters and digits with at least one digit, possibly joined by hyphens, kept exactly as
  shown (`X7K9P2`, `VSJS76-5`, `AB-1234`). A code is taken **whole or not at all** — a
  too-long token is dropped, never cut (bug fixed: "VSJS76-5" once arrived as "VSJS76").
  Google style "G-482913" → 482913. Validated strictly on the phone (CodeDetector) and the
  laptop (`core.DIGITS_RE` / `LETTER_CODE_RE`); the extension's `CODE_RE` is deliberately
  loose (4–16 of [A-Za-z0-9-] with a digit) so format changes never need a re-login. Letter codes are shown in a monospace
  font (`.otpb-alnum`) so 0/O and 1/l are distinguishable. Letter codes are skipped in promo
  messages (знижка, promo, checkout, % off…), units (15min, 10am), links and labelled
  numbers (ID, order, №). 14-digit numbers etc. are never codes (owner agreed).
- **No code storage anywhere.** Codes live only in memory (daemon: until clear/popup close;
  extension: while the popup is visible). `Popup.__repr__` hides the code. Tests assert that
  codes never reach logs. Fallback notifications are `transient` (not kept in the tray).
- **Settings are re-read for every code**, so `otp set …` needs no restart (except `port`).
- **Relay (stage ґ):** ntfy only when direct delivery fails (ntfy sees less metadata). The
  phone posts the **same** encrypted code envelope (compact JSON text, header `Firebase: no`)
  to `<relay>/<topic>`; no receipt comes back ("Sent via the relay (no receipt)"). On mobile
  data (no Wi-Fi/Ethernet) the phone skips direct attempts; on Wi-Fi it tries known hosts,
  then a 2 s NSD lookup, then the relay. The laptop (`relay.py`) keeps one streaming
  subscription `GET <relay>/<topic>/json?since=…` (since=2m after a restart, then the last
  message id), verifies each message like `POST /v1/code`, and drops relay copies of codes
  that already arrived directly (replay). ntfy's default cache is used (ciphertext only,
  useless after 2 min, replays refused) so a brief disconnect loses nothing. Settings:
  `relay` on/off, `relay-server` (https only, default https://ntfy.sh); the pairing welcome
  carries `relay` so the phone uses the same server (phones paired earlier default to
  ntfy.sh). Phone switch: Home → "Away from home → Use the relay" (default on). Pairing
  still needs the same Wi-Fi. Verified against the real ntfy.sh from the laptop (publish
  0.3 s, received) and on the phone (2026-12-29): with Wi-Fi off, the test code and an SMS
  code arrived via the relay; with Wi-Fi on, directly.
- **Android targetSdk 36** (stage в): Android 17 delays all SMS OTPs by 3 h only for apps
  targeting 37; WebOTP/SMS-Retriever-format SMS are delayed for everyone → fall back to reading
  the default SMS app's notification. Hidden OTPs in notifications (Android 15+) need
  `adb shell cmd appops set --user 0 <pkg> RECEIVE_SENSITIVE_NOTIFICATIONS allow`.
- **Crypto:** libsodium on both sides (PyNaCl / Android binding), `crypto_box`
  (X25519 + XSalsa20-Poly1305) with random nonces, BLAKE2b for ids and the word check.
  No home-made algorithms. Full wire format: **`docs/protocol.md`** (the Android app must
  follow it byte for byte; `devphone.py` is the reference phone implementation).
- **Pairing:** one-time sessions of 5 minutes, max 5 wrong attempts.
  QR = laptop public key + 16-byte secret (+ name, addresses, port, relay topic). Backup
  code = 6 digits that only select the session; security comes from a commit-then-reveal
  check of **4 words** (256-word list in `sas_words.py`, 32 bits), like Bluetooth numeric
  comparison. Pairing needs the same Wi-Fi (relay pairing may come in stage ґ).
- **QR is scanned only inside the Android app** (stage в): no `otpbridge://` system deep
  link, so a web page or a stranger's QR code cannot trigger a pairing prompt (pairing a
  phone with an attacker's laptop would send them the codes). Before pairing, the app shows
  the laptop name and asks to confirm. Verified: the terminal QR scans fine from the
  screen with the S26 camera (a generic scanner just can't open the scheme).
- **Replay protection:** one monotonically increasing `seq` per phone (shared across its
  laptops), persisted on the laptop in `devices.json`; accepted only if greater than the
  last one, and only after every other check passed. Plus the 2-minute age limit
  (30 s future tolerance). An older message arriving after a newer one is refused (the
  newer code wins).
- **Re-pairing:** a new key with the same phone name replaces the old entry; the same key
  keeps its counter.
- **Network:** plain HTTP on the LAN (port 47390) because every payload is end-to-end
  encrypted; replies to codes/pairing are sealed so the phone knows it reached the real
  laptop. mDNS `_otpbridge._tcp` lets the phone find the laptop after IP changes.
  The laptop's `ufw` firewall is **on**: the phone needs
  `sudo ufw allow from 192.168.0.0/24 to any port 47390 proto tcp` (doctor prints it with
  the right subnet; the owner must run it, it needs sudo).

## Platform layer and macOS (stage д)

- `otp_bridge/platform.py` decides the OS (`current()` → "linux"/"macos"; tests monkeypatch
  it). Three seams: popup+clipboard (`desktop/`), autostart+logs (`autostart/`), setup+doctor
  branches (`installer.py`, `doctor.py`). Everything else is shared.
- macOS: `desktop/macos.py` — `MacHelperBackend` talks JSON lines to the native helper
  `desktop/macos_helper/OTPPopup.swift` (AppKit, accessory app, non-activating NSPanel,
  buttons accept the first click so focus is never taken; clipboard with
  `org.nspasteboard.ConcealedType` + `.currentHostOnly`; lock screen via
  `CGSSessionScreenIsLocked`, shown after `com.apple.screenIsUnlocked` if < 2 min);
  `MacPasteboardBackend` (pbcopy/pbpaste, no popup) when the helper is not built.
  `desktop/macos_setup.py` builds it with `swiftc` into the data dir and rebuilds when the
  source hash changes. `autostart/launchd.py`: LaunchAgent, KeepAlive on crash only, log
  `~/Library/Logs/otp-bridge.log`.
- **The Swift helper was written without a Mac: never compiled.** First run instructions and
  a test checklist: `docs/macos.md`.
- dbus-fast is Linux-only: GNOME names/version live in `desktop/gnome_ids.py` so setup,
  doctor and the CLI load without D-Bus (a test blocks `dbus_fast` and imports them).
- No bash/zsh completion on macOS yet. netinfo skips macOS virtual interfaces (utun, awdl…).
  `phone.adb_path()` also looks in `~/Library/Android/sdk`.

## Android app (android/)

- Two Gradle modules: **`core`** (plain Kotlin/JVM: `SodiumApi`, `Crypto`, `Protocol`,
  `SasWords`, `CodeDetector`; tested on the laptop with lazysodium-java against
  `docs/test-vectors.json`) and **`app`** (Android: Compose UI, SMS receiver, delivery,
  NSD discovery, QR scanner, QS tile).
- Toolchain: JDK 21 (apt), Android SDK in `~/Android/Sdk` (installed with the new
  `android` CLI — always pass `--no-metrics`; `sdkmanager` is deprecated), Gradle 9.9.4
  wrapper with pinned SHA-256, AGP 9.5.3 (built-in Kotlin), Kotlin 2.5.0, Compose BOM
  2026.12.00, CameraX 1.7.0, ZXing core 3.6.0, lazysodium-android 5.2.0 + JNA 5.19.1 (aar).
- `compileSdk` 37.2 (Compose requires it) but **`targetSdk` 36** (Android 17 SMS-OTP delay
  applies to apps targeting 37). `minSdk` 31, arm64-v8a only. All native libs are 16 KB
  page aligned (checked).
- Package / applicationId: `io.github.xxxaria.otpbridge`.
- Build: `android/build.sh` → `android/dist/otp-bridge.apk` (signed release, R8, ~4 MB).
  The signing key lives in `~/.local/share/otp-bridge/android/` (`release.jks` +
  `keystore.properties`, 0600). Losing it only means: uninstall the app and pair again.
- Tests: `cd android && ./gradlew :core:test` (21 tests incl. ~105 detector messages).
- Phone storage: SharedPreferences `otpbridge` (laptops JSON, `seq`, `active`); phone secret
  key wrapped with an Android Keystore AES-256-GCM key; backups/device transfer disabled.
- Delivery: one `seq` per code (shared by all laptops), last-known host first, then NSD
  lookup of `otp-bridge-<id>`; 409 replay counts as delivered; duplicate code within 90 s
  is sent once. SMS receiver uses `goAsync()` with a 9 s budget.
- UI text is English. Pairing QR is scanned only in-app; a confirm dialog shows the laptop
  name.
- Verified on the owner's S26 Ultra (2026-12-28): install via `otp phone setup`, QR pairing,
  test code and a real SMS all reach the laptop; the ufw rule works (doctor: Firewall ✓).
  The phone reports its own device name ("S26 Ultra пользователя софа"); renaming it on the
  phone and pairing again replaces the entry.
- The phone's default SMS app is **Google Messages** (`com.google.android.apps.messaging`).
  RCS chats there (incl. Gemini, business chats) are **not SMS**: no `SMS_RECEIVED`. Stage г
  should offer Messages as a notification source to catch codes sent via RCS.
- adb over Wi-Fi drops when Wireless debugging is turned off or the phone sleeps;
  `otp phone update/check` reconnect automatically via adb mDNS when it is on again.
- **Notification sources (stage г):** `notify/CodeListener` (NotificationListenerService)
  reads only apps ticked in *Code sources* (`Store.sourceApps`; the visible list is
  `listed_apps`, pre-filled with installed messengers/mail/banks from `AppSources.SUGGESTED`).
  SMS is a separate switch (`smsEnabled`). Texts checked: latest MessagingStyle message, big
  text, text, last inbox line — each prefixed with the title. Group summaries, ongoing,
  >2-min-old and own notifications are skipped. The source label sent is the app name.
- **Hidden codes:** verified in AOSP (android16 `NotificationManagerService
  .isAppTrustedNotificationListenerService`): the app-op
  `RECEIVE_SENSITIVE_NOTIFICATIONS` = allow is enough (no manifest permission), but trust is
  computed only when notification access is enabled/connected → `otp phone setup` allows the
  app-op, then `cmd notification disallow_listener` + `allow_listener` (also turns access on
  without the Settings UI / "restricted settings"). Redacted notifications are detected by
  comparing the text with the system string `redacted_notification_message`; the app then
  warns. The app reads the app-op with `AppOpsManager.unsafeCheckOpNoThrow`.
- **Dismissal** (`dismissAfterSend`, default off): after ≥1 laptop acked, cancel that
  notification; for SMS, the listener removes the SMS app's notification whose text contains
  the code digits (grouped digits allowed, retried for 5 s).
- SMS + Messages notification with the same code: sent once (90 s duplicate window).
- App version 0.2.0 (versionCode 2) adds notifications; 0.2.1 accepts codes split into small groups right after the keyword ("Ваш код: 69 67 1488"; phone numbers have 9+ digits); 0.3.0 adds letter codes; 0.3.1 hyphenated letter codes; 0.4.0 the relay. Laptop otp 0.3.0, extension 0.2.1.
- Verified on the phone (2026-12-28): Gmail and Google Messages (shown as "Сообщения", the
  phone UI is Russian) codes reach the laptop; `otp phone check` shows notification access
  and the hidden-codes app-op as allowed; dismissal works. Samsung turns Wireless debugging
  off by itself; `otp phone setup` now offers to look again instead of asking for a code.
- `otp phone setup|update|check` drives adb over Wi-Fi (Wireless debugging);
  `install.sh` stores the project path in `~/.local/state/otp-bridge/source-dir` so the
  laptop can build the APK.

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
    crypto.py                      libsodium wrappers (box, BLAKE2b, base64url, device ids)
    identity.py                    laptop key pair + relay topic; paired phones (DeviceStore)
    protocol.py                    wire format v1: build (phone side) / open+verify (laptop side)
    pairing.py                     PairingManager: QR + backup-code word-check sessions
    sas_words.py                   the 256 words (must match the Android app)
    receiver.py                    aiohttp endpoint /v1/info, /v1/code, /v1/pair, /v1/pair/sas/*
    discovery.py                   mDNS announce (laptop) + browse (fake phone)
    relay.py                       ntfy relay subscription (RelayListener)
    netinfo.py                     LAN addresses/networks (ifaddr)
    qr.py                          QR code in the terminal (segno, black on white)
    pair_ui.py                     otp pair / devices / unpair screens
    devphone.py                    fake phone (otp dev fake-phone)
    fileio.py                      atomic writes + cross-process file lock
    paths.py                       platformdirs locations (never inside the repo)
    completion.py                  bash completion file (~/.local/share/bash-completion)
    autostart/systemd.py           user unit `otp-bridge.service` (graphical-session.target)
    desktop/base.py                DesktopBackend protocol, Popup, Appearance
    desktop/__init__.py            DesktopSelector: GNOME extension if running, else notification
    desktop/gnome.py               D-Bus client for the extension (dbus-fast)
    desktop/notify.py              fallback backend
    desktop/gnome_setup.py         install/enable/inspect the extension
    desktop/gnome_ids.py           extension D-Bus names + EXTENSION_VERSION (no D-Bus import)
    desktop/extension/             THE GNOME EXTENSION (metadata.json, extension.js, stylesheet.css)
    desktop/macos.py               macOS backends: OTPPopup helper / pbcopy fallback
    desktop/macos_setup.py         build the Swift helper (swiftc)
    desktop/macos_helper/          OTPPopup.swift (native macOS popup + clipboard helper)
    platform.py                    which OS; overview of the platform layer
    autostart/launchd.py           macOS LaunchAgent
  tests/                           pytest; tests/gnome/ = headless GNOME Shell harness
```

## The `otp` command

Everyday: `otp` (menu), `otp status`, `otp mode [copy|popup|both]`, `otp pause [30m|2h]`,
`otp resume`, `otp test [code] [-s Source]`.
Look: `otp style [card|pill|bold|minimal]`, `otp position [top-left|top|top-right|center|bottom-left|bottom|bottom-right]`.
Settings: `otp set` (table), `otp set <key> <value>`, `otp set defaults`.
Keys: `mode`, `clear` (10–600 s), `popup-time` (3–120 s), `style`, `position`, `size`
(small|normal|large), `theme` (auto|light|dark), `monitor` (active|primary), `name`, `relay`,
`relay-server`, `port`.
Service: `otp start|stop|restart`, `otp autostart on|off`, `otp logs [-f]`, `otp doctor`,
`otp uninstall [--yes] [--purge]`, `otp help`, `otp version`.
Phones: `otp pair [--uri]`, `otp devices`, `otp unpair [name|id] [--yes]`,
`otp phone setup | update [--no-rebuild] | check`.
Hidden: `otp daemon` (systemd runs it), `otp setup` (install.sh runs it),
`otp dev fake-phone pair <link> | pair --code 123-456 [--host] | send [code] [-s Source] [--age s] [--via auto|lan|relay] | replay | laptops | forget`.

## Files on the laptop (outside the repo)

- `~/.config/otp-bridge/config.toml` — settings
- `~/.local/state/otp-bridge/state.json` — pause state
- `~/.local/share/otp-bridge/` (mode 0700): `identity.json` (laptop secret key + relay
  topic, 0600), `devices.json` (paired phones: public keys, names, counters, last seen —
  no codes, 0600), `.lock`, and `dev-fake-phone.json` only if the fake phone was used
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
- The extension has its **own version** (`desktop/gnome_ids.py: EXTENSION_VERSION`, plus
  `extension/metadata.json` and `VERSION` in `extension.js`; a test checks they match). Bump
  it only when the extension changes (that needs a log out/in); the `otp` version
  (`laptop/pyproject.toml` + `otp_bridge/__init__.py`) is independent.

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
- The mDNS announcement needs ~1.5 s of probing after the service starts.
- lazysodium-java (core tests only) needs Java 21: the core test classpath requests JVM 21
  while main code stays on 17.
- Compose 1.13 libraries refuse to build against android-37.0: use
  `compileSdk { version = release(37) { minorApiLevel = 2 } }`.
- The Gradle wrapper distribution was pre-seeded in `~/.gradle/wrapper/dists` (hash dir =
  base36 MD5 of the URL) to avoid downloading it twice.
- Long links printed with rich must use `soft_wrap=True`, or copying them from the
  terminal includes hard line breaks.
- The QR code needs the whole code on screen (about 53×28 cells). Printed text is never
  redrawn, so `otp pair` re-checks the window size while waiting and prints the QR as soon
  as it fits; the message states the needed and current size.
- Only one pairing session exists. Running `otp pair` against the real daemon (including
  my own manual tests) restarts a session the owner may have open; the older window now
  notices the new session id and stops with a clear message. Don't test pairing on the
  real daemon while the owner is pairing.

## Tests

```bash
cd laptop
uv run pytest -q                                   # unit + end-to-end over sockets (~2.5 s)
OTP_BRIDGE_GNOME_IT=1 uv run pytest -q             # + headless GNOME Shell end-to-end (~20 s)
```

Manual check of pairing without a phone: terminal 1 `otp pair --uri`; terminal 2
`otp dev fake-phone pair "<link>"` (or `--code 123-456` for the word check), then
`otp dev fake-phone send`, `… replay`, `… send --age 200`. Clean up with
`otp unpair "Fake phone" --yes` and `otp dev fake-phone forget`.
