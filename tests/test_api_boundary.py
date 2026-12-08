"""Keep auth and the demo-write guard covered without using any existing database."""
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest


@pytest.mark.parametrize("configured", [True, False])
def test_auth_configuration_and_demo_guard(tmp_path, configured):
    env = dict(os.environ)
    env.update(
        PYTHON_DOTENV_DISABLED="1",
        DATABASE_URL=f"sqlite:///{(tmp_path / 'fixture.db').as_posix()}",
        INTERNAL_API_KEY="fixture-only" if configured else "",
        CALCOM_API_KEY="",
        CALCOM_EVENT_TYPE="",
        CALCOM_WEBHOOK_SECRET="",
        GMAIL_ADDRESS="",
        GMAIL_APP_PASSWORD="",
    )
    subprocess.run(
        [sys.executable, "-c", textwrap.dedent("""
            from fastapi.testclient import TestClient
            from main import app
            from hr_api import security
            import os

            client = TestClient(app)
            key = {"X-API-Key": "fixture-only"}

            assert client.get("/api/system-status").status_code == 401
            assert client.get("/api/system-status", headers={"X-API-Key": "incorrect"}).status_code == 401
            if not os.environ["INTERNAL_API_KEY"]:
                assert client.get("/api/system-status", headers=key).status_code == 401
                raise SystemExit(0)

            assert client.get("/api/system-status", headers=key).json() == {"locked": False}
            security.SYSTEM_LOCKED = True
            assert client.get("/api/system-status", headers=key).json() == {"locked": True}
            assert client.post("/api/positions", headers=key, json={"pos_name": "Fixture"}).status_code == 503
            assert client.post("/api/reset-demo", headers=key).status_code == 503
            assert client.get("/api/positions", headers=key).json() == []
        """)],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        check=True,
        timeout=30,
    )
