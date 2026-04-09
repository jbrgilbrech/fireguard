from __future__ import annotations

import os
import sqlite3
import sys
from datetime import datetime

import bcrypt

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS nodes (
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    endpoint TEXT NOT NULL,
    wg_port INTEGER DEFAULT 51820,
    public_key TEXT NOT NULL,
    private_key_encrypted TEXT,
    address TEXT NOT NULL,
    ssh_host TEXT,
    ssh_user TEXT,
    ssh_port INTEGER DEFAULT 22,
    is_local INTEGER DEFAULT 0,
    status TEXT DEFAULT 'unknown',
    last_seen TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS clients (
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    private_key TEXT NOT NULL,
    public_key TEXT NOT NULL,
    preshared_key TEXT,
    address TEXT NOT NULL,
    dns TEXT DEFAULT '1.1.1.1, 8.8.8.8',
    enabled INTEGER DEFAULT 1,
    node_id INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (node_id) REFERENCES nodes(id)
);
"""


class Database:
    def __init__(self, db_path: str):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path) if os.path.dirname(db_path) else ".", exist_ok=True)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def init_db(self):
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    # -- Users --

    def create_user(self, username: str, password: str):
        pw_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                (username, pw_hash),
            )

    def verify_user(self, username: str, password: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if row and bcrypt.checkpw(password.encode(), row["password_hash"].encode()):
            return dict(row)
        return None

    # -- Clients --

    def add_client(
        self,
        name: str,
        private_key: str,
        public_key: str,
        preshared_key: str,
        address: str,
        dns: str = "1.1.1.1, 8.8.8.8",
        node_id: int | None = None,
    ) -> dict:
        with self._connect() as conn:
            cursor = conn.execute(
                """INSERT INTO clients (name, private_key, public_key, preshared_key,
                   address, dns, node_id) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (name, private_key, public_key, preshared_key, address, dns, node_id),
            )
            return dict(
                conn.execute("SELECT * FROM clients WHERE id = ?", (cursor.lastrowid,)).fetchone()
            )

    def list_clients(self, node_id: int | None = None) -> list[dict]:
        with self._connect() as conn:
            if node_id is not None:
                rows = conn.execute(
                    "SELECT * FROM clients WHERE node_id = ? ORDER BY id", (node_id,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM clients ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def get_client(self, client_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone()
        return dict(row) if row else None

    def toggle_client(self, client_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone()
            if not row:
                return None
            new_state = 0 if row["enabled"] else 1
            conn.execute("UPDATE clients SET enabled = ? WHERE id = ?", (new_state, client_id))
            return dict(conn.execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone())

    def delete_client(self, client_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone()
            if row:
                conn.execute("DELETE FROM clients WHERE id = ?", (client_id,))
                return dict(row)
        return None

    def get_used_addresses(self) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT address FROM clients").fetchall()
        addrs = [r["address"] for r in rows]
        node_rows_conn = self._connect()
        node_rows = node_rows_conn.execute("SELECT address FROM nodes").fetchall()
        node_rows_conn.close()
        addrs.extend(r["address"] for r in node_rows)
        return addrs

    # -- Nodes --

    def add_node(
        self,
        name: str,
        endpoint: str,
        public_key: str,
        address: str,
        wg_port: int = 51820,
        private_key_encrypted: str | None = None,
        ssh_host: str | None = None,
        ssh_user: str | None = None,
        ssh_port: int = 22,
        is_local: int = 0,
    ) -> dict:
        with self._connect() as conn:
            cursor = conn.execute(
                """INSERT INTO nodes (name, endpoint, public_key, address, wg_port,
                   private_key_encrypted, ssh_host, ssh_user, ssh_port, is_local)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    name,
                    endpoint,
                    public_key,
                    address,
                    wg_port,
                    private_key_encrypted,
                    ssh_host,
                    ssh_user,
                    ssh_port,
                    is_local,
                ),
            )
            return dict(
                conn.execute("SELECT * FROM nodes WHERE id = ?", (cursor.lastrowid,)).fetchone()
            )

    def list_nodes(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM nodes ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def get_node(self, node_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,)).fetchone()
        return dict(row) if row else None

    def get_local_node(self) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM nodes WHERE is_local = 1").fetchone()
        return dict(row) if row else None

    def update_node_status(self, node_id: int, status: str):
        with self._connect() as conn:
            conn.execute(
                "UPDATE nodes SET status = ?, last_seen = ? WHERE id = ?",
                (status, datetime.utcnow().isoformat(), node_id),
            )

    def delete_node(self, node_id: int):
        with self._connect() as conn:
            conn.execute("DELETE FROM clients WHERE node_id = ?", (node_id,))
            conn.execute("DELETE FROM nodes WHERE id = ?", (node_id,))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--init":
        db_path = os.environ.get("FIREGUARD_DB_PATH", "/var/lib/fireguard/fireguard.db")
        db = Database(db_path)
        db.init_db()
        print(f"Database initialized at {db_path}")
