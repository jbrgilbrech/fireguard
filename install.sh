#!/usr/bin/env bash
# Fireguard — One-line WireGuard + Management UI installer
# Usage: curl -sSL https://raw.githubusercontent.com/jbrgilbrech/fireguard/main/install.sh | sudo bash
set -euo pipefail

INSTALL_DIR="/opt/fireguard"
CONFIG_DIR="/etc/fireguard"
DATA_DIR="/var/lib/fireguard"
LOG_DIR="/var/log/fireguard"
VENV_DIR="$INSTALL_DIR/venv"
REPO_URL="https://github.com/jbrgilbrech/fireguard.git"
BRANCH="main"
WG_INTERFACE="wg0"
WG_PORT=51820
WG_NETWORK="10.0.0.0/24"
WG_SERVER_ADDR="10.0.0.1/24"
UI_PORT=5000

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
CYAN='\033[0;36m'
NC='\033[0m'

log()  { echo -e "${GREEN}[fireguard]${NC} $*"; }
warn() { echo -e "${YELLOW}[fireguard]${NC} $*"; }
err()  { echo -e "${RED}[fireguard]${NC} $*" >&2; }

# --- Preflight ---

if [[ $EUID -ne 0 ]]; then
    err "This script must be run as root. Try: curl -sSL ... | sudo bash"
    exit 1
fi

if [[ ! -f /etc/os-release ]]; then
    err "Cannot detect OS. /etc/os-release not found."
    exit 1
fi

# shellcheck source=/dev/null
source /etc/os-release
case "$ID" in
    ubuntu|debian) PKG_MGR="apt" ;;
    centos|rocky|almalinux|fedora) PKG_MGR="dnf" ;;
    *)
        err "Unsupported distribution: $ID"
        err "Fireguard supports Ubuntu, Debian, CentOS, Rocky, Alma, and Fedora."
        exit 1
        ;;
esac

log "Detected $PRETTY_NAME ($ID) — using $PKG_MGR"

# --- Install system dependencies ---

log "Installing system dependencies..."
if [[ "$PKG_MGR" == "apt" ]]; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    apt-get install -y -qq wireguard wireguard-tools python3 python3-pip python3-venv qrencode git curl
elif [[ "$PKG_MGR" == "dnf" ]]; then
    dnf install -y wireguard-tools python3 python3-pip qrencode git curl
fi

# --- Enable IP forwarding ---

log "Enabling IP forwarding..."
cat > /etc/sysctl.d/99-fireguard.conf <<EOF
net.ipv4.ip_forward=1
net.ipv6.conf.all.forwarding=1
EOF
sysctl --system > /dev/null 2>&1

# --- Clone / update repo ---

if [[ -d "$INSTALL_DIR/.git" ]]; then
    log "Updating existing installation..."
    cd "$INSTALL_DIR"
    git fetch origin "$BRANCH"
    git reset --hard "origin/$BRANCH"
else
    log "Cloning fireguard..."
    rm -rf "$INSTALL_DIR"
    git clone --depth 1 --branch "$BRANCH" "$REPO_URL" "$INSTALL_DIR"
fi

# --- Python virtual environment ---

log "Setting up Python environment..."
python3 -m venv "$VENV_DIR"
"$VENV_DIR/bin/pip" install --quiet --upgrade pip
"$VENV_DIR/bin/pip" install --quiet -r "$INSTALL_DIR/requirements.txt"

# --- Create system user ---

if ! id fireguard &>/dev/null; then
    useradd --system --no-create-home --shell /usr/sbin/nologin fireguard
    log "Created system user: fireguard"
fi

# --- Create directories ---

mkdir -p "$CONFIG_DIR" "$DATA_DIR" "$LOG_DIR"
chown fireguard:fireguard "$DATA_DIR" "$LOG_DIR"
chmod 750 "$DATA_DIR"

# --- Generate config ---

SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_urlsafe(48))")

DETECT_IP=$(hostname -I 2>/dev/null | awk '{print $1}' || curl -s4 ifconfig.me || echo "127.0.0.1")

if [[ ! -f "$CONFIG_DIR/fireguard.conf" ]]; then
    cat > "$CONFIG_DIR/fireguard.conf" <<EOF
[fireguard]
secret_key = $SECRET_KEY
database_path = $DATA_DIR/fireguard.db
wg_config_dir = /etc/wireguard
wg_interface = $WG_INTERFACE
listen_host = 0.0.0.0
listen_port = $UI_PORT
server_endpoint = $DETECT_IP
server_port = $WG_PORT
address_pool = $WG_NETWORK
wg_helper_script = $INSTALL_DIR/scripts/wg_helpers.sh
EOF
    chmod 640 "$CONFIG_DIR/fireguard.conf"
    chown root:fireguard "$CONFIG_DIR/fireguard.conf"
    log "Config written to $CONFIG_DIR/fireguard.conf"
else
    warn "Config already exists, keeping $CONFIG_DIR/fireguard.conf"
fi

# --- Setup WireGuard interface ---

chmod +x "$INSTALL_DIR/scripts/wg_helpers.sh"

if [[ ! -f "/etc/wireguard/$WG_INTERFACE.conf" ]]; then
    log "Generating WireGuard server keys..."
    SERVER_PRIVKEY=$(wg genkey)
    SERVER_PUBKEY=$(echo "$SERVER_PRIVKEY" | wg pubkey)

    # Detect default network interface
    DEFAULT_IFACE=$(ip route show default | awk '/default/ {print $5}' | head -1)
    DEFAULT_IFACE="${DEFAULT_IFACE:-eth0}"

    cat > "/etc/wireguard/$WG_INTERFACE.conf" <<EOF
[Interface]
PrivateKey = $SERVER_PRIVKEY
Address = $WG_SERVER_ADDR
ListenPort = $WG_PORT
SaveConfig = false
PostUp = iptables -A FORWARD -i %i -j ACCEPT; iptables -t nat -A POSTROUTING -o $DEFAULT_IFACE -j MASQUERADE
PostDown = iptables -D FORWARD -i %i -j ACCEPT; iptables -t nat -D POSTROUTING -o $DEFAULT_IFACE -j MASQUERADE
EOF
    chmod 600 "/etc/wireguard/$WG_INTERFACE.conf"
    log "WireGuard config created at /etc/wireguard/$WG_INTERFACE.conf"

    # Start WireGuard
    wg-quick up "$WG_INTERFACE"
    systemctl enable "wg-quick@$WG_INTERFACE"
else
    warn "WireGuard config already exists, keeping /etc/wireguard/$WG_INTERFACE.conf"
    # shellcheck disable=SC2034
    SERVER_PUBKEY=$(wg show "$WG_INTERFACE" public-key 2>/dev/null || echo "UNKNOWN")
    # Ensure it's running
    wg-quick up "$WG_INTERFACE" 2>/dev/null || true
fi

# --- Sudoers for fireguard user ---

cat > /etc/sudoers.d/fireguard <<EOF
# Allow fireguard to manage WireGuard via helper script
fireguard ALL=(root) NOPASSWD: $INSTALL_DIR/scripts/wg_helpers.sh *
fireguard ALL=(root) NOPASSWD: /usr/bin/wg show *
fireguard ALL=(root) NOPASSWD: /usr/bin/wg set *
fireguard ALL=(root) NOPASSWD: /usr/bin/wg-quick *
fireguard ALL=(root) NOPASSWD: /usr/bin/wg genkey
fireguard ALL=(root) NOPASSWD: /usr/bin/wg genpsk
fireguard ALL=(root) NOPASSWD: /usr/bin/wg pubkey
EOF
chmod 440 /etc/sudoers.d/fireguard
log "Sudoers configured for fireguard user"

# --- Initialize database and create admin ---

log "Initializing database..."
FIREGUARD_CONFIG="$CONFIG_DIR/fireguard.conf" "$VENV_DIR/bin/python" -c "
from fireguard.models import Database
from fireguard.config import Config
import os
os.environ['FIREGUARD_CONFIG'] = '$CONFIG_DIR/fireguard.conf'
cfg = Config.load()
db = Database(cfg.DATABASE_PATH)
db.init_db()

# Register local node
try:
    import subprocess
    pubkey = subprocess.run(['wg', 'show', '$WG_INTERFACE', 'public-key'],
                          capture_output=True, text=True).stdout.strip()
    if pubkey and not db.get_local_node():
        db.add_node(
            name='local',
            endpoint='$DETECT_IP',
            public_key=pubkey,
            address='$WG_SERVER_ADDR',
            wg_port=$WG_PORT,
            is_local=1,
        )
        print('Local node registered')
except Exception as e:
    print(f'Warning: could not register local node: {e}')

# Create admin user if none exists
import sqlite3
conn = sqlite3.connect(cfg.DATABASE_PATH)
if conn.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 0:
    import secrets
    admin_pass = secrets.token_urlsafe(16)
    db.create_user('admin', admin_pass)
    print(f'ADMIN_PASSWORD={admin_pass}')
conn.close()
" 2>&1 | tee /tmp/fireguard-init.log

ADMIN_PASS=$(grep "ADMIN_PASSWORD=" /tmp/fireguard-init.log | cut -d= -f2 || echo "")
rm -f /tmp/fireguard-init.log

chown -R fireguard:fireguard "$DATA_DIR"

# --- Install systemd service ---

log "Installing systemd service..."
cp "$INSTALL_DIR/systemd/fireguard.service" /etc/systemd/system/fireguard.service
systemctl daemon-reload
systemctl enable --now fireguard

# --- Done ---

echo ""
echo -e "${CYAN}============================================${NC}"
echo -e "${CYAN}   Fireguard installed successfully!${NC}"
echo -e "${CYAN}============================================${NC}"
echo ""
echo -e "  Web UI:    ${GREEN}http://$DETECT_IP:$UI_PORT${NC}"
echo -e "  Username:  ${GREEN}admin${NC}"
if [[ -n "$ADMIN_PASS" ]]; then
echo -e "  Password:  ${GREEN}$ADMIN_PASS${NC}"
fi
echo ""
echo -e "  WireGuard: ${GREEN}$WG_INTERFACE${NC} on port ${GREEN}$WG_PORT${NC}"
echo -e "  Network:   ${GREEN}$WG_NETWORK${NC}"
echo ""
echo -e "  ${YELLOW}Save the admin password above — it won't be shown again.${NC}"
echo ""
