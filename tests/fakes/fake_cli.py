#!/usr/bin/env python3
"""Fake vendor CLI for tests. Behaviour is chosen by the executable's name (claude/codex)
and FAKE_CLI_* environment variables. Mimics the documented output formats."""
import json
import os
import sys
from pathlib import Path

name = Path(sys.argv[0]).name
args = sys.argv[1:]
CLAUDE_FLAGS = "--output-format --restricted --safe-mode --disallowedTools --strict-mcp-config --no-session-persistence --settings --permission-mode"
CODEX_FLAGS = "--json --sandbox --skip-git-repo-check --ignore-user-config --ignore-rules --ephemeral --cd"

# every invocation, probes included, must get the clean environment (no API keys)
LEAKED = [k for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CLAUDECODE", "ANTHROPIC_BASE_URL",
                    "OPINIOBENCH_PASSPHRASE", "CUSTOM_PROVIDER_KEY") if k in os.environ]
if LEAKED:
    print(f"LEAK {LEAKED} in {args[:2]}", file=sys.stderr)
    sys.exit(3)
if args[:1] == ["--version"]:
    print(f"9.9.9 (fake {name})")
    sys.exit(0)
if "--help" in args:
    print(CLAUDE_FLAGS if name == "claude" else CODEX_FLAGS)
    sys.exit(0)
# FAKE_CLI_AUTH: the sign-in kind (default the subscription one each CLI must have)
if name == "claude" and args[:2] == ["auth", "status"]:
    print(json.dumps({"loggedIn": os.environ.get("FAKE_CLI_LOGGED_IN", "1") == "1",
                      "authMethod": os.environ.get("FAKE_CLI_AUTH", "claude.ai"),
                      "apiProvider": os.environ.get("FAKE_CLI_PROVIDER", "firstParty")}))
    sys.exit(0)
if name == "codex" and args[:2] == ["login", "status"]:
    if os.environ.get("FAKE_CLI_LOGGED_IN", "1") != "1":
        print("Not logged in", file=sys.stderr)
        sys.exit(1)
    print(os.environ.get("FAKE_CLI_AUTH", "Logged in using ChatGPT"), file=sys.stderr)
    sys.exit(0)

# a run: refuse unless web tools are disabled, then answer from FAKE_CLI_ANSWER
forbidden = os.environ.get("FAKE_FORBIDDEN_ROOT")
if forbidden:
    assert not str(Path.cwd().resolve()).startswith(forbidden), "task folder inside the project"
if name == "claude":
    assert "WebSearch,WebFetch" in args, "web tools not disabled"
    assert "--restricted" in args
    assert "Bash" not in args[args.index("--tools") + 1], "Bash must not be enabled"
else:
    assert 'web_search="disabled"' in args, "web search not disabled"
assert Path("TASK.md").exists(), "TASK.md missing"
answer = os.environ.get("FAKE_CLI_ANSWER", '{"value": 0}')
if os.environ.get("FAKE_CLI_WRITE_FILE", "1") == "1":
    Path("answer.json").write_text(answer)
if name == "claude":
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": answer,
                      "usage": {"input_tokens": 1000, "output_tokens": 200},
                      "total_cost_usd": 0.0123, "modelUsage": {"fake-claude-model": {}},
                      "session_id": "s1"}))
else:
    for ev in ({"type": "thread.started"}, {"type": "turn.started"},
               {"type": "item.completed", "item": {"type": "agent_message", "text": answer}},
               {"type": "turn.completed", "usage": {"input_tokens": 900, "output_tokens": 150,
                                                     "reasoning_output_tokens": 50}}):
        print(json.dumps(ev))
