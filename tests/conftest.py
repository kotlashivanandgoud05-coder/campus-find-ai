"""Shared fixtures: isolated DB/uploads per test, Gemini disabled, limiter reset."""
import io
import os
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("LOSTFOUND_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("LOSTFOUND_UPLOADS", str(tmp_path / "uploads"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)  # tests never call the network
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    import main
    main.limiter.reset()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    import main
    with TestClient(main.app) as c:
        yield c


def make_image(fmt="PNG", size=(1600, 1200), color=(200, 30, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt)
    return buf.getvalue()
