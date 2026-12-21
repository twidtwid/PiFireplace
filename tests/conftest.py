import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def app(tmp_path, monkeypatch):
    """Load a fresh player with private state, even on hosts with PyGObject installed."""
    monkeypatch.setenv("FIREPLACE_DATA", str(tmp_path))
    monkeypatch.setenv("FIREPLACE_PORT", "0")
    monkeypatch.delenv("FIREPLACE_AUDIO_DEVICE", raising=False)
    monkeypatch.setitem(sys.modules, "gi", None)
    spec = importlib.util.spec_from_file_location(
        "fireplace", Path(__file__).parents[1] / "fireplace.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path / "videos").mkdir()
    module.read_pi_temp = Mock(return_value=50.0)
    module.subprocess = SimpleNamespace(
        run=Mock(side_effect=AssertionError("unexpected external command")),
        SubprocessError=module.subprocess.SubprocessError,
    )
    return module
