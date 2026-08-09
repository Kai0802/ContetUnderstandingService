from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

FIXTURE_DIR = Path(__file__).parent / "fixtures"
MAKE_FIXTURES = Path(__file__).parents[1] / "scripts" / "make_fixtures.sh"


@pytest.fixture(scope="session")
def fixtures() -> Path:
    """Generate the synthetic clips once per session if they are missing."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not available")
    if not (FIXTURE_DIR / "varied_shots.mp4").exists():
        subprocess.run(["bash", str(MAKE_FIXTURES)], check=True, capture_output=True)
    return FIXTURE_DIR


@pytest.fixture()
def isolated_data(tmp_path, monkeypatch):
    """Point every store at a temp directory and reset the engine cache."""
    from ccq import config
    from ccq.storage import db

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "BLOB_DIR", tmp_path / "blobs")
    monkeypatch.setattr(config, "FEATURE_DIR", tmp_path / "features")
    monkeypatch.setattr(config, "REPORT_DIR", tmp_path / "reports")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "ccq.db")
    monkeypatch.setattr(db, "_engine", None)
    config.ensure_dirs()
    db.init_db()
    yield tmp_path
    monkeypatch.setattr(db, "_engine", None)
