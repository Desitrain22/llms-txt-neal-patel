"""Shared fixtures: a temp-file database and app settings."""
import pytest

from app.config import Settings


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(db_path=str(tmp_path / "test.db"), allow_private_hosts=False)
