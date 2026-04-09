from __future__ import annotations

import functools

from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from . import wg_manager
from .config import Config
from .models import Database
from .node_deployer import NodeDeployer


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    if test_config:
        cfg = Config()
        for k, v in test_config.items():
            setattr(cfg, k, v)
        app.config["TESTING"] = True
    else:
        cfg = Config.load()

    app.secret_key = cfg.SECRET_KEY
    app.config["cfg"] = cfg
    db = Database(cfg.DATABASE_PATH)
    db.init_db()
    app.config["db"] = db

    # --- Auth ---

    def login_required(f):
        @functools.wraps(f)
        def decorated(*args, **kwargs):
            if not session.get("user_id"):
                return redirect(url_for("login"))
            return f(*args, **kwargs)

        return decorated

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            user = db.verify_user(username, password)
            if user:
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                return redirect(url_for("dashboard"))
            flash("Invalid credentials", "error")
        return render_template("login.html")

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    # --- Dashboard ---

    @app.route("/")
    @login_required
    def dashboard():
        cfg = app.config["cfg"]
        status = wg_manager.get_interface_status(cfg.WG_HELPER_SCRIPT, cfg.WG_INTERFACE)
        clients = db.list_clients()
        # Match peers to clients by public key
        peer_map = {p["public_key"]: p for p in status.get("peers", [])}
        for client in clients:
            peer = peer_map.get(client["public_key"], {})
            client["connected"] = bool(peer.get("latest_handshake", 0))
            handshake = peer.get("latest_handshake", 0)
            client["latest_handshake"] = wg_manager.format_handshake(handshake)
            client["transfer_rx"] = wg_manager.format_bytes(peer.get("transfer_rx", 0))
            client["transfer_tx"] = wg_manager.format_bytes(peer.get("transfer_tx", 0))
            client["peer_endpoint"] = peer.get("endpoint")

        nodes = db.list_nodes()
        total_rx = sum(p.get("transfer_rx", 0) for p in status.get("peers", []))
        total_tx = sum(p.get("transfer_tx", 0) for p in status.get("peers", []))
        active_peers = sum(1 for p in status.get("peers", []) if p.get("latest_handshake", 0) > 0)

        return render_template(
            "dashboard.html",
            clients=clients,
            nodes=nodes,
            status=status,
            total_rx=wg_manager.format_bytes(total_rx),
            total_tx=wg_manager.format_bytes(total_tx),
            active_peers=active_peers,
        )

    @app.route("/api/status")
    @login_required
    def api_status():
        cfg = app.config["cfg"]
        status = wg_manager.get_interface_status(cfg.WG_HELPER_SCRIPT, cfg.WG_INTERFACE)
        clients = db.list_clients()
        peer_map = {p["public_key"]: p for p in status.get("peers", [])}
        result = []
        for client in clients:
            peer = peer_map.get(client["public_key"], {})
            result.append(
                {
                    "id": client["id"],
                    "name": client["name"],
                    "address": client["address"],
                    "connected": bool(peer.get("latest_handshake", 0)),
                    "latest_handshake": wg_manager.format_handshake(
                        peer.get("latest_handshake", 0)
                    ),
                    "transfer_rx": wg_manager.format_bytes(peer.get("transfer_rx", 0)),
                    "transfer_tx": wg_manager.format_bytes(peer.get("transfer_tx", 0)),
                    "endpoint": peer.get("endpoint"),
                }
            )
        total_rx = sum(p.get("transfer_rx", 0) for p in status.get("peers", []))
        total_tx = sum(p.get("transfer_tx", 0) for p in status.get("peers", []))
        return jsonify(
            {
                "running": status.get("running", False),
                "active_peers": sum(1 for c in result if c["connected"]),
                "total_clients": len(clients),
                "total_rx": wg_manager.format_bytes(total_rx),
                "total_tx": wg_manager.format_bytes(total_tx),
                "clients": result,
            }
        )

    # --- Clients ---

    @app.route("/clients")
    @login_required
    def clients_list():
        clients = db.list_clients()
        nodes = db.list_nodes()
        return render_template("clients.html", clients=clients, nodes=nodes)

    @app.route("/clients", methods=["POST"])
    @login_required
    def clients_create():
        cfg = app.config["cfg"]
        name = request.form.get("name", "").strip()
        dns = request.form.get("dns", "1.1.1.1, 8.8.8.8").strip()
        node_id = request.form.get("node_id")
        node_id = int(node_id) if node_id else None

        if not name:
            flash("Client name is required", "error")
            return redirect(url_for("clients_list"))

        try:
            private_key, public_key = wg_manager.generate_keypair()
            preshared_key = wg_manager.generate_preshared_key()
            used = db.get_used_addresses()
            address = wg_manager.allocate_address(cfg.ADDRESS_POOL, used)

            client = db.add_client(
                name=name,
                private_key=private_key,
                public_key=public_key,
                preshared_key=preshared_key,
                address=address,
                dns=dns,
                node_id=node_id,
            )

            # Hot-add peer to WireGuard
            try:
                target_node = db.get_node(node_id) if node_id else db.get_local_node()
                if target_node and target_node.get("is_local"):
                    wg_manager.sync_peer_add(
                        cfg.WG_HELPER_SCRIPT,
                        cfg.WG_INTERFACE,
                        public_key,
                        preshared_key,
                        address,
                    )
                elif target_node and target_node.get("ssh_host"):
                    deployer = NodeDeployer(
                        target_node["ssh_host"],
                        target_node["ssh_user"],
                        target_node.get("ssh_port", 22),
                    )
                    deployer.add_peer(public_key, preshared_key, address)
            except Exception as e:
                flash(f"Client created but failed to sync peer: {e}", "warning")

            flash(f"Client '{name}' created", "success")
            return redirect(url_for("client_detail", client_id=client["id"]))
        except Exception as e:
            flash(f"Error creating client: {e}", "error")
            return redirect(url_for("clients_list"))

    @app.route("/clients/<int:client_id>")
    @login_required
    def client_detail(client_id: int):
        client = db.get_client(client_id)
        if not client:
            abort(404)
        node = db.get_node(client["node_id"]) if client.get("node_id") else db.get_local_node()
        config_text = ""
        if node:
            config_text = wg_manager.build_client_config(client, node)
        return render_template(
            "client_detail.html", client=client, node=node, config_text=config_text
        )

    @app.route("/clients/<int:client_id>/config")
    @login_required
    def client_config_download(client_id: int):
        client = db.get_client(client_id)
        if not client:
            abort(404)
        node = db.get_node(client["node_id"]) if client.get("node_id") else db.get_local_node()
        if not node:
            abort(500)
        config_text = wg_manager.build_client_config(client, node)
        import io

        buf = io.BytesIO(config_text.encode())
        return send_file(
            buf, mimetype="text/plain", as_attachment=True, download_name=f"{client['name']}.conf"
        )

    @app.route("/clients/<int:client_id>/qr")
    @login_required
    def client_qr(client_id: int):
        client = db.get_client(client_id)
        if not client:
            abort(404)
        node = db.get_node(client["node_id"]) if client.get("node_id") else db.get_local_node()
        if not node:
            abort(500)
        config_text = wg_manager.build_client_config(client, node)
        png_data = wg_manager.generate_qr_code(config_text)
        import io

        return send_file(io.BytesIO(png_data), mimetype="image/png")

    @app.route("/clients/<int:client_id>/toggle", methods=["POST"])
    @login_required
    def client_toggle(client_id: int):
        cfg = app.config["cfg"]
        client = db.toggle_client(client_id)
        if not client:
            abort(404)
        try:
            if client["enabled"]:
                wg_manager.sync_peer_add(
                    cfg.WG_HELPER_SCRIPT,
                    cfg.WG_INTERFACE,
                    client["public_key"],
                    client.get("preshared_key"),
                    client["address"],
                )
            else:
                wg_manager.sync_peer_remove(
                    cfg.WG_HELPER_SCRIPT,
                    cfg.WG_INTERFACE,
                    client["public_key"],
                )
        except Exception as e:
            flash(f"Toggle saved but WireGuard sync failed: {e}", "warning")
        status = "enabled" if client["enabled"] else "disabled"
        flash(f"Client '{client['name']}' {status}", "success")
        return redirect(url_for("client_detail", client_id=client_id))

    @app.route("/clients/<int:client_id>/delete", methods=["POST"])
    @login_required
    def client_delete(client_id: int):
        cfg = app.config["cfg"]
        client = db.delete_client(client_id)
        if not client:
            abort(404)
        try:
            wg_manager.sync_peer_remove(
                cfg.WG_HELPER_SCRIPT,
                cfg.WG_INTERFACE,
                client["public_key"],
            )
        except Exception:
            pass
        flash(f"Client '{client['name']}' deleted", "success")
        return redirect(url_for("clients_list"))

    # --- Nodes ---

    @app.route("/nodes")
    @login_required
    def nodes_list():
        nodes = db.list_nodes()
        return render_template("nodes.html", nodes=nodes)

    @app.route("/nodes/deploy", methods=["GET", "POST"])
    @login_required
    def node_deploy():
        cfg = app.config["cfg"]
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            ssh_host = request.form.get("ssh_host", "").strip()
            ssh_user = request.form.get("ssh_user", "root").strip()
            ssh_port = int(request.form.get("ssh_port", "22"))
            ssh_password = request.form.get("ssh_password", "").strip() or None
            ssh_key = request.form.get("ssh_key", "").strip() or None
            wg_port = int(request.form.get("wg_port", "51820"))

            if not name or not ssh_host:
                flash("Name and SSH host are required", "error")
                return render_template("node_deploy.html")

            try:
                # Generate keys for the new node
                private_key, public_key = wg_manager.generate_keypair()
                used = db.get_used_addresses()
                address = wg_manager.allocate_node_address(cfg.ADDRESS_POOL, used)

                # Build the node's WireGuard config
                local_node = db.get_local_node()
                node_config_lines = [
                    "[Interface]",
                    f"PrivateKey = {private_key}",
                    f"Address = {address}",
                    f"ListenPort = {wg_port}",
                    "SaveConfig = false",
                    "PostUp = iptables -A FORWARD -i %i -j ACCEPT;"
                    " iptables -t nat -A POSTROUTING -o eth0 -j MASQUERADE",
                    "PostDown = iptables -D FORWARD -i %i -j ACCEPT;"
                    " iptables -t nat -D POSTROUTING -o eth0 -j MASQUERADE",
                    "",
                ]

                # If there's a local node, add it as a peer on the new node
                if local_node:
                    node_config_lines.extend(
                        [
                            "# Hub node",
                            "[Peer]",
                            f"PublicKey = {local_node['public_key']}",
                            f"Endpoint = {local_node['endpoint']}:{local_node['wg_port']}",
                            f"AllowedIPs = {cfg.ADDRESS_POOL}",
                            "PersistentKeepalive = 25",
                            "",
                        ]
                    )

                wg_config = "\n".join(node_config_lines)

                deployer = NodeDeployer(ssh_host, ssh_user, ssh_port, ssh_key, ssh_password)
                deployer.deploy(wg_config, name)

                # Encrypt private key before storing
                import base64
                import hashlib

                from cryptography.fernet import Fernet

                fernet_key = base64.urlsafe_b64encode(
                    hashlib.sha256(cfg.SECRET_KEY.encode()).digest()
                )
                fernet = Fernet(fernet_key)
                encrypted_pk = fernet.encrypt(private_key.encode()).decode()

                node = db.add_node(
                    name=name,
                    endpoint=ssh_host,
                    public_key=public_key,
                    address=address,
                    wg_port=wg_port,
                    private_key_encrypted=encrypted_pk,
                    ssh_host=ssh_host,
                    ssh_user=ssh_user,
                    ssh_port=ssh_port,
                )
                db.update_node_status(node["id"], "online")

                # Add the new node as a peer on the local WireGuard
                if local_node:
                    try:
                        wg_manager.sync_peer_add(
                            cfg.WG_HELPER_SCRIPT,
                            cfg.WG_INTERFACE,
                            public_key,
                            None,
                            address.split("/")[0] + "/32",
                        )
                    except Exception as e:
                        flash(f"Node deployed but local peer add failed: {e}", "warning")

                flash(f"Node '{name}' deployed successfully", "success")
                return redirect(url_for("nodes_list"))
            except Exception as e:
                flash(f"Deployment failed: {e}", "error")
                return render_template("node_deploy.html")

        return render_template("node_deploy.html")

    @app.route("/nodes/<int:node_id>")
    @login_required
    def node_detail(node_id: int):
        node = db.get_node(node_id)
        if not node:
            abort(404)
        clients = db.list_clients(node_id=node_id)
        return render_template("node_detail.html", node=node, clients=clients)

    @app.route("/nodes/<int:node_id>/refresh", methods=["POST"])
    @login_required
    def node_refresh(node_id: int):
        node = db.get_node(node_id)
        if not node:
            abort(404)
        try:
            if node.get("is_local"):
                cfg = app.config["cfg"]
                status = wg_manager.get_interface_status(cfg.WG_HELPER_SCRIPT, cfg.WG_INTERFACE)
                db.update_node_status(node_id, "online" if status["running"] else "offline")
            elif node.get("ssh_host"):
                deployer = NodeDeployer(
                    node["ssh_host"], node["ssh_user"], node.get("ssh_port", 22)
                )
                status = deployer.get_status()
                db.update_node_status(node_id, "online" if status["running"] else "offline")
            flash("Node status refreshed", "success")
        except Exception as e:
            db.update_node_status(node_id, "offline")
            flash(f"Failed to reach node: {e}", "error")
        return redirect(url_for("node_detail", node_id=node_id))

    return app


if __name__ == "__main__":
    app = create_app()
    cfg = app.config["cfg"]
    app.run(host=cfg.LISTEN_HOST, port=cfg.LISTEN_PORT, debug=True)
