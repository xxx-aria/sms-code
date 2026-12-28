# OTP Bridge

One-time codes from your phone appear on your laptop automatically: copied to the
clipboard, shown in a small popup, or both. Personal utility for my own devices.

> Work in progress. Done so far: **the laptop side** (stage a).
> Next: pairing and encryption, then the Android app. The full guide comes at the end.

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

## Commands

| Command | What it does |
|---|---|
| `otp` | Menu |
| `otp status` | Is it running, current mode |
| `otp mode copy` / `popup` / `both` | Clipboard only / popup only / both (default) |
| `otp pause [30m]` / `otp resume` | Ignore codes for a while |
| `otp test` | Send a made-up code to check everything |
| `otp style` / `otp position` | Popup look (card, pill, bold, minimal) and place |
| `otp set` | All settings; e.g. `otp set clear 60` |
| `otp doctor` | Find and explain problems |
| `otp logs` | Service log (codes are never logged) |
| `otp start` / `stop` / `restart` | Control the background service |
| `otp uninstall` | Remove everything |

## Privacy

Codes are never stored or logged. The clipboard is cleared after 45 s, but only if it
still holds that code. Popups never show on the lock screen.
