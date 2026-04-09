import io
import ipaddress
import subprocess
from typing import Optional


def _run(cmd: list[str], check: bool = True, timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=check, timeout=timeout)


def generate_keypair() -> tuple[str, str]:
    private = _run(["wg", "genkey"]).stdout.strip()
    public = subprocess.run(
        ["wg", "pubkey"], input=private, capture_output=True, text=True, check=True
    ).stdout.strip()
    return private, public


def generate_preshared_key() -> str:
    return _run(["wg", "genpsk"]).stdout.strip()


def allocate_address(pool_cidr: str, used_addresses: list[str]) -> str:
    network = ipaddress.ip_network(pool_cidr, strict=False)
    used = set()
    for addr in used_addresses:
        ip_str = addr.split("/")[0]
        used.add(ipaddress.ip_address(ip_str))

    for host in network.hosts():
        if host not in used and host != network.network_address + 1:
            # Skip .1 — reserved for the server gateway
            return f"{host}/32"
        if host not in used and host == network.network_address + 1:
            # .1 can still be allocated to a node
            continue

    raise ValueError(f"No free addresses in {pool_cidr}")


def allocate_node_address(pool_cidr: str, used_addresses: list[str]) -> str:
    """Allocate a node address (gets a /24 subnet-style address)."""
    network = ipaddress.ip_network(pool_cidr, strict=False)
    used = set()
    for addr in used_addresses:
        ip_str = addr.split("/")[0]
        used.add(ipaddress.ip_address(ip_str))

    # Nodes get .1 first, then .2, etc. from the start
    for host in network.hosts():
        if host not in used:
            return f"{host}/{network.prefixlen}"

    raise ValueError(f"No free addresses in {pool_cidr}")


def build_client_config(client: dict, server_node: dict) -> str:
    config = f"""[Interface]
PrivateKey = {client["private_key"]}
Address = {client["address"]}
DNS = {client["dns"]}

[Peer]
PublicKey = {server_node["public_key"]}
PresharedKey = {client["preshared_key"]}
Endpoint = {server_node["endpoint"]}:{server_node["wg_port"]}
AllowedIPs = 0.0.0.0/0, ::/0
PersistentKeepalive = 25
"""
    return config


def build_server_config(node: dict, clients: list[dict], listen_port: int = 51820) -> str:
    lines = [
        "[Interface]",
        f"PrivateKey = {node.get('private_key', 'REPLACE_WITH_PRIVATE_KEY')}",
        f"Address = {node['address']}",
        f"ListenPort = {listen_port}",
        "SaveConfig = false",
        "PostUp = iptables -A FORWARD -i %i -j ACCEPT;"
        " iptables -t nat -A POSTROUTING -o eth0 -j MASQUERADE",
        "PostDown = iptables -D FORWARD -i %i -j ACCEPT;"
        " iptables -t nat -D POSTROUTING -o eth0 -j MASQUERADE",
        "",
    ]
    for client in clients:
        if not client.get("enabled", True):
            continue
        lines.append(f"# {client['name']}")
        lines.append("[Peer]")
        lines.append(f"PublicKey = {client['public_key']}")
        if client.get("preshared_key"):
            lines.append(f"PresharedKey = {client['preshared_key']}")
        lines.append(f"AllowedIPs = {client['address']}")
        lines.append("")

    return "\n".join(lines)


def generate_qr_code(config_text: str) -> bytes:
    try:
        result = subprocess.run(
            ["qrencode", "-t", "PNG", "-o", "-"],
            input=config_text.encode(),
            capture_output=True,
            check=True,
            timeout=10,
        )
        return result.stdout
    except (FileNotFoundError, subprocess.CalledProcessError):
        import segno

        qr = segno.make(config_text)
        buf = io.BytesIO()
        qr.save(buf, kind="png", scale=6)
        return buf.getvalue()


def sync_peer_add(
    helper_script: str,
    interface: str,
    public_key: str,
    preshared_key: Optional[str],
    allowed_ips: str,
):
    cmd = ["sudo", helper_script, "sync-peer", "add", interface, public_key, allowed_ips]
    if preshared_key:
        cmd.append(preshared_key)
    _run(cmd)


def sync_peer_remove(helper_script: str, interface: str, public_key: str):
    _run(["sudo", helper_script, "sync-peer", "remove", interface, public_key])


def apply_config(helper_script: str, interface: str = "wg0"):
    _run(["sudo", helper_script, "apply-config", interface])


def get_interface_status(helper_script: str, interface: str = "wg0") -> dict:
    """Parse 'wg show <iface> dump' output into structured data."""
    try:
        result = _run(["sudo", helper_script, "show-status", interface], check=False)
        if result.returncode != 0:
            return {"running": False, "peers": []}
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return {"running": False, "peers": []}

    lines = result.stdout.strip().split("\n")
    if not lines:
        return {"running": False, "peers": []}

    # First line is the interface itself
    peers = []
    for line in lines[1:]:
        parts = line.split("\t")
        if len(parts) >= 8:
            latest_handshake = int(parts[4]) if parts[4] != "0" else 0
            peers.append(
                {
                    "public_key": parts[0],
                    "preshared_key": parts[1] if parts[1] != "(none)" else None,
                    "endpoint": parts[2] if parts[2] != "(none)" else None,
                    "allowed_ips": parts[3],
                    "latest_handshake": latest_handshake,
                    "transfer_rx": int(parts[5]),
                    "transfer_tx": int(parts[6]),
                    "persistent_keepalive": parts[7] if parts[7] != "off" else None,
                }
            )

    return {"running": True, "peers": peers}


def format_bytes(b: int) -> str:
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if b < 1024:
            return f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} PiB"


def format_handshake(ts: int) -> str:
    if ts == 0:
        return "never"
    import time

    diff = int(time.time()) - ts
    if diff < 60:
        return f"{diff}s ago"
    if diff < 3600:
        return f"{diff // 60}m ago"
    return f"{diff // 3600}h ago"
