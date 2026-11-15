"""A stand-in for the `codex` CLI used by offline tests.

It records each call (argv, stdin, whether OPENAI_API_KEY was visible) to
$FAKE_CODEX_LOG and replays the next scripted session from $FAKE_CODEX_PLAN, a JSON
list of sessions. Each session is a list of actions run in the -C workspace:
{"write": [path, content]}, {"tool": [args...]}, {"reply": text}, {"exit": code}.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

argv = sys.argv[1:]
stdin = sys.stdin.read()
log_path = Path(os.environ["FAKE_CODEX_LOG"])
log = json.loads(log_path.read_text()) if log_path.exists() else []
plan = json.loads(Path(os.environ["FAKE_CODEX_PLAN"]).read_text())
session = plan[len(log)] if len(log) < len(plan) else [{"reply": "nothing to do"}]
workspace = Path(argv[argv.index("-C") + 1])
reply_file = Path(argv[argv.index("-o") + 1])
entry = {"argv": argv, "stdin": stdin, "has_openai_key": "OPENAI_API_KEY" in os.environ, "tool_output": [],
         "institution_env": os.environ.get("REDFLAG_SIM_INSTITUTION")}

code = 0
for action in session:
    if "write" in action:
        path, content = action["write"]
        (workspace / path).parent.mkdir(parents=True, exist_ok=True)
        (workspace / path).write_text(content)
    elif "tool" in action:
        out = subprocess.run(
            [sys.executable, "-m", "redflag_sim.stage_a.tools", *action["tool"]],
            cwd=workspace, capture_output=True, text=True, check=False,
        )
        entry["tool_output"].append(out.stdout + out.stderr)
    elif "reply" in action:
        reply_file.write_text(action["reply"])
    elif "exit" in action:
        code = action["exit"]
        print("simulated codex failure", file=sys.stderr)

log.append(entry)
log_path.write_text(json.dumps(log))
sys.exit(code)
