# Fireguard

WireGuard management UI with one-line installation. Create client profiles, monitor node status, and deploy new WireGuard nodes automatically via SSH.

## Quick Install

```bash
curl -sSL https://raw.githubusercontent.com/jbrgilbrech/fireguard/main/install.sh | sudo bash
```

This installs WireGuard, configures a server interface, deploys the management UI, and prints your admin credentials.

## Features

- **Client Management** — Create, enable/disable, and delete WireGuard client profiles. Download `.conf` files or scan QR codes.
- **Live Dashboard** — View connected peers, transfer stats, latest handshakes, and node status in real time.
- **Remote Node Deployment** — Provide SSH access to a server and Fireguard installs WireGuard and configures it as a new node automatically.
- **Dark Mode UI** — Clean, responsive web interface.

## Requirements

- Ubuntu 20.04+ / Debian 11+ (CentOS/Rocky/Fedora also supported)
- Root access
- Python 3.9+

## Configuration

Config file: `/etc/fireguard/fireguard.conf`

| Key | Default | Description |
|-----|---------|-------------|
| `secret_key` | (generated) | Flask session secret |
| `database_path` | `/var/lib/fireguard/fireguard.db` | SQLite database path |
| `wg_interface` | `wg0` | WireGuard interface name |
| `listen_port` | `5000` | Web UI port |
| `server_endpoint` | (auto-detected) | Public IP for client configs |
| `server_port` | `51820` | WireGuard listen port |
| `address_pool` | `10.0.0.0/24` | VPN address pool |

All settings can be overridden with environment variables prefixed `FIREGUARD_` (e.g. `FIREGUARD_LISTEN_PORT=8080`).

## Managing the Service

```bash
sudo systemctl status fireguard
sudo systemctl restart fireguard
sudo journalctl -u fireguard -f
```

## Development

```bash
git clone https://github.com/jbrgilbrech/fireguard.git
cd fireguard
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

# Run dev server (no WireGuard required — commands will fail gracefully)
FIREGUARD_SECRET_KEY=dev FIREGUARD_DB_PATH=./dev.db python -m fireguard.app
```

### Tests

```bash
pytest -v
```

### Linting

```bash
ruff check fireguard/ tests/
ruff format fireguard/ tests/
```

## Architecture

```
fireguard/
├── app.py            # Flask routes and views
├── config.py         # Configuration loader
├── models.py         # SQLite database layer
├── wg_manager.py     # WireGuard key/config generation
├── node_deployer.py  # SSH-based remote node deployment
├── templates/        # Jinja2 HTML templates
└── static/           # CSS and JavaScript
```

- The web app runs as an unprivileged `fireguard` user
- WireGuard operations use a sudoers-restricted helper script (`scripts/wg_helpers.sh`)
- Peers are hot-added/removed via `wg set` without bouncing the interface
- Remote node private keys are encrypted at rest with Fernet

## Security Notes

- Run behind a reverse proxy (nginx/caddy) with TLS in production
- Change the default port and restrict access to a management VLAN
- The admin password is shown once during install — save it
- SSH credentials for node deployment are used transiently and not stored

## License

MIT
