import os
import tempfile
from unittest.mock import patch

import pytest

from fireguard.app import create_app
from fireguard.models import Database


@pytest.fixture
def tmp_db(tmp_path):
    db_path = str(tmp_path / "test.db")
    db = Database(db_path)
    db.init_db()
    return db


@pytest.fixture
def app(tmp_path):
    db_path = str(tmp_path / "test.db")
    test_config = {
        "SECRET_KEY": "test-secret-key",
        "DATABASE_PATH": db_path,
        "WG_CONFIG_DIR": str(tmp_path / "wireguard"),
        "WG_INTERFACE": "wg0",
        "SERVER_ENDPOINT": "203.0.113.1",
        "SERVER_PORT": 51820,
        "ADDRESS_POOL": "10.0.0.0/24",
        "WG_HELPER_SCRIPT": "/opt/fireguard/scripts/wg_helpers.sh",
        "TESTING": True,
    }
    os.makedirs(test_config["WG_CONFIG_DIR"], exist_ok=True)
    application = create_app(test_config)
    return application


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def auth_client(app, client):
    db = app.config["db"]
    db.create_user("admin", "testpass")
    with client.session_transaction() as sess:
        user = db.verify_user("admin", "testpass")
        sess["user_id"] = user["id"]
        sess["username"] = "admin"
    return client


@pytest.fixture
def mock_wg():
    """Mock all subprocess calls to wg commands."""
    with patch("fireguard.wg_manager._run") as mock_run:
        mock_run.return_value = type("Result", (), {
            "stdout": "", "stderr": "", "returncode": 0
        })()
        yield mock_run
