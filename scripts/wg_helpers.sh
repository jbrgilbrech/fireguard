#!/usr/bin/env bash
# Fireguard WireGuard helper script
# Runs as root via sudoers — minimal surface area for privileged operations
set -euo pipefail

COMMAND="${1:-}"
shift || true

case "$COMMAND" in
    apply-config)
        IFACE="${1:-wg0}"
        wg-quick down "$IFACE" 2>/dev/null || true
        wg-quick up "$IFACE"
        echo "OK: $IFACE restarted"
        ;;

    sync-peer)
        ACTION="${1:-}"
        IFACE="${2:-wg0}"
        PUBKEY="${3:-}"

        if [ "$ACTION" = "add" ]; then
            ALLOWED_IPS="${4:-}"
            PSK="${5:-}"
            if [ -n "$PSK" ]; then
                echo "$PSK" | wg set "$IFACE" peer "$PUBKEY" preshared-key /dev/stdin allowed-ips "$ALLOWED_IPS"
            else
                wg set "$IFACE" peer "$PUBKEY" allowed-ips "$ALLOWED_IPS"
            fi
            echo "OK: peer added"
        elif [ "$ACTION" = "remove" ]; then
            wg set "$IFACE" peer "$PUBKEY" remove
            echo "OK: peer removed"
        else
            echo "ERROR: unknown sync-peer action: $ACTION" >&2
            exit 1
        fi
        ;;

    show-status)
        IFACE="${1:-wg0}"
        wg show "$IFACE" dump
        ;;

    generate-keys)
        PRIVATE=$(wg genkey)
        PUBLIC=$(echo "$PRIVATE" | wg pubkey)
        echo "$PRIVATE"
        echo "$PUBLIC"
        ;;

    *)
        echo "Usage: $0 {apply-config|sync-peer|show-status|generate-keys}" >&2
        exit 1
        ;;
esac
