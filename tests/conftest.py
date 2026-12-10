"""Keep tests out of the developer's runtime home."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

ENV_ROOT = "SUNAGENT_ROOT"


@pytest.fixture(autouse=True)
def isolated_runtime_root(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_ROOT, str(tmp_path / "runtime-root"))
    if "AGENT_RUNTIME_HARNESS" in os.environ:
        monkeypatch.delenv("AGENT_RUNTIME_HARNESS", raising=False)
    monkeypatch.setenv("AGENT_RUNTIME_STREAM", "0")
