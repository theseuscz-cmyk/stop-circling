"""Runs circling.py against fake hook events in a temporary home folder."""
import json, os, subprocess, sys, tempfile

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "circling.py")
HOME = tempfile.mkdtemp()
ENV = dict(os.environ, HOME=HOME, USERPROFILE=HOME)


def run(ev):
    out = subprocess.run([sys.executable, "-X", "utf8", HOOK], input=json.dumps(ev), env=ENV,
                         capture_output=True, text=True, encoding="utf-8").stdout.strip()
    return json.loads(out) if out else None


def bash(cmd, ok, sid="s1"):
    return run({"session_id": sid, "hook_event_name": "PostToolUse", "tool_name": "Bash",
                "tool_input": {"command": cmd},
                "tool_response": {"stdout": "ok" if ok else "Traceback (most recent call last):\n  boom"}})


def edit(path, sid="s1"):
    return run({"session_id": sid, "hook_event_name": "PostToolUse", "tool_name": "Edit",
                "tool_input": {"file_path": path}, "tool_response": {"success": True}})


def prompt(sid="s1"):
    return run({"session_id": sid, "hook_event_name": "UserPromptSubmit", "prompt": "hi"})


def check(name, cond):
    print(("ok    " if cond else "FAIL  ") + name)
    return cond


results = []
# 1) three failures in a row -> fires on the third
prompt()
r = [bash("python app.py --step %d" % i, ok=False) for i in range(3)]
results.append(check("streak: quiet on 1st and 2nd failure", r[0] is None and r[1] is None))
results.append(check("streak: fires on 3rd failure", r[2] is not None and r[2]["decision"] == "block"
                     and "3 failed tool calls in a row" in r[2]["reason"]))
# 2) quiet period right after firing
results.append(check("quiet period after firing", bash("python app.py", ok=False) is None))
# 3) a new prompt resets everything
prompt()
results.append(check("reset: one failure after a new prompt does not fire", bash("python app.py", ok=False) is None))
# 4) same target touched 4x with 2 failures -> fires, even with successes in between
prompt("s2")
seq = [bash("pytest test_x.py", ok=False, sid="s2"), edit("C:\\src\\test_x.py", sid="s2"),
       bash("pytest test_x.py", ok=False, sid="s2"), edit("/src/test_x.py", sid="s2")]
results.append(check("same target: fires on 4th touch with 2 failures", seq[-1] is not None
                     and "test_x.py touched 4 times" in seq[-1]["reason"]))
# 5) successes never fire
prompt("s3")
results.append(check("successful calls never fire",
                     all(bash("python build.py", ok=True, sid="s3") is None for _ in range(8))))
# 6) an (ok) verdict on the last line beats an earlier error word
prompt("s4")
ok_last = [run({"session_id": "s4", "hook_event_name": "PostToolUse", "tool_name": "Bash",
                "tool_input": {"command": "./check.sh"},
                "tool_response": {"stdout": "checking error handling\nall good (ok)"}}) for _ in range(4)]
results.append(check("(ok) on the last line is not a failure", all(x is None for x in ok_last)))
# 7) writing files whose CONTENT mentions errors is not a failure (Write echoes the content back)
prompt("s5")
writes = [run({"session_id": "s5", "hook_event_name": "PostToolUse", "tool_name": "Write",
               "tool_input": {"file_path": "/src/errors_%d.py" % i},
               "tool_response": {"type": "create", "filePath": "/src/errors_%d.py" % i,
                                 "content": "raise AssertionError('error')\nTraceback (most recent call last)"}})
          for i in range(4)]
results.append(check("file content with error words is not a failure", all(x is None for x in writes)))
# 8) a real edit failure still counts
prompt("s6")
bad = [run({"session_id": "s6", "hook_event_name": "PostToolUse", "tool_name": "Edit",
            "tool_input": {"file_path": "/src/a%d.py" % i},
            "tool_response": "String to replace not found in file."}) for i in range(3)]
results.append(check("failed edits still fire", bad[-1] is not None and "3 failed" in bad[-1]["reason"]))
# 9) the log got entries
log = os.path.join(HOME, ".claude", "circling", "log.txt")
results.append(check("fires are logged", os.path.exists(log) and len(open(log, encoding="utf-8").read().splitlines()) == 3))

print("\n%d/%d passed" % (sum(results), len(results)))
sys.exit(0 if all(results) else 1)
