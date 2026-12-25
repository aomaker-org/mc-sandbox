# Path: docs/minecraft_issues.md
# Minecraft Server Issues & Tasks

This document tracks known issues, configurations, and maintenance tasks for the
active Velocity + Purpur Minecraft server stack running on the OCI gateway VM.

---

## [Checklist] Active Issues

### 1. Merlin & Talos Responsiveness
* **Description**: The chatbot daemon (Merlin) and/or related agents (Talos)
  can show latency during remote Ollama LLM completion.
* **Goal**: Maintain deterministic fast-path regex bypasses for high-frequency
  commands (minion tp, day/night, weather, food, entity rescue) to ensure zero
  latency while Ollama handles creative natural dialogue.

### 2. Minion JS-Python IPC Bridge Stability & Thread-Safety
* **Description**: Concurrent access to the `javascript` IPC bridge by the
  background `telemetry_loop` thread while long operations (like `dig` or
  pathfinding) are executing can trigger `BrokenBarrierError`, causing
  `Timed out accessing 'entity'` and fatal `BridgeException` process crashes.
* **Goal**: Synchronize or isolate bridge calls, add lock protection, and
  safeguard property polling in `telemetry_loop` against bridge stalls.
* **Target File**: `tools/minecraft_agent.py`.

### 3. Dynamic Mining Timeout & Block Hardness Validation
* **Description**: Mining hard blocks (e.g., obsidian) without optimal tools
  exceeds default Mineflayer dig timeouts, resulting in timeout exceptions
  and subsequent IPC bridge corruption.
* **Goal**: Dynamically calculate break times based on equipped tool and block
  hardness before calling `bot.dig()`, or reject digging if required tool is
  missing with helpful chat feedback.
* **Target File**: `tools/minecraft_agent.py`.

### 4. Minion Process Health & Auto-Recovery in Minion Manager
* **Description**: If a minion process terminates unexpectedly while the player
  is still online, `minecraft_minion_manager` does not detect the crash or
  attempt recovery until the player reconnects.
* **Goal**: Implement subprocess heartbeat checks and auto-respawn logic in
  `tools/minecraft_minion_manager.py`.
* **Target File**: `tools/minecraft_minion_manager.py`.

---

## ✅ Resolved Issues

### 1. Message Of The Day (MOTD) Configuration
* **Description**: Escaped formatting tags in Velocity MOTD.
* **Status**: Resolved (2026-08-23). Updated to `"Welcome to the AOMaker Sandbox!"`
* **Target File**: `mirrors/oci/minecraft/velocity.toml`.

### 2. Merlin "Fake Mail" (Zulip/SMTP) Integration
* **Description**: Integrate Merlin with self-hosted SMTP mock server.
* **Status**: Resolved (2026-08-28). Added `send_fake_mail` helper and email
  tags parsing in `tools/minecraft_npc_ollama.py`.

### 3. Stuck Entity Relocation
* **Description**: Summoned entities (like Iron Golems) getting stuck in blocks.
* **Status**: Resolved (2026-08-28). Added `free_entity` RCON teleportation
  parsing for entities near the player.

### 4. Minion Communication and Help Commands
* **Description**: Minion chat feedback throws `ReferenceError: bot is not
  defined` and lacks flexible prefix handling.
* **Status**: Resolved (2026-08-28 / 2026-08-31). Fixed `bot.chat` native
  dispatch, added regex prefix normalization (`minion:`, `minion,`, `hey minion`),
  expanded command aliases (guard, mine, build, drop, plant, torch), and added
  unrecognized command error reporting.
* **Target File**: `tools/minecraft_agent.py`.

### 5. Golem Anger Forgiveness Spell
* **Description**: Iron golems remain permanently aggressive when hit.
* **Status**: Resolved (2026-08-31). Added comprehensive trigger matching
  (`forgive`, `calm golem`, `soothe golem`, `reset golem`) executing RCON
  data modification on `AngerTime` and `AngryAt`.
* **Target File**: `tools/minecraft_npc_ollama.py`.

### 6. Fail-Safe Logging of Unhandled Requests
* **Description**: Intercept failed commands or unhandled player requests and
  record them for developer review.
* **Status**: Resolved (2026-08-31). Added `log_in_game_issue` helper capturing
  explicit `issue:`/`log:` requests and logging Ollama query failures to
  `logs/in-game-issues.log`.
* **Target File**: `tools/minecraft_npc_ollama.py`.

### 7. Talos Unresponsiveness & Direct Automation Triggers
* **Description**: Talos did not respond to `talos buff golem` or builder commands.
* **Status**: Resolved (2026-08-31). Updated chat filter to accept mentions of
  both `merlin` and `talos`, stripped bot prefixes before SQLite FTS5 BM25
  querying, added stopword filtering in `services/brain/talos_rules.py`, and
  integrated standalone Talos help manual.
* **Target File**: `tools/minecraft_npc_ollama.py` & `services/brain/talos_rules.py`.

### 8. Merlin Chat Memory Retention & Path Resilience
* **Description**: File path errors or permissions when initializing
  `npc_memories.json` on local/test runs.
* **Status**: Resolved (2026-08-31). Added path resolution fallback to local
  repository `tools/npc_memories.json` when `/opt/minecraft/tools/` is not writable.
* **Target File**: `tools/minecraft_npc_ollama.py`.

### 9. Help Intent Overlap Conflict
* **Description**: Generic `merlin help` intercepted specific requests like
  `merlin help the iron golem near me`.
* **Status**: Resolved (2026-08-31). Prioritized entity rescue and unsticking
  checks before the help spellbook, and filtered stopword collision in FTS.
* **Target File**: `tools/minecraft_npc_ollama.py`.

<!-- end of file: docs/minecraft_issues.md -->
