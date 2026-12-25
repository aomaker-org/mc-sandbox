#!/usr/bin/env python3
# Path: clouds-labs/tools/minecraft_telemetry_watcher.py
"""Minecraft Telemetry Watcher & Ambient RCON Event Service.

Connects to the OCI Minecraft node (mc-sandbox-vm / 10.99.0.1) over the
sovereign WireGuard mesh, tails game server logs, parses player events, applies
ACL role tagging, probes RCON metrics (TPS and player lists), and logs
structured events to Pane 4 and causal ledgers.
"""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import time

try:
    from tools.minecraft_acl import MinecraftACL
except ImportError:
    # Allow running directly from tools/ directory
    from minecraft_acl import MinecraftACL

LOG_DIR = Path(__file__).parent.parent / "logs" / "minecraft-telemetry"
PANE4_LOG_PATH = Path(__file__).parent.parent / "logs" / "pane4-context.jsonl"

MESH_SSH_TARGET = "oci-mesh"  # Mapped in ~/.ssh/config to 10.99.0.1 (WireGuard)
MESH_RCON_HOST = "10.99.0.1"
MESH_RCON_PORT = 25575
REMOTE_LOG_PATH = "/opt/minecraft/purpur/logs/latest.log"
REMOTE_PROP_PATH = "/opt/minecraft/purpur/server.properties"

# Regex patterns for server log parsing
RE_LOG_LINE = re.compile(
    r"^\[(?P<time>\d{2}:\d{2}:\d{2})\] \[(?P<thread>[^/]+)/(?P<level>[A-Z]+)\]: (?P<content>.*)$"
)
RE_PLAYER_CHAT = re.compile(r"^<(?P<player>[A-Za-z0-9_]{3,16})> (?P<message>.*)$")
RE_PLAYER_JOIN = re.compile(r"^(?P<player>[A-Za-z0-9_]{3,16}) joined the game$")
RE_PLAYER_LEAVE = re.compile(r"^(?P<player>[A-Za-z0-9_]{3,16}) left the game$")
RE_MC_COLOR = re.compile(r"§[0-9a-fk-or]")


def now_utc_iso() -> str:
    """Format current time as UTC ISO-8601 with fractional seconds."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def emit_telemetry_event(event_type: str, data: dict) -> None:
    """Record a timestamped event into Pane 4 buffer and causal telemetry ledger."""
    entry = {
        "ts": now_utc_iso(),
        "source": "minecraft-telemetry-watcher",
        "mesh_node": MESH_RCON_HOST,
        "event": event_type,
        "data": data,
    }
    line = json.dumps(entry) + "\n"

    # Pane 4 Context
    PANE4_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(PANE4_LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line)

    # Local Telemetry Log
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOG_DIR / "telemetry_stream.jsonl"
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(line)

    print(f"[{entry['ts']}] [{event_type}] {data}", flush=True)


def get_rcon_password() -> str:
    """Dynamically retrieve active RCON password from server.properties."""
    env_pw = os.environ.get("MINECRAFT_RCON_PASSWORD")
    if env_pw:
        return env_pw.strip()

    cmd = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=5",
        MESH_SSH_TARGET,
        f"grep -E '^rcon\\.password=' {REMOTE_PROP_PATH} | cut -d= -f2",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception as exc:
        print(f"[-] Failed to fetch RCON password via SSH: {exc}", file=sys.stderr)
    return ""


def execute_rcon_commands(
    password: str, commands: list[str], host: str = MESH_RCON_HOST, port: int = MESH_RCON_PORT
) -> dict[str, str]:
    """Execute raw RCON commands over the WireGuard mesh socket."""
    results = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(5)
    try:
        sock.connect((host, port))

        # Authenticate (Type 3: SERVERDATA_AUTH)
        req_id = 1
        auth_bytes = struct.pack("<iii", len(password) + 10, req_id, 3) + password.encode("utf-8") + b"\x00\x00"
        sock.sendall(auth_bytes)

        resp = sock.recv(4096)
        while len(resp) < 14 or struct.unpack("<iii", resp[:12])[2] != 2:
            if len(resp) >= 12 and struct.unpack("<iii", resp[:12])[1] == -1:
                raise PermissionError("RCON authentication failed (bad password)")
            more = sock.recv(4096)
            if not more:
                break
            resp += more

        for cmd in commands:
            req_id += 1
            cmd_bytes = struct.pack("<iii", len(cmd) + 10, req_id, 2) + cmd.encode("utf-8") + b"\x00\x00"
            sock.sendall(cmd_bytes)

            resp = sock.recv(4096)
            r_len, r_id, r_type = struct.unpack("<iii", resp[:12])
            raw_body = resp[12 : r_len + 4].decode("utf-8", errors="replace").rstrip("\x00")
            clean_body = RE_MC_COLOR.sub("", raw_body).strip()
            results[cmd] = clean_body

    finally:
        sock.close()
    return results


def probe_rcon() -> dict:
    """Execute a single telemetry probe over the mesh RCON interface."""
    password = get_rcon_password()
    if not password:
        err = "Unable to determine RCON password."
        print(f"[-] {err}", file=sys.stderr)
        return {"error": err}

    try:
        raw_res = execute_rcon_commands(password, ["tps", "list"])
        tps_raw = raw_res.get("tps", "")
        list_raw = raw_res.get("list", "")

        telemetry_data = {
            "tps_summary": tps_raw,
            "player_list_summary": list_raw,
        }
        emit_telemetry_event("rcon_probe", telemetry_data)
        return telemetry_data
    except Exception as exc:
        err = f"RCON probe error: {exc}"
        print(f"[-] {err}", file=sys.stderr)
        return {"error": err}


def parse_and_process_line(line: str, acl: MinecraftACL) -> None:
    """Parse a single Minecraft log line and dispatch telemetry events."""
    match = RE_LOG_LINE.match(line.strip())
    if not match:
        return

    content = match.group("content")
    level = match.group("level")

    # 1. Player Chat
    chat_match = RE_PLAYER_CHAT.match(content)
    if chat_match:
        player = chat_match.group("player")
        msg = chat_match.group("message")
        policy = acl.get_player_role(player)
        emit_telemetry_event(
            "player_chat",
            {
                "player": player,
                "role": policy.name,
                "message": msg,
                "can_trigger_llm": policy.can_trigger_llm,
            },
        )
        return

    # 2. Player Join
    join_match = RE_PLAYER_JOIN.match(content)
    if join_match:
        player = join_match.group("player")
        policy = acl.get_player_role(player)
        emit_telemetry_event(
            "player_join",
            {
                "player": player,
                "role": policy.name,
                "can_control_bot": policy.can_control_bot,
            },
        )
        return

    # 3. Player Leave
    leave_match = RE_PLAYER_LEAVE.match(content)
    if leave_match:
        player = leave_match.group("player")
        policy = acl.get_player_role(player)
        emit_telemetry_event(
            "player_leave",
            {"player": player, "role": policy.name},
        )
        return

    # 4. Warnings or Errors
    if level in ("WARN", "ERROR"):
        emit_telemetry_event(
            "server_alert",
            {"level": level, "content": content},
        )


def tail_remote_logs(acl: MinecraftACL, max_lines: int = 20) -> None:
    """Fetch and process recent log lines from mc-sandbox-vm over WireGuard."""
    cmd = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=10",
        MESH_SSH_TARGET,
        f"tail -n {max_lines} {REMOTE_LOG_PATH}",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            print(f"[-] SSH fetch failed: {res.stderr.strip()}", file=sys.stderr)
            return

        lines = res.stdout.splitlines()
        print(f"[*] Processed {len(lines)} log lines from {MESH_SSH_TARGET}.")
        for line in lines:
            parse_and_process_line(line, acl)
    except Exception as exc:
        print(f"[-] Telemetry tail error: {exc}", file=sys.stderr)


def main() -> None:
    """Entry point for the telemetry watcher."""
    parser = argparse.ArgumentParser(description="Minecraft WireGuard Telemetry Watcher")
    parser.add_argument(
        "--probe",
        action="store_true",
        help="Execute direct RCON telemetry probe over WireGuard and exit",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single tail pass and exit",
    )
    parser.add_argument(
        "--lines",
        type=int,
        default=25,
        help="Number of lines to tail per pass",
    )
    args = parser.parse_args()

    acl = MinecraftACL()
    print(f"[+] Initialized MinecraftACL (default: {acl.default_role})")

    if args.probe:
        print(f"[+] Probing RCON metrics on {MESH_RCON_HOST}:{MESH_RCON_PORT}...")
        metrics = probe_rcon()
        if "error" in metrics:
            sys.exit(1)
        print("\n" + "=" * 60)
        print(f"Server TPS   : {metrics.get('tps_summary')}")
        print(f"Player Count : {metrics.get('player_list_summary')}")
        print("=" * 60)
        return

    if args.once:
        tail_remote_logs(acl, max_lines=args.lines)
    else:
        print(f"[+] Starting telemetry polling on {MESH_SSH_TARGET}...")
        try:
            while True:
                tail_remote_logs(acl, max_lines=args.lines)
                time.sleep(10)
        except KeyboardInterrupt:
            print("\n[+] Telemetry watcher stopped.")


if __name__ == "__main__":
    main()

# end of file: clouds-labs/tools/minecraft_telemetry_watcher.py
