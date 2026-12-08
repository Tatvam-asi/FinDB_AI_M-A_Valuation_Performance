

def test_codex_failed_turn_is_not_an_answer(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """An interim progress message followed by turn.failed must raise, not be graded."""
    import json

    import pytest

    from opiniobench.runner.agent_cli import CodexCLI
    from opiniobench.runner.base import TransientError

    lines = [
        {"type": "item.completed", "item": {"type": "agent_message",
                                            "text": "I'll locate the disclosure first."}},
        {"type": "error", "message": "Your workspace is out of credits."},
        {"type": "turn.failed", "error": {"message": "Your workspace is out of credits."}},
    ]
    cli = CodexCLI.__new__(CodexCLI)
    with pytest.raises(TransientError):
        cli.parse("\n".join(json.dumps(x) for x in lines), tmp_path)
