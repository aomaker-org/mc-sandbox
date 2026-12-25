# Path: clouds-labs/docs/minecraft/rcon_telemetry_and_acl_spec.md
# Minecraft RCON Telemetry & Player ACL Specification
# Max Column: 80 Columns

## 1. Executive Summary & Problem Scope

This document formalizes the architecture for:
- **`HW-BACKLOG-08`**: Minecraft RCON Telemetry & Log Monitoring Service.
- **`MC-BACKLOG-01`**: Player Access Control Lists (ACL) & Role-Based Response
  Boundaries for `agy`.

The objective is to establish an automated, secure event pipeline bridging the
cloud-hosted Purpur Minecraft server with the sovereign WireGuard mesh
(`10.99.0.0/24`) and local developer environments, while enforcing strict
cryptographic identity and rate-limiting guardrails.

---

## 2. Infrastructure Discovery & RCON Security Audit

An active audit of `mc-sandbox-vm` (`10.99.0.1` / `163.192.22.222`) was
conducted on 2026-09-30 over the WireGuard overlay network:

### A. Active Container Stack (`/opt/minecraft/compose.yaml`)
- **Velocity Proxy (`minecraft-velocity-1`)**:
  - Image: `itzg/mc-proxy:latest`
  - Public Port: Bound to `0.0.0.0:25565` and `[::]:25565`.
  - Role: Front-line player ingress, DDoS mitigation, and modern forwarding.
- **Purpur Server (`minecraft-purpur-1`)**:
  - Image: `itzg/minecraft-server:latest` (Version 26.3, EULA accepted).
  - Memory: 2G initial, 4G max with Aikar flags.
  - Host Ports: **None published**. Game traffic routes strictly through the
    internal Docker bridge network (`minecraft_default`).

### B. RCON Configuration & Public Exposure Audit
- **Configuration** (`/opt/minecraft/purpur/server.properties`):
  ```properties
  enable-rcon=true
  rcon.port=25575
  rcon.password=<redacted_mesh_secret>
  broadcast-rcon-to-ops=true
  ```
- **Network Ingress Audit**:
  - `ss -tlnp` confirms `0.0.0.0:25575` is **NOT listening** on the host.
  - `docker port minecraft-purpur-1` confirms no host ports are mapped.
  - **Verdict**: RCON is strictly isolated inside the container network.
    The public IP (`163.192.22.222:25575`) has **ZERO exposure** to internet
    scanners.

### C. Mesh Ingress Architecture Options
1. **Option A (Zero-Open-Port via SSH - Active Default)**:
   - Remote agents invoke `rcon-cli` via batch SSH over the mesh:
     `ssh oci-mesh "docker compose exec -T purpur rcon-cli \"say <msg>\""`
   - Advantage: Requires zero open network ports on the host. Inherits ED25519
     cryptographic authentication.
2. **Option B (Mesh-Interface Port Publishing)**:
   - Map port 25575 strictly to the WireGuard interface in `compose.yaml`:
     ```yaml
     ports:
       - "10.99.0.1:25575:25575"
     ```
   - Advantage: Low-latency raw RCON socket connections directly from
     workstations on the mesh (`core11`, `core12`, `fg26`).
   - Guardrail: Must **never** be bound to `0.0.0.0` or public interfaces.

---

## 3. Player Access Control List (ACL) Model (`MC-BACKLOG-01`)

To prevent unauthorized players from triggering expensive LLM token generation
([Directive 14](file:///home/fekerr/src/clouds-labs/AI.md#L168-L197)) or manipulating server operations, a declarative
role-based access control system is established.

### A. Role Hierarchy
1. **`admin`**: Full cluster operator privileges. Unrestricted bot commands,
   RCON access, and administrative token generation (e.g. `Gearek`, `fekerr`).
2. **`trusted`**: Known laboratory collaborators. Can issue movement commands
   (`follow`, `stop`), query inventory, and trigger LLM responses up to an
   hourly token quota (e.g., 10,000 tokens/hr).
3. **`guest`**: Public or unrecognized players. Movement and LLM invocation
   are blocked. Receives canned guidance messages with zero token consumption.
4. **`denied`**: Explicitly blocked accounts. Silently ignored to prevent denial-
   of-service spam or context pollution.

### B. Declarative ACL Manifest
Managed in [`manifests/minecraft/player_acl.json`](file:///home/fekerr/src/clouds-labs/manifests/minecraft/player_acl.json) and
[`manifests/minecraft/player_acl.yaml`](file:///home/fekerr/src/clouds-labs/manifests/minecraft/player_acl.yaml). Evaluated dynamically via the
reusable module [`tools/minecraft_acl.py`](file:///home/fekerr/src/clouds-labs/tools/minecraft_acl.py).

---

## 4. Telemetry Watcher Service (`HW-BACKLOG-08`)

The telemetry daemon ([`tools/minecraft_telemetry_watcher.py`](file:///home/fekerr/src/clouds-labs/tools/minecraft_telemetry_watcher.py)) monitors
active gameplay events across the WireGuard tunnel:

1. **Log Streaming**: Non-intrusively tails `/opt/minecraft/purpur/logs/latest.log`
   using SSH batch commands over `oci-mesh` (`10.99.0.1`).
2. **Event Parsing**: Detects player joins, leaves, in-game chat, death notices,
   and server warning/error logs.
3. **ACL Tagging**: Enriches each event with the sender's ACL role and
   authorization flags (`can_trigger_llm`, `can_control_bot`).
4. **Telemetry Ledgers**: Emits structured JSONL entries to:
   - Pane 4 Context Buffer: [`logs/pane4-context.jsonl`](file:///home/fekerr/src/clouds-labs/logs/pane4-context.jsonl)
   - Telemetry Stream Log: `logs/minecraft-telemetry/telemetry_stream.jsonl`

<!-- end of file: clouds-labs/docs/minecraft/rcon_telemetry_and_acl_spec.md -->
