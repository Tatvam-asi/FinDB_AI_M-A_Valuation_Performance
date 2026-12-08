"""Adapter flags against the REAL help text of the installed CLIs (review M7).

`tests/fixtures/cli_help/` holds `--help` output captured on 2026-11-15 from Claude Code
2.1.325 and Codex CLI 0.151.0 on the build machine (no model calls involved). This checks
that every flag an adapter passes exists in the real CLI, which the fake CLIs cannot show.
It does not prove the flags behave as documented: run a 3-task public-split smoke test
before any full run. The `agy` adapter has no captured help (not installed).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from opiniobench.runner.agent_cli import ClaudeCodeCLI, CodexCLI

HELP = Path(__file__).parent / "fixtures" / "cli_help"


@pytest.mark.parametrize(("cls", "fname"), [(ClaudeCodeCLI, "claude_help.txt"),
                                            (CodexCLI, "codex_help.txt")])
def test_required_flags_exist_in_real_help(cls: type, fname: str) -> None:
    text = (HELP / fname).read_text()
    missing = [f for f in cls.required_flags if f not in text]
    assert not missing, f"{cls.binary} help lacks {missing}"


@pytest.mark.parametrize(("cls", "fname"), [(ClaudeCodeCLI, "claude_help.txt"),
                                            (CodexCLI, "codex_help.txt")])
def test_every_flag_in_command_exists(cls: type, fname: str) -> None:
    text = (HELP / fname).read_text()
    cmd = cls({"name": "x", "cli": cls.binary, "model": "m"}).command(Path("/tmp/x"))
    flags = [a for a in cmd if a.startswith("--")]
    assert flags and all(f in text for f in flags), [f for f in flags if f not in text]
