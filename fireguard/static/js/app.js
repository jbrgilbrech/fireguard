// Dashboard auto-refresh
(function () {
    const table = document.getElementById("peers-table");
    if (!table) return;

    function update() {
        fetch("/api/status")
            .then((r) => r.json())
            .then((data) => {
                document.getElementById("stat-clients").textContent = data.total_clients;
                document.getElementById("stat-active").textContent = data.active_peers;
                document.getElementById("stat-rx").textContent = data.total_rx;
                document.getElementById("stat-tx").textContent = data.total_tx;

                const tbody = table.querySelector("tbody");
                if (!data.clients.length) {
                    tbody.innerHTML = '<tr><td colspan="7" class="empty">No clients configured.</td></tr>';
                    return;
                }
                tbody.innerHTML = data.clients
                    .map(
                        (c) => `
                    <tr>
                        <td><a href="/clients/${c.id}">${esc(c.name)}</a></td>
                        <td><code>${esc(c.address)}</code></td>
                        <td>
                            <span class="status-dot ${c.connected ? "dot-online" : "dot-offline"}"></span>
                            ${c.connected ? "Connected" : "Idle"}
                        </td>
                        <td>${esc(c.latest_handshake)}</td>
                        <td>${esc(c.transfer_rx)}</td>
                        <td>${esc(c.transfer_tx)}</td>
                        <td><code>${esc(c.endpoint || "\u2014")}</code></td>
                    </tr>`
                    )
                    .join("");
            })
            .catch(() => {});
    }

    setInterval(update, 10000);
})();

function esc(str) {
    const d = document.createElement("div");
    d.textContent = str;
    return d.innerHTML;
}
