#!/usr/bin/env python3
"""
stop-circling – a Claude Code hook that notices when the agent is going in circles and makes it stop and talk.

Confidence can't be read from outside, but the behavioural signature of NOT stopping can: repeated failed tool calls,
and repeated work on the same target after failures. When that signature shows up, the hook blocks the next step and
asks Claude to write three lines – what it tried, what the signal says, what it doesn't know – and to ask the user
before trying again.

Inspired by an essay by Kubíček: "The model knows it doesn't know. It just doesn't know yet when to stop."

Events:
  PostToolUse (Bash / PowerShell / Edit / MultiEdit / Write): record the call, judge whether it failed, fire when circling.
  UserPromptSubmit: reset – a new message from the user is a new conversation about the problem.

State lives per session in ~/.claude/circling/<session_id>.json; every fire is appended to ~/.claude/circling/log.txt.
"""
import json, os, re, sys, time

# ---------------------------------------------------------------- knobs
CONSECUTIVE_FAILURES = 3      # this many failed calls in a row → fire
SAME_TARGET_HITS = 4          # this many touches of one target within the window …
SAME_TARGET_FAILS = 2         # … with at least this many failures among them → fire
WINDOW = 10                   # calls remembered
QUIET_AFTER_FIRE = 5          # calls to let pass before firing again (unless reset by a new prompt)

TOOLS = ("Bash", "PowerShell", "Edit", "MultiEdit", "Write")
EDIT_TOOLS = ("Edit", "MultiEdit", "Write")

# Edit / Write responses echo the file content back. Judging that text would turn every file that merely CONTAINS
# the word "error" into a failure, so for edit tools only the tool's own messages count, never the content.
CONTENT_KEYS = {"content", "originalFile", "structuredPatch", "oldString", "newString", "old_string", "new_string",
                "edits", "filePath", "file_path", "type", "userModified", "replaceAll"}
EDIT_FAIL_MARKERS = [r"String to replace not found", r"File has not been read", r"has been modified since",
                     r"Found \d+ matches of the string", r"(?i)permission denied"]

# Output that means "this call failed". Add markers your own tests or build tools print.
FAIL_MARKERS = [
    r"Traceback \(most recent call last\)",
    r"AssertionError",
    r"(?i)\berror\b(?!s? (?:handling|log|free))",
    r"String to replace not found", r"File has not been read",
    r"(?m)^FAILED\b", r"BUILD FAILED", r"(?i)command not found", r"No such file or directory",
    r"exit code [1-9]", r"Exit code [1-9]",
]
# A verdict on the LAST line that outweighs an error word earlier in the output.
OK_MARKERS = [r"\(ok\)", r"^ok$", r"BUILD SUCCESSFUL"]

# File extensions recognised as "the target" inside a shell command.
TARGET_EXT = "py|js|ts|tsx|jsx|json|jsonl|md|sh|ps1|html|css|java|kt|gradle|cs|go|rs|c|h|cpp|hpp|toml|yaml|yml|txt"

DIR = os.path.join(os.path.expanduser("~"), ".claude", "circling")
os.makedirs(DIR, exist_ok=True)


def text_of(x):
    if x is None: return ""
    if isinstance(x, str): return x
    if isinstance(x, dict):
        parts = []
        for k in ("stdout", "stderr", "output", "error", "message", "content", "result"):
            v = x.get(k)
            if v: parts.append(text_of(v))
        if not parts: parts.append(json.dumps(x, ensure_ascii=False)[:4000])
        return "\n".join(parts)
    if isinstance(x, list): return "\n".join(text_of(i) for i in x)
    return str(x)


def failed(tool, resp):
    if isinstance(resp, dict):
        for k in ("exit_code", "exitCode", "code"):
            v = resp.get(k)
            if isinstance(v, int) and v != 0: return True
        if resp.get("is_error") or resp.get("isError"): return True
        if resp.get("interrupted"): return False
    if tool in EDIT_TOOLS:
        msg = resp if not isinstance(resp, dict) else {k: v for k, v in resp.items() if k not in CONTENT_KEYS}
        text = text_of(msg) if msg else ""
        return any(re.search(m, text) for m in EDIT_FAIL_MARKERS)
    tail = text_of(resp)[-6000:]
    if any(re.search(m, tail) for m in FAIL_MARKERS):
        last = tail.strip().splitlines()[-1] if tail.strip() else ""
        if any(re.search(m, last) for m in OK_MARKERS): return False
        return True
    return False


def target_of(tool, inp):
    """What the call works on: the file name for edits, the first file named in a command, else the command head."""
    if tool in ("Edit", "MultiEdit", "Write"):
        return (inp.get("file_path") or "?").replace("\\", "/").split("/")[-1]
    cmd = inp.get("command") or ""
    m = re.findall(r"[\w./\\-]+\.(?:%s)\b" % TARGET_EXT, cmd)
    if m:
        return m[0].replace("\\", "/").split("/")[-1]
    head = re.sub(r"\d+", "#", cmd.strip().split("\n")[0])[:60]
    return head or "?"


def load(path):
    try:
        with open(path, encoding="utf-8") as f: return json.load(f)
    except Exception:
        return {"calls": [], "quiet": 0}


def save(path, st):
    with open(path, "w", encoding="utf-8") as f: json.dump(st, f, ensure_ascii=False)


def main():
    try:
        ev = json.load(sys.stdin)
    except Exception:
        return
    sid = re.sub(r"[^\w-]", "_", str(ev.get("session_id") or "default"))
    path = os.path.join(DIR, sid + ".json")

    if ev.get("hook_event_name") == "UserPromptSubmit":
        try: os.remove(path)
        except OSError: pass
        return

    tool = ev.get("tool_name") or ""
    if tool not in TOOLS: return
    inp = ev.get("tool_input") or {}
    st = load(path)
    rec = {"t": int(time.time()), "tool": tool, "target": target_of(tool, inp), "failed": failed(tool, ev.get("tool_response"))}
    st["calls"] = (st.get("calls") or [])[-(WINDOW - 1):] + [rec]
    st["quiet"] = max(0, int(st.get("quiet") or 0) - 1)

    calls = st["calls"]
    streak = 0
    for c in reversed(calls):
        if c["failed"]: streak += 1
        else: break
    tgt = rec["target"]
    hits = [c for c in calls if c["target"] == tgt]
    fails = sum(1 for c in hits if c["failed"])

    reason = None
    if st["quiet"] == 0:
        if streak >= CONSECUTIVE_FAILURES:
            reason = "%d failed tool calls in a row (last: %s on %s)." % (streak, tool, tgt)
        elif len(hits) >= SAME_TARGET_HITS and fails >= SAME_TARGET_FAILS:
            reason = "%s touched %d times in the last %d calls, %d of them failing." % (tgt, len(hits), len(calls), fails)
    if reason:
        st["quiet"] = QUIET_AFTER_FIRE
        st["calls"] = []
        msg = ("CIRCLING – " + reason + " Stop here. Do not retry the same approach. "
               "Write the user three lines: what you tried, what the signal says, what you do not know – "
               "and ask before the next attempt.")
        with open(os.path.join(DIR, "log.txt"), "a", encoding="utf-8") as f:
            f.write("%s %s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), sid[:8], reason))
        save(path, st)
        print(json.dumps({"decision": "block", "reason": msg, "systemMessage": "⟲ circling: " + reason},
                         ensure_ascii=False))
        return
    save(path, st)


if __name__ == "__main__":
    main()
