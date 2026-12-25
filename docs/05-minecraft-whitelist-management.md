# Path: docs/05-minecraft-whitelist-management.md
# ==============================================================================
# Script Name : 05-minecraft-whitelist-management.md
# Description : Minecraft whitelist management tools, RCON, and bot lifecycle.
# Max Margin  : 80 Columns
# Version     : 1.1.0 (Refreshed 2026-09-16)
# ==============================================================================

# Minecraft Whitelist Management Guide

This document describes the whitelist management tools, log rotation chores,
and RCON mechanisms implemented for the OCI Minecraft stack and Mineflayer bots.

---

## 💻 1. Execution Context (Where to Run)

* **`manage_minecraft.py` (Remote & Local CLI)**:
  Runs on your **local machine**. Connects to the OCI instance remotely via
  SSH and RCON using key file `~/.ssh/oci-ssh.key`.
* **`minecraft_minion_manager.py` (Server-Only Daemon)**:
  Runs **on the remote OCI VM** itself (systemd service `minecraft-minion-manager`).
  Reads local log files (`/opt/minecraft/purpur/logs/latest.log`) and manages
  Mineflayer bot lifecycles.
* **`tools/chores/rotate_minecraft_logs.py` (Log Rotation Chore)**:
  Rotates, compresses (`.gz`), and retains the latest 10 uncompressed logs.

---

## 🛠️ 2. CLI Whitelist Controls

The CLI tool `tools/manage_minecraft.py` manages the server whitelist:

### 1. Enabling the Whitelist
```bash
python tools/manage_minecraft.py whitelist-on
```
* Issues RCON command `whitelist on` to the Minecraft server immediately.
* Updates remote `/opt/minecraft/purpur/server.properties` (`white-list=true`).
* Updates local configuration mirror `mirrors/oci/minecraft/server.properties`.

### 2. Disabling the Whitelist
```bash
python tools/manage_minecraft.py whitelist-off
```
* Issues RCON command `whitelist off`.
* Updates remote and mirrored `server.properties` (`white-list=false`).

### 3. Adding Players to the Whitelist
```bash
# Add specific player:
python tools/manage_minecraft.py whitelist-add <PlayerName>

# Interactive player roster from recent logs:
python tools/manage_minecraft.py whitelist-add
```

---

## 📋 3. Log Inspection & Ambient Broadcasts

Use `tools/minecraft_log_tail_rcon.py` to tail recent server logs and inspect
chat events, player logins, and system warnings:

```bash
# Inspect last 5 minutes of server logs:
python3 tools/minecraft_log_tail_rcon.py --window 5.0

# Broadcast ambient status message into server chat:
python3 tools/minecraft_log_tail_rcon.py --broadcast "System audit complete."
```

---

## 🌐 4. Velocity Multi-Node Backend Routing

Velocity routes player traffic across OCI and FG26 nodes:
* `/server` : Displays available registered servers (`lobby`, `oci`, `fg26`).
* `/server oci` : Directs connection to OCI Purpur 26.3 backend.
* `/server fg26` : Directs connection to FG26 local fallback node.
* **Forced Hosts**:
  * `oci.aomaker.org` -> Automatically lands on `oci`.
  * `fg26.aomaker.org` -> Automatically lands on `fg26`.

For the complete multi-node delta specification and Option A protocol bridge details, see:
* [`docs/minecraft_node_diff_spec.md`](file:///home/fekerr/src/clouds-labs/docs/minecraft_node_diff_spec.md)

<!-- end of file: docs/05-minecraft-whitelist-management.md -->


