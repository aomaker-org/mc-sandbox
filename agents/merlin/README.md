# Path: ~/src/fekerr-dev/agents/mc/merlin/README.md
# Merlin: Sovereign Minecraft Server Guardian & Agent Specification
# Max Column: 80 Columns

# Merlin: Minecraft Server Guardian (`agents/mc/merlin`)

**Merlin** is an autonomous AI agent and server guardian designed to run on the
Oracle Cloud Infrastructure (OCI) Ampere instance (`mc-sandbox-vm`). It
continuously monitors Minecraft server telemetry, parses live game logs,
evaluates player trigger rules, and exposes full game control and status tools
via the **Model Context Protocol (MCP)** to client AI assistants (`agy`,
Copilot, Gemini).

---

## 🏛️ Architectural Overview

```
┌────────────────────────────────────────────────────────────────────────┐
│                        OCI Ampere Host (10.99.0.1)                     │
│                                                                        │
│   ┌─────────────────────┐             ┌────────────────────────────┐   │
│   │  PaperMC / Purpur   │             │   Merlin Guardian Daemon   │   │
│   │  Minecraft Server   │             │     (merlin_agent.py)      │   │
│   │                     │             │                            │   │
│   │ - logs/latest.log   │──Log Tail──>│ - Log compressor & parser  │   │
│   │ - RCON (127.0.0.1)  │<──Commands──│ - RCON polling loop        │   │
│   └─────────────────────┘             │ - merlin_state.json cache  │   │
│                                       └──────────────┬─────────────┘   │
└──────────────────────────────────────────────────────┼─────────────────┘
                                                       │ Stdio / Mesh SSE
                                                       ▼
┌────────────────────────────────────────────────────────────────────────┐
│                        FastMCP Server (merlin_mcp.py)                  │
│                                                                        │
│  - get_minecraft_status()       : Live TPS, RAM, player count          │
│  - get_minecraft_recent_events(): Parsed joins, deaths, chat timeline  │
│  - run_minecraft_command()      : Whitelisted RCON game commands       │
│  - send_wizard_broadcast()      : In-game formatted wizard messages    │
│  - get_merlin_state()           : Compressed token-efficient state     │
└────────────────────────────────────────────────────────────────────────┘
                               ▲
                               │ WireGuard Mesh (10.99.0.0/24)
                               ▼
┌────────────────────────────────────────────────────────────────────────┐
│                 Client AI Agent (agy on HSW / core12)                  │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 📁 Component Inventory

| File | Purpose |
| :--- | :--- |
| [`merlin_agent.py`](file:///home/fekerr/src/fekerr-dev/agents/mc/merlin/merlin_agent.py) | Daemon process running on OCI tailing logs, polling RCON, and writing `merlin_state.json`. |
| [`merlin_mcp.py`](file:///home/fekerr/src/fekerr-dev/agents/mc/merlin/merlin_mcp.py) | FastMCP server exposing tools to Antigravity CLI and fleet assistants. |
| [`merlin_rules.toml`](file:///home/fekerr/src/fekerr-dev/agents/mc/merlin/merlin_rules.toml) | Player permission configuration and conditional trigger definitions. |
| [`system_prompt.md`](file:///home/fekerr/src/fekerr-dev/agents/mc/merlin/system_prompt.md) | Merlin's persona, operational boundaries, and security directives. |
| [`merlin.service`](file:///home/fekerr/src/fekerr-dev/agents/mc/merlin/merlin.service) | Systemd unit file for persistent execution on OCI host. |
| [`mcp_config.json`](file:///home/fekerr/src/fekerr-dev/agents/mc/merlin/mcp_config.json) | Example MCP server registration for local or remote agy sessions. |

---

## 🛠️ Deployment on OCI (`mc-sandbox-vm`)

### 1. Transfer Agent Package to OCI
```bash
scp -r ~/src/fekerr-dev/agents/mc/merlin fekerr@10.99.0.1:/opt/merlin/
```

### 2. Install Dependencies & Initialize Environment
```bash
ssh oci-mesh "cd /opt/merlin && uv venv && uv pip install mcp tomli"
```

### 3. Install Systemd Service
```bash
ssh oci-mesh "sudo cp /opt/merlin/merlin.service /etc/systemd/system/ && \
              sudo systemctl daemon-reload && \
              sudo systemctl enable --now merlin.service"
```

### 4. Verify Daemon Health
```bash
ssh oci-mesh "systemctl status merlin.service && tail -n 20 /var/log/merlin.log"
```

<!-- end of file: ~/src/fekerr-dev/agents/mc/merlin/README.md -->
