# OTP Bridge protocol, version 1

How a phone pairs with a laptop and sends codes. The laptop implementation is
`laptop/src/otp_bridge/protocol.py` + `pairing.py` + `receiver.py`; the reference phone
implementation is `devphone.py` (`otp dev fake-phone`). The Android app must match
this document byte for byte.

## Building blocks (libsodium only)

| Purpose | Function |
|---|---|
| Key pair | `crypto_box_keypair` (X25519) |
| Encrypt + authenticate | `crypto_box_easy(message, nonce24, recipient_pk, sender_sk)` → MAC(16) ‖ ciphertext |
| Decrypt + verify | `crypto_box_open_easy` |
| Random | `randombytes_buf` |
| Hash | `crypto_generichash` (BLAKE2b, unkeyed) |

- Every box uses a fresh random 24-byte nonce.
- Binary values in JSON and links: **URL-safe base64 without padding**.
- JSON: UTF-8. Timestamps: milliseconds since the Unix epoch.
- **Device id** = lowercase hex of `BLAKE2b-64("otp-bridge/v1/id" ‖ public_key)` (16 chars).
- A **sealed** object is `{"v":1, "n":<nonce>, "c":<box(JSON)>}`.

## Discovery (mDNS / DNS-SD)

The laptop announces `_otpbridge._tcp.local.`, instance `otp-bridge-<laptop id>`, with
TXT records `v=1`, `id=<laptop id>`, `name=<laptop name>`, `pairing=1|0`. On Android use
`NsdManager`. The phone remembers each laptop's id and last address; it resolves the
address by id before sending, falling back to the last known address.

Default port: 47390 (TCP, HTTP). All endpoints are under `/v1/`.

## Pairing by QR code

`otp pair` shows a QR code with this link (one-time, valid 5 minutes):

```
otpbridge://pair?v=1&k=<laptop pk>&s=<secret 16 bytes>&n=<laptop name>&h=<ip>,<ip>&p=<port>&t=<relay topic>
```

The laptop id is computed from `k`. `t` is the laptop's ntfy topic (stage ґ); treat it
like a password.

**`POST /v1/pair`**, body:

```json
{"v":1, "pk":"<phone pk>", "n":"…", "c":"<box(phone_sk → laptop_pk)>"}
```

with the box containing `{"secret":"<s>", "name":"Galaxy S26 Ultra", "platform":"android"}`.

Reply `200`: a sealed object (laptop → phone) containing
`{"ok":true, "id":"<laptop id>", "name":"…", "topic":"…", "relay":"https://ntfy.sh", "port":47390}`
(`relay` = the ntfy server the laptop listens on; default `https://ntfy.sh` if missing). The phone must
open it with the laptop key from the QR code: this proves it talked to the real laptop.

## Pairing by backup code (same Wi-Fi, word check)

The laptop also shows a 6-digit code such as `482-913`. The code only selects the
pairing session. Security comes from the word check:

1. **`POST /v1/pair/sas/start`** `{"v":1, "code":"482913", "pk":"<phone pk>", "name":"…"}`
   → `{"v":1, "session":"<id>", "pk":"<laptop pk>", "commit":"<C>"}`
   where `C = BLAKE2b-256("otp-bridge/v1/sas-commit" ‖ laptop_pk ‖ phone_pk ‖ Nl)` and
   `Nl` is the laptop's random 32-byte nonce.
2. **`POST /v1/pair/sas/reveal`** `{"v":1, "session":"…", "nonce":"<Np, 32 random bytes>"}`
   → `{"v":1, "nonce":"<Nl>"}`.
   The phone **must** check that `C` matches `Nl`; otherwise it stops (an attack).
3. Both sides compute
   `W = BLAKE2b-32bit("otp-bridge/v1/sas" ‖ phone_pk ‖ laptop_pk ‖ Np ‖ Nl)` and show
   the four words `WORDS[W[0]] … WORDS[W[3]]` from `laptop/src/otp_bridge/sas_words.py`.
4. The user compares them. The phone sends **`POST /v1/pair/sas/confirm`**: a sealed
   object (phone → laptop) with `{"confirm": true|false}` plus `"session"`. The request
   waits (up to 2 minutes) until the laptop user answers too. On success the reply is the
   same sealed welcome as for QR pairing; otherwise `403 rejected`.
5. **`POST /v1/pair/sas/cancel`** `{"session":"…"}` lets the phone abort.

Because the laptop commits to `Nl` before it sees `Np`, an attacker in the middle can
make the words match only with probability 2⁻³². Five wrong codes or secrets close the
session.

## Sending a code

**`POST /v1/code`**, body:

```json
{"v":1, "from":"<phone id>", "n":"…", "c":"<box(phone_sk → laptop_pk)>"}
```

The box contains:

```json
{"to":"<laptop id>", "seq":42, "ts":1766890000000, "code":"482913", "src":"SMS"}
```

- `seq`: a counter that only goes up. The phone keeps a single counter for all laptops
  and persists it.
- `code`: 4–8 ASCII digits (no separators), or 4–8 ASCII letters and digits with at least
  one digit, possibly joined by single hyphens, exactly as shown (e.g. `X7K9P2`, `VSJS76-5`). `src`: the source name (at most 40 characters are shown).
- The phone sends only the code and the source name, never the message text.

The laptop checks, in this order: known sender → box opens → `to` is this laptop →
fields valid → `ts` not older than 120 s and not more than 30 s in the future → `seq`
greater than the last accepted one (then stores it).

Reply `200`: a sealed object (laptop → phone) with
`{"ack":42, "result":"copied+shown|copied|shown|paused|failed", "ts":…}`.

## Relay (ntfy), when direct delivery fails

If no address of the laptop answers (different network, guest Wi-Fi, firewall), the phone
POSTs the **same** code envelope as compact JSON text to `<relay>/<topic>` with the header
`Firebase: no`. The laptop holds a streaming subscription `GET <relay>/<topic>/json?since=…`
and treats each `message` event's `message` field exactly like a `POST /v1/code` body: same
checks (sender, recipient, age, replay). There is no reply through the relay, so the phone
reports "sent via the relay" without a receipt. ntfy sees only ciphertext, the topic name,
times and IP addresses. If the direct attempt actually arrived and the relay copy follows,
the laptop drops the copy as a replay. Pairing still needs the same Wi-Fi.

## Errors

Error replies are plain JSON `{"error":"<reason>", …}`:

| HTTP | reason | Meaning for the phone |
|---|---|---|
| 400 | `malformed`, `unsupported-version` | bug or wrong version |
| 403 | `unknown-device` | this phone is not paired (or was unpaired): ask to pair again |
| 403 | `rejected`, `wrong-recipient` | signature or secret wrong |
| 403 | `wrong-code` (+`attempts_left`) | wrong backup code |
| 408 | `timeout` | the laptop user did not answer |
| 409 | `replay` | already received (fine to ignore) |
| 409 | `not-pairing`, `busy`, `not-ready` | the laptop is not in pairing mode / another phone is pairing |
| 413 | — | body larger than 16 KB |
| 422 | `stale` (+`now`) | too old: compare `now` with the phone clock and warn if they differ |
| 429 | `rate-limited` | too many refusals from this address: wait a minute |

`GET /v1/info` → `{"app":"otp-bridge","v":1,"version":"…","id":"…","name":"…","pairing":false,"now":…}`
(no secrets; useful for diagnostics and clock comparison).
