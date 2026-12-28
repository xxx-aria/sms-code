# OTP Bridge

One-time codes from your phone appear on your laptop automatically: copied to the
clipboard, shown in a small popup, or both. Personal utility for my own devices.

> Work in progress. Done so far: **the laptop side**, **pairing with end-to-end
> encryption** and the **Android app for SMS codes**. Next: codes from app notifications
> (Viber etc.), then the relay for use away from home. The full guide comes at the end.

## Install (laptop, Ubuntu with GNOME)

Requires [uv](https://docs.astral.sh/uv/).

```bash
./install.sh
```

Then **log out and log back in once**, so GNOME loads the popup extension.
Run `./install.sh` again any time to update.

## Try it

```bash
otp test
```

## Pairing

```bash
otp pair
```

Scan the QR code with the phone app, or type the backup code in the app and check that
both screens show the same four words. Pairing is valid for 5 minutes and works on the
same Wi-Fi. If the Ubuntu firewall is on, `otp doctor` shows the one command that lets
the phone in (local network only).

Without a phone yet, a pretend phone can test everything:

```bash
otp pair --uri                                 # terminal 1
otp dev fake-phone pair "otpbridge://pair?…"   # terminal 2
otp dev fake-phone send
```

## Phone app (Android)

Requires JDK 21 and the Android SDK in `~/Android/Sdk` (see CLAUDE.md). On the laptop:

```bash
otp phone setup
```

It explains what to enable on the phone (Developer options, Wireless debugging), connects
over Wi-Fi, builds and installs the app. Later updates: `otp phone update`;
check the phone: `otp phone check`.

## Commands

| Command | What it does |
|---|---|
| `otp` | Menu |
| `otp status` | Is it running, current mode, paired phone |
| `otp mode copy` / `popup` / `both` | Clipboard only / popup only / both (default) |
| `otp pause [30m]` / `otp resume` | Ignore codes for a while |
| `otp test` | Send a made-up code to check everything |
| `otp pair` / `otp devices` / `otp unpair` | Pair, list and remove phones |
| `otp phone setup` / `update` / `check` | Install and check the phone app |
| `otp style` / `otp position` | Popup look (card, pill, bold, minimal) and place |
| `otp set` | All settings; e.g. `otp set clear 60` |
| `otp doctor` | Find and explain problems |
| `otp logs` | Service log (codes are never logged) |
| `otp start` / `stop` / `restart` | Control the background service |
| `otp uninstall` | Remove everything |

## Privacy and security

- Codes are never stored or logged. The clipboard is cleared after 45 s, but only if it
  still holds that code. Popups never show on the lock screen.
- The phone sends only the code and the source name (e.g. "SMS"), never the message.
- Every message is encrypted and signed with libsodium (`crypto_box`); a relay or anyone
  on the network sees only ciphertext. Unknown devices, replays and codes older than
  2 minutes are refused. Details: [docs/protocol.md](docs/protocol.md).
