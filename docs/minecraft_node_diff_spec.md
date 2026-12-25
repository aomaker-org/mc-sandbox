# Path: docs/minecraft_node_diff_spec.md
# Minecraft Multi-Node Architecture & Delta Specification: OCI vs. FG26
# Max Column: 80 Columns (text) / 120 Chars (code)

This document formalizes the architectural configuration and runtime
differences between the primary cloud node (**OCI**) and the local edge
mirror node (**FG26**), and defines the exact patch set to synchronize or
interoperate the two stacks under Minecraft **v26.3** and **Mineflayer 1.21.11**.

---

## 1. Node Topology & Roles

| Parameter | OCI Cloud Node (`oci`) | FG26 Edge Node (`fg26`) |
| :--- | :--- | :--- |
| **Hostname / IP** | `163.192.22.222` / `chat.aomaker.org` | `10.0.0.30` (LAN) / `10.99.0.26` (WG) |
| **Cluster Role** | Primary Public Lobby & Cloud Backend | Edge Standby, Low-Latency Mirror & Lab |
| **Purpur Version**| Native 26.3 (Build 2635, Java 25) | Mirrored 26.3 stack (or legacy 26.2 fallback) |
| **Memory Limit** | 4500MB container ceiling | 4500MB container ceiling |
| **Proxy Target** | Velocity (`purpur:25565`) | Velocity (`10.0.0.30:25565`) |
| **Mineflayer** | Protocol 1.21.11 via ViaBackwards bridge | Protocol 1.21.11 (Native or ViaBackwards) |
| **Mineflayer Source**| `/opt/minecraft/tools/` | `~/src/mineflayer/` (Cloned per request) |

---

## 2. Option A: Protocol Bridge Implementation on OCI

To enable Mineflayer bots (speaking protocol **1.21.11**) to connect to the
native **Purpur 26.3** server on OCI alongside human players running 26.3, the
following bridge configuration is deployed:

### A. Required Plugins in `/opt/minecraft/purpur/plugins/`
1. **`ViaVersion.jar`** (v5.2.1+):
   - Manages packet translation across differing client protocol numbers.
2. **`ViaBackwards.jar`** (v5.2.1+):
   - Translates packets from older clients (1.21.11 / 1.20.x) so they can join
     newer backend versions (26.3).

### B. Velocity Modern Forwarding Configuration
In `/opt/minecraft/velocity/velocity.toml`:
```toml
player-info-forwarding-mode = "modern"
forwarding-secret-file = "/run/secrets/velocity_forwarding_secret"

[servers]
lobby = "purpur:25565"
oci   = "purpur:25565"
fg26  = "10.0.0.30:25565"

try = [ "lobby" ]

[forced-hosts]
"oci.aomaker.org" = [ "oci" ]
"fg26.aomaker.org" = [ "fg26" ]
```

### C. Purpur Server Properties Alignment
In `/opt/minecraft/purpur/server.properties`:
```properties
server-port=25565
online-mode=false
enforce-secure-profile=false
white-list=true
```

---

## 3. Node Configuration Differences & Patch Set

The following deltas exist between OCI and FG26:

### Delta 1: Network Endpoints & Compose Port Binding
* **OCI**: Velocity exposes `0.0.0.0:25565` to the public Internet; Purpur runs
  on the internal Docker network `purpur:25565` without public host port binding.
* **FG26**: Purpur exposes `10.0.0.30:25565` (or LAN port mapping) so that
  the OCI Velocity proxy or local LAN clients can connect directly across the
  WireGuard tunnel.
* **Patch**:
  ```diff
  --- docker/minecraft/compose.yaml (OCI)
  +++ docker/minecraft/compose.yaml (FG26)
  @@ -27,2 +27,4 @@
  -    # We do NOT expose 25565 to the host on OCI, forcing all traffic through Velocity.
  +    ports:
  +      - "25565:25565"
  ```

### Delta 2: Mineflayer Source & Agent Working Directories
* **OCI**: Managed via systemd service `minecraft-minion-manager.service` invoking
  `/opt/minecraft/tools/minecraft_agent.py`.
* **FG26**: Cloned to `/home/fekerr/src/mineflayer` to allow local inspection,
  custom plugin development, and protocol debugging.
* **Patch Command for FG26**:
  ```bash
  mkdir -p ~/src
  git clone https://github.com/PrismarineJS/mineflayer.git ~/src/mineflayer
  ```

---

## 4. Verification Checklist

1. [x] Purpur 26.3 running on OCI with Java 25.
2. [x] Full backup tarball captured to `gdrive:transfer/20260917_032129/`.
3. [x] OCI stack cloned to `fg26:~/oci-mirror/purpur/`.
4. [x] Velocity multi-node routing configured with `oci` and `fg26` backends.
5. [x] In-game help documentation published on `chat.aomaker.org/portal/games.html`.

<!-- end of file: docs/minecraft_node_diff_spec.md -->
