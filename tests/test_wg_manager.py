from unittest.mock import MagicMock, patch

from fireguard import wg_manager


def test_allocate_address_basic():
    addr = wg_manager.allocate_address("10.0.0.0/24", ["10.0.0.1/24"])
    assert addr == "10.0.0.2/32"


def test_allocate_address_skips_used():
    used = ["10.0.0.1/24", "10.0.0.2/32", "10.0.0.3/32"]
    addr = wg_manager.allocate_address("10.0.0.0/24", used)
    assert addr == "10.0.0.4/32"


def test_allocate_node_address():
    addr = wg_manager.allocate_node_address("10.0.0.0/24", [])
    assert addr == "10.0.0.1/24"


def test_allocate_node_address_skips_used():
    addr = wg_manager.allocate_node_address("10.0.0.0/24", ["10.0.0.1/24"])
    assert addr == "10.0.0.2/24"


def test_build_client_config():
    client = {
        "private_key": "CLIENT_PRIV",
        "address": "10.0.0.2/32",
        "dns": "1.1.1.1",
        "preshared_key": "PSK_VALUE",
    }
    server = {
        "public_key": "SERVER_PUB",
        "endpoint": "1.2.3.4",
        "wg_port": 51820,
    }
    config = wg_manager.build_client_config(client, server)
    assert "CLIENT_PRIV" in config
    assert "SERVER_PUB" in config
    assert "1.2.3.4:51820" in config
    assert "PSK_VALUE" in config
    assert "[Interface]" in config
    assert "[Peer]" in config


def test_build_server_config():
    node = {
        "private_key": "NODE_PRIV",
        "address": "10.0.0.1/24",
    }
    clients = [
        {
            "name": "c1",
            "public_key": "PUB1",
            "preshared_key": "PSK1",
            "address": "10.0.0.2/32",
            "enabled": True,
        },
        {
            "name": "c2",
            "public_key": "PUB2",
            "preshared_key": None,
            "address": "10.0.0.3/32",
            "enabled": True,
        },
        {
            "name": "c3",
            "public_key": "PUB3",
            "preshared_key": "PSK3",
            "address": "10.0.0.4/32",
            "enabled": False,
        },
    ]
    config = wg_manager.build_server_config(node, clients)
    assert "NODE_PRIV" in config
    assert "PUB1" in config
    assert "PUB2" in config
    assert "PUB3" not in config  # disabled client excluded


def test_format_bytes():
    assert wg_manager.format_bytes(0) == "0.0 B"
    assert wg_manager.format_bytes(1024) == "1.0 KiB"
    assert wg_manager.format_bytes(1048576) == "1.0 MiB"


def test_format_handshake_never():
    assert wg_manager.format_handshake(0) == "never"


def test_get_interface_status_not_running():
    with patch("fireguard.wg_manager._run") as mock_run:
        mock_run.return_value = MagicMock(returncode=1, stdout="")
        result = wg_manager.get_interface_status("/fake/helper", "wg0")
        assert result["running"] is False


def test_get_interface_status_with_peers():
    dump = (
        "PRIVKEY\t1.2.3.4\t51820\toff\n"
        "PEERPUB\t(none)\t5.6.7.8:12345\t10.0.0.2/32\t1700000000\t0\t12345\t67890\toff\n"
    )
    with patch("fireguard.wg_manager._run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout=dump)
        result = wg_manager.get_interface_status("/fake/helper", "wg0")
        assert result["running"] is True
        assert len(result["peers"]) == 1
        assert result["peers"][0]["public_key"] == "PEERPUB"


@patch("fireguard.wg_manager._run")
def test_generate_keypair(mock_run):
    mock_run.return_value = MagicMock(stdout="GENKEY_OUTPUT\n")
    with patch("subprocess.run") as mock_sub:
        mock_sub.return_value = MagicMock(stdout="PUBKEY_OUTPUT\n")
        priv, pub = wg_manager.generate_keypair()
        assert priv == "GENKEY_OUTPUT"
        assert pub == "PUBKEY_OUTPUT"
