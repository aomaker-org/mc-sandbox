# Path: clouds-labs/docs/28-minecraft-split-edge-proxy-and-baremetal-compute-spec.md
# Minecraft Split Edge Proxy & Sovereign Bare-Metal Compute Architecture Spec
# Max Column: 80 Columns

## 1. Executive Summary & Problem Scope

This specification formalizes the decoupled Minecraft architecture across the
AOMaker fleet:
- **`MC-BACKLOG-02`**: Cloud edge ingress proxy preservation on OCI.
- **`HW-BACKLOG-09`**: Migration of heavy game tick, world, and SLM AI compute
  to `fg26` bare metal.

### Background & Resource Pressure
Previously, both the Velocity proxy and the heavy Purpur 26.3 game server ran
co-located on the OCI cloud VM (`mc-sandbox-vm`, 12 GB RAM). Combined with the
self-hosted Zulip v12 enterprise stack (PostgreSQL, RabbitMQ, Redis, Memcached,
Zulip server) and Corewars daemons, the JVM heap requirements (4.5 GB for
Purpur) and local Python minion bots caused significant memory pressure.

### The Decoupled Topology
To resolve resource contention while maintaining seamless internet player
connectivity:
1. **Public Edge Ingress (OCI)**: OCI retains the static internet IP address
   (`chat.aomaker.org` / `163.192.22.222`). It runs exclusively the lightweight
   Velocity proxy (`~250 MB` RAM), forwarding public players across the
   WireGuard tunnel (`10.99.0.0/24`). Heavy Purpur containers and AI bot
   services are disabled on OCI, reclaiming over `3.1 GB` of RAM and preserving
   `9.0 GiB` of available memory.
2. **Sovereign Game Engine (`fg26`)**: The bare-metal Ubuntu server
   (`10.99.0.26`, Intel Haswell i5-4590, 11 GB RAM) hosts the active Purpur
   game world, entity ticks, chunk generation, and local Ollama SLMs
   (`qwen2.5-1.5b-20L`).
3. **Local Mesh Velocity (`fg26`)**: A secondary Velocity instance runs on
   `fg26:25565` to serve LAN players and local autonomous AI minions
   (`local-code-plower`), guaranteeing Directive 18 (Air-Gap & Zero-Cloud
   Survivability) with sub-millisecond local latency.

---

## 2. Component & Network Ingress Topology

```
[Public Internet Players]
           │
           ▼ (chat.aomaker.org:25565)
┌────────────────────────────────────────────────────────┐
│ OCI Mesh Node (10.99.0.1 / 163.192.22.222)             │
│  - Service: itzg/mc-proxy:latest (Velocity Ingress)    │
│  - Host Port: 0.0.0.0:25565 / [::]:25565               │
│  - Purpur Service: Disabled (profiles: ["disabled"])   │
│  - RAM Footprint: ~250 MB (9.0 GiB available memory)   │
└──────────────────────────┬─────────────────────────────┘
                           │ WireGuard Overlay Mesh (10.99.0.0/24)
                           │ Latency: ~26ms | MTU: 1420
                           ▼
┌────────────────────────────────────────────────────────┐
│ fg26 Sovereign Bare-Metal Node (10.99.0.26 / 10.0.0.31)│
│                                                        │
│  ┌──────────────────────┐    ┌──────────────────────┐  │
│  │ Local Velocity Proxy ├───►│ Purpur 26.3 Server   │  │
│  │ Port: 25565 (LAN/WG) │    │ Port: 10.99.0.26:    │  │
│  └──────────▲───────────┘    │       25566 (Game)   │  │
│             │                │ Port: 10.99.0.26:    │  │
│       Local Minions          │       25575 (RCON)   │  │
│     (local-code-plower)      └──────────▲───────────┘  │
│                                         │              │
│                              OCI Ingress Forwarding    │
│                              (HMAC-Signed Modern Auth) │
└────────────────────────────────────────────────────────┘
```

---

## 3. Node Configuration Specifications

### A. OCI Cloud Node (`mc-sandbox-vm` / `10.99.0.1`)

1. **Docker Compose (`/opt/minecraft/compose.yaml`)**:
   - `velocity`:
     - Image: `itzg/mc-proxy:latest`
     - Ports: `25565:25565`
     - Env: `TYPE=VELOCITY`, `VELOCITY_FORWARDING_MODE=MODERN`
     - Secrets: `velocity_forwarding_secret` mounted to
       `/server/forwarding.secret`
     - Memory limit: `512M`
   - `purpur`:
     - Configured with `profiles: ["disabled"]` to prevent execution during
       standard `docker compose up` invocations.
2. **Velocity Routing Configuration (`/opt/minecraft/velocity/velocity.toml`)**:
   ```toml
   bind = "0.0.0.0:25565"
   motd = "Welcome to the AOMaker Sandbox!"
   player-info-forwarding-mode = "modern"
   forwarding-secret-file = "forwarding.secret"

   [servers]
   lobby = "10.99.0.26:25566"
   try = ["lobby"]
   ```

### B. `fg26` Bare-Metal Node (`10.99.0.26`)

1. **Docker Compose (`/home/fekerr/srv/minecraft/compose.yaml`)**:
   - `purpur`:
     - Image: `itzg/minecraft-server:latest` (Version 26.3, Purpur)
     - Memory limits: `INIT_MEMORY=2G`, `MAX_MEMORY=4G`
     - Port mappings:
       - `10.99.0.26:25566:25565`: WireGuard mesh game ingress (OCI target).
       - `10.99.0.26:25575:25575`: Sovereign RCON administration.
   - `velocity`:
     - Image: `itzg/mc-proxy:latest`
     - Port mappings: `25565:25565` on host (accessible on LAN and WireGuard).
     - Upstream target: `purpur:25565` across internal Docker bridge.
2. **Purpur Configuration (`purpur/config/paper-global.yml`)**:
   ```yaml
   proxies:
     velocity:
       enabled: true
       online-mode: true
       secret: <shared_mesh_hmac_secret>
   ```

---

## 4. Cryptographic Authentication & Forwarding Handshake

To prevent UUID spoofing, offline account takeover, and IP masking:
1. **Shared Secret Parity**: Both the OCI Velocity proxy and the `fg26` Velocity
   proxy share the exact cryptographic secret string with Purpur's
   `paper-global.yml`.
2. **Handshake Flow**:
   - Client connects to OCI Velocity on port `25565`.
   - OCI Velocity signs player credentials (UUID, username, public IP address,
     skin properties) using HMAC-SHA256 with the shared secret.
   - OCI Velocity transmits packet `velocity:player_info` over WireGuard to
     Purpur on `10.99.0.26:25566`.
   - Purpur verifies the signature against its local secret and spawns the
     entity in the overworld.

---

## 5. Offline Survivability & Air-Gap Compliance (Directive 18)

- **Local Autonomy**: When the internet connection or OCI VM is unavailable,
  the local `fg26` Velocity proxy continues operating on `10.99.0.26:25565`.
- **Zero Cloud AI Burn**: Autonomous AI minions (`local-code-plower`) connect
  locally to `10.99.0.26:25565` with SLM inference routed to the local Ollama
  instance on `10.99.0.26:11434` (`qwen2.5-1.5b-20L`), consuming zero cloud
  tokens and incurring zero external bandwidth.

---

## 6. Verification & Telemetry Audit

The split architecture was verified live via the following telemetry steps:
1. **OCI Socket Probe**: `nc -zv 10.99.0.26 25566` confirmed TCP connectivity
   across WireGuard (RTT: `26.8 ms`).
2. **Minion Ingress Test**: `Minion_agy` connected to `10.99.0.1:25565` (OCI).
   - OCI Velocity logged:
     `[connected player] Minion_agy (/10.99.0.26:34356) has connected`
     `[server connection] Minion_agy -> lobby has connected`
   - `fg26` Purpur logged:
     `UUID of player Minion_agy is 75568b9e-ba23-3ad2-815e-ec5e6a6432e5`
     `Minion_agy logged in with entity id 79 at (6.5, 86.0, 7.5)`
3. **Zulip Broadcast**: Event broadcast dispatched to stream `#agent-sync`
   (Message ID: 347).

<!-- end of file: clouds-labs/docs/28-minecraft-split-edge-proxy-and-baremetal-compute-spec.md -->
