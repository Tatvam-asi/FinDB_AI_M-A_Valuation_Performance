from __future__ import annotations

import os
from pathlib import Path

import pytest

from opiniobench.config import load_dotenv


def test_dotenv_loads_without_overriding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = tmp_path / ".env"
    f.write_text('# comment\nexport ANTHROPIC_API_KEY="sk-test"\nOPENAI_API_KEY=already\n\nBAD LINE\n')
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "set-before")
    assert load_dotenv(f) == ["ANTHROPIC_API_KEY"]
    assert os.environ["ANTHROPIC_API_KEY"] == "sk-test"
    assert os.environ["OPENAI_API_KEY"] == "set-before"


def test_cli_callback_loads_dotenv(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The `ob` script enters at `cli:app`, so the .env must load in the app callback."""
    from opiniobench import cli, config

    (tmp_path / ".env").write_text("OPINIOBENCH_TEST_ONLY_KEY=abc\n")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.delenv("OPINIOBENCH_TEST_ONLY_KEY", raising=False)
    assert cli.app.registered_callback is not None
    cli._load_env()
    import os

    assert os.environ.pop("OPINIOBENCH_TEST_ONLY_KEY") == "abc"
