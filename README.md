# stop-circling

A [Claude Code](https://claude.com/claude-code) hook that notices when the agent is going in circles and makes it
**stop and talk** instead of trying yet another variation.

> "The model knows it doesn't know. It just doesn't know yet when to stop." – Kubíček

You can't read an agent's confidence from outside, but you can see what *not stopping* looks like: failed calls in a
row, or the same file or command touched again and again while things keep failing. When that happens, the hook blocks
the next step and asks Claude for three lines:

1. **what I tried**
2. **what the signal says**
3. **what I don't know**

Then it asks you before the next attempt.

```
⟲ circling: app.py touched 4 times in the last 6 calls, 2 of them failing.
```

## Why not just a retry limit?

Most loop guards count **identical** calls or stop the run outright. Agents rarely repeat themselves exactly. They
try "slightly differently" each time, which slips past an exact-match check. stop-circling watches two signals:

| Signal | Fires when |
|---|---|
| Failure streak | 3 failed tool calls in a row |
| Same target | one file or command touched 4× within the last 10 calls, at least 2 of them failed |

It doesn't kill the session. It forces a pause in which the agent describes where it is, and that's often when it
understands the problem. Then you decide what happens next.

- **Resets on your next message.** A new message from you means new information, so the counters start over.
- **Quiet period.** After firing it stays silent for the next 5 calls, so you don't get a warning on every step.
- **Log.** Every fire is appended to `~/.claude/circling/log.txt`, so you can look back at when and why it stepped in.

## Install

1. Copy `circling.py` to `~/.claude/hooks/circling.py`. It needs Python 3.8+ and has no dependencies.
2. Add the hooks to `~/.claude/settings.json`, merging them with any hooks you already have:

```json
{
  "hooks": {
    "UserPromptSubmit": [
      { "matcher": "", "hooks": [ { "type": "command", "command": "python3 ~/.claude/hooks/circling.py" } ] }
    ],
    "PostToolUse": [
      { "matcher": "Bash|PowerShell|Edit|MultiEdit|Write",
        "hooks": [ { "type": "command", "command": "python3 ~/.claude/hooks/circling.py" } ] }
    ]
  }
}
```

On Windows use `python -X utf8 ~/.claude/hooks/circling.py`. The `-X utf8` keeps non-ASCII output intact.

3. Optionally add one line to your `CLAUDE.md` so the agent knows what the message means:

```
On a CIRCLING message from the hook: stop, write three lines (tried / signal / unknown) and ask before the next attempt.
```

## Tuning

The knobs are at the top of `circling.py`:

| Knob | Default | Meaning |
|---|---|---|
| `CONSECUTIVE_FAILURES` | 3 | failed calls in a row before firing |
| `SAME_TARGET_HITS` | 4 | touches of one target within the window … |
| `SAME_TARGET_FAILS` | 2 | … with at least this many failures |
| `WINDOW` | 10 | calls remembered |
| `QUIET_AFTER_FIRE` | 5 | calls to stay silent after firing |
| `FAIL_MARKERS` | see file | regexes in tool output that mean "failed". Add what your test runner or build prints. |
| `OK_MARKERS` | see file | a success verdict on the **last** line that overrides an earlier error word |

A call counts as failed when it returns a non-zero exit code, is marked as an error, or its output matches a
`FAIL_MARKERS` pattern. The target is the file name for edits, the first file named in a shell command, or otherwise
the start of the command with numbers masked.

## Test

```
python3 test_circling.py
```

It runs the hook against fake events in a temporary home folder and checks that it fires, stays quiet, and resets.

## Privacy

Everything stays on your machine. The hook stores only tool names, target file names and pass/fail flags, in
`~/.claude/circling/`. It sends nothing anywhere.

## License

MIT
