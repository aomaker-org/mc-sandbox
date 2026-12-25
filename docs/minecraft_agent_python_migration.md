# Path: docs/minecraft_agent_python_migration.md
# Feasibility Study: Migrating Minecraft Minions to Native Python

This document evaluates the current Javascript-bridge architecture of the
Minecraft minion bots and explores the feasibility of migrating the codebase to
a pure Python client.

---

## 🏛️ Current JSPyBridge Architecture

Currently, the minions run via [tools/minecraft_agent.py](file:///home/fekerr/src/clouds-labs/tools/minecraft_agent.py). This is a Python script, but it uses `JSPyBridge` (the `javascript` package) to call Node.js packages:

```python
from javascript import require
mineflayer = require('mineflayer')
pathfinder = require('mineflayer-pathfinder')
```

### Advantages:
*   **Feature Completeness**: Leverages `mineflayer`'s robust physics, pathfinding, inventory management, and entity tracking.
*   **Version Compatibility**: Automatically handles modern Minecraft protocols (including 1.21+).

### Disadvantages:
*   **Performance Overhead**: Spawning a Node.js process alongside every Python process consumes additional memory and CPU on the OCI VM.
*   **Debugging Complexity**: Stack traces often cross the IPC bridge (showing Python exceptions wrapping Node.js JS/V8 stack traces).

---

## 🔍 Native Python Alternatives

We evaluated three potential pure-Python client libraries to replace the JS bridge:

### 1. Quarry
*   **Type**: Low-level protocol library.
*   **Pros**: Excellent performance, mature code, minimal dependencies.
*   **Cons**: Lack of high-level features. Implementing collision detection, pathfinding (A*), inventory management, and combat from scratch in Python would require a massive engineering effort.

### 2. SpockBot
*   **Type**: Event-driven bot framework.
*   **Pros**: Specifically designed for building in-game bots.
*   **Cons**: Deprecated. The project has not been maintained for several years and does not support modern Minecraft version protocols (1.21.11).

### 3. RikerBot / PyMinecraft
*   **Type**: Experimental bot framework.
*   **Pros**: Native implementation, higher performance.
*   **Cons**: Lacks stability, lacks a robust pathfinding plugin (like `mineflayer-pathfinder`), and has a small community.

---

## 💡 Migration Alternatives

If the goal is to remove Node/JS dependencies from Python code without sacrificing features, we have two primary architectural options:

### Option A: Lodestone Wrapper
*   **Concept**: Keep using Mineflayer but migrate the python code to use `Lodestone`, a higher-level Python library designed around Mineflayer.
*   **Feasibility**: Very high, but it still runs Node.js under the hood.

### Option B: Decoupled API Daemon (Python <-> Node.js)
*   **Concept**: 
    1. Rewrite the bot's raw connection in a simple, lightweight Node.js daemon that connects to Minecraft.
    2. Expose the bot controls (e.g., `moveTo`, `status`, `dig`) via a local HTTP/WebSocket endpoint inside the OCI VM.
    3. Write the minion logic in native Python, sending simple API commands to the Node.js runner.
*   **Feasibility**: High. This isolates the Node.js processes cleanly, reduces bridge serialization lag, and removes python-bridge V8 crash risks.

---

## 📋 Recommendations

1.  **Do Not Migrate to Pure Python**: Native Python libraries (like Quarry) require writing pathfinders and physics engines from scratch.
2.  **Adopt Option B (API Daemon) if Bridge Latency grows**: Decoupling the Python bot brains from the V8 javascript runner via standard WebSockets/JSON-RPC offers the cleanest separation of concerns and maximum stability.

<!-- end of file: docs/minecraft_agent_python_migration.md -->
