"""Shared pytest fixtures for VoxelPod unit tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.security.crypto import generate_master_key


@pytest.fixture
def tmp_settings(tmp_path: Path) -> Settings:
    """Return Settings isolated to a temporary data directory with a valid master key."""
    data_dir = tmp_path / "voxelpod-data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        data_dir=data_dir,
        host_data_dir=data_dir.as_posix(),
        uid=1000,
        gid=1000,
        docker_proxy_url="http://127.0.0.1:2375",
        rcon_address_mode="dns",
        master_key=SecretStr(generate_master_key()),
    )
