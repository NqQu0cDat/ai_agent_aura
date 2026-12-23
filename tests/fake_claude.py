#!/usr/bin/env python3
"""Claude Code giả để thử lõi mà không tốn hạn mức. FAKE_MODE nằm trong tệp cạnh dữ liệu thử."""
import json
import os
import pathlib
import sys
import time

here = pathlib.Path(os.environ["HOME"])
mode = (here / "mode").read_text().strip()
with open(here / "calls.jsonl", "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "env": dict(os.environ)}) + "\n")
if sys.argv[1:3] == ["auth", "status"]:
    method = {"apikey": "api_key", "loggedout": "none"}.get(mode, "claude.ai")
    print(json.dumps({"loggedIn": method != "none", "authMethod": method, "apiProvider": "firstParty"}))
    sys.exit(method == "none")


def out(**event):
    print(json.dumps(event), flush=True)


prompt = sys.stdin.read()
if mode == "stale" and "--resume" in sys.argv:
    print("No conversation found with session ID: x", file=sys.stderr)
    sys.exit(1)
out(type="system", subtype="init", session_id="s1", apiKeySource="ANTHROPIC_API_KEY" if mode == "initkey" else "none")
if mode == "initkey":
    time.sleep(3)
    (here / "leaked").write_text("đã chạy tiếp")
if mode == "slow":
    time.sleep(30)
if mode == "limit":
    out(type="rate_limit_event", rate_limit_info={"status": "rejected", "resetsAt": time.time() + 7200})
    time.sleep(30)
if mode == "limittext":
    out(type="result", subtype="success", is_error=True, result="You've hit your session limit · resets 3pm")
    sys.exit(1)
extra = {"structured_output": {"a": 1}} if "--json-schema" in sys.argv else {}
out(type="result", subtype="success", is_error=False, session_id="s1", result="trả lời: " + prompt, **extra)
