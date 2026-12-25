# Path: clouds-labs/docs/minecraft_docker_migration_plan.md
# Minecraft Docker Migration & Velocity Proxy Integration Plan

This document outlines the step-by-step migration plan for containerizing the
Purpur Minecraft Server, deploying a front-facing Velocity Proxy, and setting
up resource tracking and automated backups on the OCI VM.

---

## 🏛️ Deployment Topology

```mermaid
graph TD
    User[Minecraft Java Client] -->|Port 25565| Velocity[Velocity Proxy Container]
    Velocity -->|Docker Network Forwarding| Purpur[Purpur Game Server Container]
```

* **Velocity Proxy**: Listens on public port `25565`. Acts as the single entry
  point, handling encryption, DDoS mitigation, and player authentication.
* **Purpur Server**: Binds to port `25565` inside the Docker network. It does not
  expose any ports to the host interface, rendering it inaccessible to raw
  external scans.

---

## ⚙️ Container Configuration

The configuration files are pre-staged in the repository under:
* [docker/minecraft/compose.yaml](file:///home/fekerr/src/clouds-labs/docker/minecraft/compose.yaml)
* [docker/minecraft/velocity.toml](file:///home/fekerr/src/clouds-labs/docker/minecraft/velocity.toml)

### Resource & Memory Constraints
To prevent starving Zulip and host processes within the 12GB OCI Free Tier:
* **Velocity Limits**: Capped at `512MB` memory limit (typical consumption is
  150MB–250MB).
* **Purpur Limits**: Capped at `4.5GB` memory limit. Environment variables set
  `INIT_MEMORY=2G` and `MAX_MEMORY=4G` to lock JVM heap scaling.
* **Non-24/7 Running**: The game container (`purpur`) can be dynamically turned
  off when players are inactive, saving CPU and RAM:
  ```bash
  docker compose stop purpur
  ```
  While the light proxy (`velocity`) remains running to show a custom offline MOTD.

---

## 💾 Zero-Downtime Backup Strategy

Instead of copy-synced backups which risk corruption of changing region files
(`*.mca`), the backup sequence on OCI utilizes RCON to freeze active writes
temporarily:

1. **Flush and Lock**:
   `docker compose exec -T purpur mc-send-to-console save-off && mc-send-to-console save-all`
2. **Package**: Tarball the persistent `./purpur` data directory.
3. **Unlock**:
   `docker compose exec -T purpur mc-send-to-console save-on`
4. **Cloud Export**: Stream/Upload the tarball natively to Google Drive via the
   laptop's ephemeral Rclone config.

<!-- end of file: clouds-labs/docs/minecraft_docker_migration_plan.md -->
