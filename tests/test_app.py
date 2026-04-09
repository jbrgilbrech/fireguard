from unittest.mock import patch


def test_login_page(client):
    resp = client.get("/login")
    assert resp.status_code == 200
    assert b"Sign In" in resp.data


def test_redirect_to_login(client):
    resp = client.get("/")
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]


def test_login_invalid(client, app):
    db = app.config["db"]
    db.create_user("admin", "pass123")
    resp = client.post("/login", data={"username": "admin", "password": "wrong"})
    assert resp.status_code == 200
    assert b"Invalid credentials" in resp.data


def test_login_success(client, app):
    db = app.config["db"]
    db.create_user("admin", "pass123")
    resp = client.post(
        "/login",
        data={"username": "admin", "password": "pass123"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/" in resp.headers["Location"]


@patch("fireguard.wg_manager.get_interface_status")
def test_dashboard(mock_status, auth_client):
    mock_status.return_value = {"running": True, "peers": []}
    resp = auth_client.get("/")
    assert resp.status_code == 200
    assert b"Dashboard" in resp.data


def test_clients_page(auth_client):
    with patch("fireguard.wg_manager.get_interface_status") as mock:
        mock.return_value = {"running": True, "peers": []}
        resp = auth_client.get("/clients")
        assert resp.status_code == 200
        assert b"Client Profiles" in resp.data


def test_nodes_page(auth_client):
    resp = auth_client.get("/nodes")
    assert resp.status_code == 200
    assert b"WireGuard Nodes" in resp.data


@patch("fireguard.wg_manager.get_interface_status")
def test_api_status(mock_status, auth_client):
    mock_status.return_value = {"running": True, "peers": []}
    resp = auth_client.get("/api/status")
    assert resp.status_code == 200
    data = resp.get_json()
    assert "running" in data
    assert "clients" in data


@patch("fireguard.wg_manager.generate_keypair", return_value=("priv", "pub"))
@patch("fireguard.wg_manager.generate_preshared_key", return_value="psk")
@patch("fireguard.wg_manager.sync_peer_add")
def test_create_client(mock_sync, mock_psk, mock_keys, auth_client, app):
    db = app.config["db"]
    db.add_node("local", "1.1.1.1", "nodepub", "10.0.0.1/24", is_local=1)
    resp = auth_client.post("/clients", data={"name": "test-phone"}, follow_redirects=True)
    assert resp.status_code == 200
    clients = db.list_clients()
    assert len(clients) == 1
    assert clients[0]["name"] == "test-phone"


def test_logout(auth_client):
    resp = auth_client.get("/logout", follow_redirects=False)
    assert resp.status_code == 302
    # After logout, should redirect to login
    resp2 = auth_client.get("/")
    assert resp2.status_code == 302
