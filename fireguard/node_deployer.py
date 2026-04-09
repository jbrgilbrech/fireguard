from __future__ import annotations

import io

import paramiko


class NodeDeployer:
    def __init__(
        self,
        ssh_host: str,
        ssh_user: str,
        ssh_port: int = 22,
        ssh_key: str | None = None,
        ssh_password: str | None = None,
    ):
        self.ssh_host = ssh_host
        self.ssh_user = ssh_user
        self.ssh_port = ssh_port
        self.ssh_key = ssh_key
        self.ssh_password = ssh_password
        self.client: paramiko.SSHClient | None = None

    def connect(self):
        self.client = paramiko.SSHClient()
        self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        kwargs = {
            "hostname": self.ssh_host,
            "port": self.ssh_port,
            "username": self.ssh_user,
            "timeout": 30,
        }
        if self.ssh_key:
            key_file = io.StringIO(self.ssh_key)
            try:
                pkey = paramiko.RSAKey.from_private_key(key_file)
            except paramiko.SSHException:
                key_file.seek(0)
                pkey = paramiko.Ed25519Key.from_private_key(key_file)
            kwargs["pkey"] = pkey
        elif self.ssh_password:
            kwargs["password"] = self.ssh_password
        self.client.connect(**kwargs)

    def disconnect(self):
        if self.client:
            self.client.close()
            self.client = None

    def _exec(self, command: str, timeout: int = 120) -> str:
        if not self.client:
            raise RuntimeError("Not connected")
        stdin, stdout, stderr = self.client.exec_command(command, timeout=timeout)
        exit_code = stdout.channel.recv_exit_status()
        output = stdout.read().decode()
        err = stderr.read().decode()
        if exit_code != 0:
            raise RuntimeError(f"Command failed (exit {exit_code}): {command}\n{err}")
        return output

    def test_connection(self) -> bool:
        try:
            self.connect()
            result = self._exec("whoami")
            self.disconnect()
            return bool(result.strip())
        except Exception:
            return False

    def deploy(self, wg_config: str, node_name: str) -> dict:
        """Deploy WireGuard on the remote host. Returns remote public key."""
        self.connect()
        try:
            # Detect distro
            distro = self._exec("cat /etc/os-release | grep ^ID= | cut -d= -f2").strip().strip('"')

            # Install WireGuard
            if distro in ("ubuntu", "debian"):
                self._exec(
                    "sudo apt-get update -qq"
                    " && sudo apt-get install -y -qq wireguard wireguard-tools"
                )
            elif distro in ("centos", "rocky", "almalinux", "fedora"):
                self._exec("sudo dnf install -y wireguard-tools")
            else:
                raise RuntimeError(f"Unsupported distro: {distro}")

            # Enable IP forwarding
            self._exec("echo 'net.ipv4.ip_forward=1' | sudo tee /etc/sysctl.d/99-fireguard.conf")
            self._exec("sudo sysctl --system > /dev/null 2>&1")

            # Upload WireGuard config
            sftp = self.client.open_sftp()
            with sftp.file("/tmp/wg0.conf", "w") as f:
                f.write(wg_config)
            sftp.close()
            self._exec("sudo mv /tmp/wg0.conf /etc/wireguard/wg0.conf")
            self._exec("sudo chmod 600 /etc/wireguard/wg0.conf")

            # Start WireGuard
            self._exec("sudo wg-quick down wg0 2>/dev/null; sudo wg-quick up wg0")
            self._exec("sudo systemctl enable wg-quick@wg0")

            # Get public key
            pub_key = self._exec("sudo wg show wg0 public-key").strip()

            return {"public_key": pub_key, "distro": distro}
        finally:
            self.disconnect()

    def get_status(self) -> dict:
        """Get WireGuard status from remote node."""
        self.connect()
        try:
            output = self._exec("sudo wg show wg0 dump")
            lines = output.strip().split("\n")
            peers = []
            for line in lines[1:]:
                parts = line.split("\t")
                if len(parts) >= 8:
                    peers.append(
                        {
                            "public_key": parts[0],
                            "endpoint": parts[2] if parts[2] != "(none)" else None,
                            "latest_handshake": int(parts[4]) if parts[4] != "0" else 0,
                            "transfer_rx": int(parts[5]),
                            "transfer_tx": int(parts[6]),
                        }
                    )
            return {"running": True, "peers": peers}
        except Exception:
            return {"running": False, "peers": []}
        finally:
            self.disconnect()

    def add_peer(self, public_key: str, preshared_key: str | None, allowed_ips: str):
        self.connect()
        try:
            cmd = f"sudo wg set wg0 peer {public_key} allowed-ips {allowed_ips}"
            if preshared_key:
                cmd += f" preshared-key <(echo '{preshared_key}')"
                self._exec(f'bash -c "{cmd}"')
            else:
                self._exec(cmd)
        finally:
            self.disconnect()

    def remove_peer(self, public_key: str):
        self.connect()
        try:
            self._exec(f"sudo wg set wg0 peer {public_key} remove")
        finally:
            self.disconnect()
