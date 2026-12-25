# Path: clouds-labs/docs/minecraft/split_edge_proxy_topology.md
# Minecraft Split Edge Proxy Operational Runbook & Topology Guide
# Max Column: 80 Columns

## 1. Quick Reference & Fleet Endpoints

| Component | Host | Port / Binding | Target / Role |
| :--- | :--- | :--- | :--- |
| **Ingress** | `oci` | `0.0.0.0:25565` | Internet entry (`chat.aomaker.org`) |
| **Proxy** | `oci` | `10.99.0.1:25565` | Velocity to `10.99.0.26:25566` |
| **Purpur** | `fg26` | `10.99.0.26:25566` | Mesh ingress from OCI (Purpur) |
| **RCON** | `fg26` | `10.99.0.26:25575` | Sovereign mesh RCON console |
| **LAN Proxy**| `fg26` | `0.0.0.0:25565` | Local LAN players & AI minions |
| **Ollama** | `fg26` | `10.99.0.26:11434` | Offline SLM (`qwen2.5-1.5b-20L`) |

---

## 2. Service Management Runbook

### On OCI (`mc-sandbox-vm` / `10.99.0.1`)

The OCI VM runs **only** the Velocity proxy. Purpur is disabled via compose
profiles to protect system memory (reclaiming >3.1 GB of RAM).

```bash
# Check Velocity status on OCI
ssh oci-mesh "sudo docker ps | grep velocity"

# View live proxy connection logs
ssh oci-mesh "sudo docker logs -f --tail 50 minecraft-velocity-1"

# Restart the Velocity proxy service
ssh oci-mesh "cd /opt/minecraft && sudo docker compose restart velocity"
```

### On `fg26` Bare Metal (`10.99.0.26`)

`fg26` hosts the Purpur engine, world files, and local Velocity proxy:

```bash
# Check Minecraft containers on fg26
sg docker -c "docker ps | grep -E '(purpur|velocity)'"

# Tail Purpur game server logs
sg docker -c "docker logs -f --tail 50 minecraft-purpur-1"

# Restart the game server stack
cd /home/fekerr/srv/minecraft
sg docker -c "docker compose restart"
```

---

## 3. WireGuard Mesh Connectivity & Port Verification

To verify that the sovereign mesh path is operational between OCI and `fg26`:

```bash
# 1. Verify WireGuard ping latency (target: < 35ms)
ssh oci-mesh "ping -c 3 10.99.0.26"

# 2. Verify Purpur mesh ingress port from OCI
ssh oci-mesh "nc -zv 10.99.0.26 25566"

# 3. Verify sovereign RCON accessibility from OCI
ssh oci-mesh "nc -zv 10.99.0.26 25575"
```

---

## 4. Secret & Configuration Parity

Both Velocity proxies (OCI and `fg26`) require the identical modern forwarding
secret to communicate with Purpur:

1. **Velocity Proxy Config**:
   - `forwarding-secret-file = "forwarding.secret"` in `velocity.toml`.
2. **Purpur Server Config**:
   - `proxies.velocity.secret` in `purpur/config/paper-global.yml`.
3. **Secret Permissions**:
   - Always ensure secret files are restricted to permissions `0600`.

<!-- end of file: clouds-labs/docs/minecraft/split_edge_proxy_topology.md -->
