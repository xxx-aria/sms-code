"""A pretend OTPPopup helper for tests: speaks the same JSON-lines protocol.

On "show" it acts as if the user clicked Copy right away (sets its clipboard, emits
"copied"), then "closed". Extra test-only command: {"cmd":"dump","req"} replies with
the clipboard content.
"""

import json
import sys

clipboard = ""


def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    try:
        r = json.loads(line)
    except ValueError:
        continue
    cmd = r.get("cmd")
    if cmd == "show":
        clipboard = r["code"]
        emit({"event": "copied", "id": r["id"]})
        emit({"event": "closed", "id": r["id"]})
    elif cmd == "set_clipboard":
        clipboard = r["text"]
    elif cmd == "clear_if":
        same = clipboard == r["text"]
        if same:
            clipboard = ""
        emit({"event": "reply", "req": r["req"], "result": same})
    elif cmd == "ping":
        emit({"event": "reply", "req": r["req"], "result": "1"})
    elif cmd == "dump":
        emit({"event": "reply", "req": r["req"], "result": clipboard})
