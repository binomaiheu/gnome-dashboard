import textwrap
from pathlib import Path

import pytest

from gnome_dashboard.plugins import Registry


@pytest.fixture
def registry():
    """Built-in types only, so tests do not depend on the user's plugin directory."""
    return Registry().load_builtins()


@pytest.fixture
def write(tmp_path):
    """Write a dedented text file under the test's temporary directory."""

    def _write(name: str, text: str) -> Path:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
        return path

    return _write
