import pytest


def test_init_db(tmp_db):
    # Should not raise
    tmp_db.init_db()


def test_create_and_verify_user(tmp_db):
    tmp_db.create_user("admin", "secret123")
    user = tmp_db.verify_user("admin", "secret123")
    assert user is not None
    assert user["username"] == "admin"


def test_verify_user_wrong_password(tmp_db):
    tmp_db.create_user("admin", "secret123")
    assert tmp_db.verify_user("admin", "wrong") is None


def test_verify_user_not_found(tmp_db):
    assert tmp_db.verify_user("nobody", "pass") is None


def test_add_client(tmp_db):
    client = tmp_db.add_client(
        name="laptop",
        private_key="privkey",
        public_key="pubkey",
        preshared_key="psk",
        address="10.0.0.2/32",
    )
    assert client["name"] == "laptop"
    assert client["address"] == "10.0.0.2/32"
    assert client["enabled"] == 1


def test_list_clients(tmp_db):
    tmp_db.add_client("c1", "pk1", "pub1", "psk1", "10.0.0.2/32")
    tmp_db.add_client("c2", "pk2", "pub2", "psk2", "10.0.0.3/32")
    clients = tmp_db.list_clients()
    assert len(clients) == 2


def test_delete_client(tmp_db):
    client = tmp_db.add_client("test", "pk", "pub", "psk", "10.0.0.2/32")
    result = tmp_db.delete_client(client["id"])
    assert result["name"] == "test"
    assert tmp_db.get_client(client["id"]) is None


def test_toggle_client(tmp_db):
    client = tmp_db.add_client("test", "pk", "pub", "psk", "10.0.0.2/32")
    assert client["enabled"] == 1
    toggled = tmp_db.toggle_client(client["id"])
    assert toggled["enabled"] == 0
    toggled2 = tmp_db.toggle_client(client["id"])
    assert toggled2["enabled"] == 1


def test_add_node(tmp_db):
    node = tmp_db.add_node(
        name="us-east",
        endpoint="1.2.3.4",
        public_key="nodepub",
        address="10.0.0.1/24",
        is_local=1,
    )
    assert node["name"] == "us-east"
    assert node["is_local"] == 1


def test_list_nodes(tmp_db):
    tmp_db.add_node("n1", "1.1.1.1", "pub1", "10.0.0.1/24")
    tmp_db.add_node("n2", "2.2.2.2", "pub2", "10.0.1.1/24")
    assert len(tmp_db.list_nodes()) == 2


def test_get_local_node(tmp_db):
    tmp_db.add_node("local", "1.1.1.1", "pub", "10.0.0.1/24", is_local=1)
    node = tmp_db.get_local_node()
    assert node is not None
    assert node["name"] == "local"


def test_get_used_addresses(tmp_db):
    tmp_db.add_node("n1", "1.1.1.1", "pub1", "10.0.0.1/24")
    tmp_db.add_client("c1", "pk1", "pub1", "psk1", "10.0.0.2/32")
    addrs = tmp_db.get_used_addresses()
    assert "10.0.0.1/24" in addrs
    assert "10.0.0.2/32" in addrs


def test_duplicate_client_name_raises(tmp_db):
    tmp_db.add_client("dup", "pk1", "pub1", "psk1", "10.0.0.2/32")
    with pytest.raises(Exception):
        tmp_db.add_client("dup", "pk2", "pub2", "psk2", "10.0.0.3/32")
