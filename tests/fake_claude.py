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
if "--input-format" in sys.argv:
    content = json.loads(prompt)["message"]["content"]
    prompt = content[-1]["text"] + f" [{sum(c['type'] == 'image' for c in content)} ảnh]"
model = sys.argv[sys.argv.index("--model") + 1]
if mode == "stale" and "--resume" in sys.argv:
    print("No conversation found with session ID: x", file=sys.stderr)
    sys.exit(1)
out(type="system", subtype="init", session_id="s1", model={"sonnet": "claude-sonnet-5-6"}.get(model, model), apiKeySource="ANTHROPIC_API_KEY" if mode == "initkey" else "none")
if prompt == "/usage":
    limits = [{"kind": "session", "group": "session", "percent": 23, "resets_at": "2099-12-23T14:00:00Z",
               "severity": "normal", "is_active": True},
              {"kind": "weekly_all", "group": "weekly", "percent": 84.4, "resets_at": "2099-12-26T01:00:00.123456+00:00",
               "severity": "warning", "is_active": False}]
    report = {"rate_limits": None if mode == "nousage" else
              {"limits": limits, "extra_usage": {"is_enabled": mode == "credits"}}}
    out(type="assistant", message={"content": []}, usage_report=report)
    out(type="result", subtype="success", is_error=False, result="")
    sys.exit()
if mode == "initkey":
    time.sleep(3)
    (here / "leaked").write_text("đã chạy tiếp")
if mode == "stream":
    def delta(text):
        out(type="stream_event", parent_tool_use_id=None,
            event={"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}})
    answer = (here / "answer.md").read_text("utf-8") if (here / "answer.md").exists() else "**Xin** chào"
    out(type="stream_event", parent_tool_use_id=None, event={"type": "message_start"})
    out(type="assistant", parent_tool_use_id=None,
        message={"content": [{"type": "tool_use", "name": "WebSearch", "input": {"query": "giá vé"}}]})
    time.sleep(0.5)
    out(type="stream_event", parent_tool_use_id=None, event={"type": "message_start"})
    for i in range(0, len(answer), 40):
        delta(answer[i:i + 40])
        time.sleep(0.05)
    if (here / "wait").exists():
        time.sleep(30)
    out(type="result", subtype="success", is_error=False, session_id="s1", result=answer)
    sys.exit()
if mode == "slow":
    time.sleep(30)
if mode == "limit":
    out(type="rate_limit_event", rate_limit_info={"status": "rejected", "resetsAt": time.time() + 7200})
    time.sleep(30)
if mode == "limittext":
    out(type="result", subtype="success", is_error=True, result="You've hit your session limit · resets 3pm")
    sys.exit(1)
structured = json.loads((here / "structured.json").read_text("utf-8")) if (here / "structured.json").exists() else {"a": 1}
extra = {"structured_output": structured} if "--json-schema" in sys.argv else {}
(here / "prompt.txt").write_text(prompt, "utf-8")
out(type="result", subtype="success", is_error=False, session_id="s1", result="trả lời: " + prompt, **extra)
