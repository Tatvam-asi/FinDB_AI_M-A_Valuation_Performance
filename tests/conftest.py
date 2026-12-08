from __future__ import annotations

from pathlib import Path

import pytest

from opiniobench.data.release import Release
from opiniobench.fixtures import build_release


@pytest.fixture(scope="session")
def fixture_release_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_release(tmp_path_factory.mktemp("release"))


@pytest.fixture(scope="session")
def release(fixture_release_path: Path) -> Release:
    return Release.open(fixture_release_path)


@pytest.fixture(autouse=True)
def _fake_cli_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fake CLI (tests/fakes) is steered by FAKE_* variables; let them through the agent
    CLI environment allowlist, as an operator's ``env_passthrough`` would."""
    from opiniobench.runner import agent_cli

    monkeypatch.setattr(agent_cli, "ENV_ALLOW_PREFIXES", (*agent_cli.ENV_ALLOW_PREFIXES, "FAKE_"))
