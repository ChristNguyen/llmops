from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from platform_client import Platform, load_platform  # noqa: E402


@pytest.fixture(scope="session")
def platform() -> Platform:
    return load_platform()
