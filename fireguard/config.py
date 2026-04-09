import configparser
import os
from dataclasses import dataclass


@dataclass
class Config:
    SECRET_KEY: str = "change-me-in-production"
    DATABASE_PATH: str = "/var/lib/fireguard/fireguard.db"
    WG_CONFIG_DIR: str = "/etc/wireguard"
    WG_INTERFACE: str = "wg0"
    LISTEN_HOST: str = "0.0.0.0"
    LISTEN_PORT: int = 5000
    SERVER_ENDPOINT: str = ""
    SERVER_PORT: int = 51820
    ADDRESS_POOL: str = "10.0.0.0/24"
    WG_HELPER_SCRIPT: str = "/opt/fireguard/scripts/wg_helpers.sh"
    TESTING: bool = False

    @classmethod
    def load(cls) -> "Config":
        cfg = cls()
        config_file = os.environ.get("FIREGUARD_CONFIG", "/etc/fireguard/fireguard.conf")
        if os.path.exists(config_file):
            parser = configparser.ConfigParser()
            parser.read(config_file)
            section = parser["fireguard"] if "fireguard" in parser else parser.defaults()
            for key in (
                "SECRET_KEY",
                "DATABASE_PATH",
                "WG_CONFIG_DIR",
                "WG_INTERFACE",
                "LISTEN_HOST",
                "SERVER_ENDPOINT",
                "ADDRESS_POOL",
                "WG_HELPER_SCRIPT",
            ):
                if key.lower() in section:
                    setattr(cfg, key, section[key.lower()])
            for key in ("LISTEN_PORT", "SERVER_PORT"):
                if key.lower() in section:
                    setattr(cfg, key, int(section[key.lower()]))

        env_map = {
            "FIREGUARD_SECRET_KEY": "SECRET_KEY",
            "FIREGUARD_DB_PATH": "DATABASE_PATH",
            "FIREGUARD_WG_CONFIG_DIR": "WG_CONFIG_DIR",
            "FIREGUARD_WG_INTERFACE": "WG_INTERFACE",
            "FIREGUARD_LISTEN_HOST": "LISTEN_HOST",
            "FIREGUARD_LISTEN_PORT": "LISTEN_PORT",
            "FIREGUARD_SERVER_ENDPOINT": "SERVER_ENDPOINT",
            "FIREGUARD_SERVER_PORT": "SERVER_PORT",
            "FIREGUARD_ADDRESS_POOL": "ADDRESS_POOL",
        }
        for env_var, attr in env_map.items():
            val = os.environ.get(env_var)
            if val is not None:
                if attr in ("LISTEN_PORT", "SERVER_PORT"):
                    setattr(cfg, attr, int(val))
                else:
                    setattr(cfg, attr, val)

        if not cfg.SERVER_ENDPOINT:
            cfg.SERVER_ENDPOINT = _detect_public_ip()

        return cfg


def _detect_public_ip() -> str:
    import subprocess

    try:
        result = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=5)
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip().split()[0]
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return "127.0.0.1"
