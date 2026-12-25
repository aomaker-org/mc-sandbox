# mc-sandbox

Live OCI Minecraft sandbox ("a real thing") for gameplay, automation, and
AI / ROS 2 minion experiments.

## Repo Boundary

- **`aomaker-org/mc-sandbox` (primary):** declarative compose/config copies,
  lifecycle scripts, and operational docs for the live `oci-mesh` deployment.
- **`fekerr/mc-sandbox` (secondary & backlog):** ideas, experiments, and
  `initial-input-pool` issues (`#1` dynamic signs/event markers, `#2` ROS 2 +
  small LLM minion architecture, `#3` Velocity proxy hygiene).
- **`clouds-labs` (technical layer):** WireGuard/mesh topology, Docker/systemd
  patterns, firewall/proxy templates, backup/rclone mechanics, and generic
  runbooks. Minecraft files are migrating here gradually without deleting
  history.

## Lazy-Hydrated Layout

Keep git lightweight:

- **In git:** small declarative configs (minus secrets), lifecycle scripts, and
  docs.
- **Outside git (hydrated on demand):** world data, server JARs, container
  images, logs, and secrets (`forwarding.secret`, etc.).

## Current `oci-mesh` State (2026-12-24)

- `mc.aomaker.org` resolves to `oci-mesh`.
- **Proxy (`velocity`):** `minecraft-velocity-1` on `0.0.0.0:25565` — toggled
  on/off on demand (`scripts/mc-switch.sh`). Currently **off**.
- **Backend (`horizon`):** `horizon-engine` on `0.0.0.0:25567` (panel
  `127.0.0.1:8130`), auto-paused when empty. Version `26.3`.
- **Disabled:** `purpur` (`profiles: ["disabled"]`).
- **Whitelist/Op:** `Gearek` is whitelisted and op'd on Horizon.

## Quick Switch

```bash
./scripts/mc-switch.sh status
./scripts/mc-switch.sh on
./scripts/mc-switch.sh off
```
