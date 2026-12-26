#!/usr/bin/env python3
# ==============================================================================
# Path:        ~/src/fekerr-dev/agents/mc/merlin/merlin_agent.py
# Purpose:     Autonomous background guardian daemon for Minecraft server on OCI
# Target OS:   Ubuntu 24.04 (OCI ARM64 / mc-sandbox-vm)
# Max Column:  120 Columns
# ==============================================================================

import json
import os
import re
import socket
import struct
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import tomllib  # Python 3.11+
except ImportError:
    try:
        import tomli as tomllib  # Fallback
    except ImportError:
        tomllib = None  # Handled gracefully with fallback parser

CONFIG_PATH = Path(os.environ.get("MERLIN_CONFIG", Path(__file__).parent / "merlin_rules.toml"))
DEFAULT_STATE_FILE = Path(os.environ.get("MERLIN_STATE_PATH", Path(__file__).parent / "merlin_state.json"))
DEFAULT_LOG_PATH = Path(os.environ.get("MC_LOG_PATH", "/opt/minecraft/logs/latest.log"))


class SimpleRCON:
    """Lightweight pure-python RCON protocol client."""

    def __init__(self, host: str = "127.0.0.1", port: int = 25575, password: str = ""):
        self.host = host
        self.port = port
        self.password = password
        self.sock: Optional[socket.socket] = None

    def connect(self, timeout: float = 2.0) -> bool:
        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.settimeout(timeout)
            self.sock.connect((self.host, self.port))
            if self.password:
                self._send_pkt(3, self.password)
                resp_type, _ = self._read_pkt()
                return resp_type != -1
            return True
        except Exception as e:
            sys.stderr.write(f"[{datetime.now().isoformat()}] [WARN] RCON connect error: {e}\n")
            self.sock = None
            return False

    def command(self, cmd: str) -> str:
        if not self.sock and not self.connect():
            return "RCON_DISCONNECTED"
        try:
            self._send_pkt(2, cmd)
            _, body = self._read_pkt()
            return body
        except Exception as e:
            sys.stderr.write(f"[{datetime.now().isoformat()}] [WARN] RCON cmd '{cmd}' error: {e}\n")
            self.disconnect()
            return "RCON_ERROR"

    def disconnect(self) -> None:
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None

    def _send_pkt(self, p_type: int, payload: str) -> None:
        req_id = 0x42
        data = payload.encode("utf-8") + b"\x00\x00"
        length = 4 + 4 + len(data)
        pkt = struct.pack("<iii", length, req_id, p_type) + data
        if self.sock:
            self.sock.sendall(pkt)

    def _read_pkt(self) -> Tuple[int, str]:
        if not self.sock:
            return -1, ""
        raw_len = self.sock.recv(4)
        if len(raw_len) < 4:
            return -1, ""
        length = struct.unpack("<i", raw_len)[0]
        payload = b""
        while len(payload) < length:
            chunk = self.sock.recv(min(4096, length - len(payload)))
            if not chunk:
                break
            payload += chunk
        if len(payload) < 8:
            return -1, ""
        _, p_type = struct.unpack("<ii", payload[:8])
        body = payload[8:-2].decode("utf-8", errors="replace")
        return p_type, body


class MerlinGuardian:
    """The Merlin autonomous guardian agent."""

    def __init__(self, config_file: Path = CONFIG_PATH):
        self.config_file = config_file
        self.rules: Dict[str, Any] = self._load_rules()
        self.rcon_host = self.rules.get("server", {}).get("rcon_host", "127.0.0.1")
        self.rcon_port = self.rules.get("server", {}).get("rcon_port", 25575)
        self.rcon_pwd = os.environ.get("RCON_PASSWORD", "")
        self.rcon = SimpleRCON(self.rcon_host, self.rcon_port, self.rcon_pwd)
        self.log_path = Path(self.rules.get("server", {}).get("log_path", DEFAULT_LOG_PATH))
        self.state_file = Path(self.rules.get("server", {}).get("state_output", DEFAULT_STATE_FILE))
        self.state: Dict[str, Any] = {
            "agent": "merlin",
            "version": "1.0.0",
            "node": "oci-ampere-01",
            "server_online": False,
            "tps": 20.0,
            "players_online": [],
            "player_count": 0,
            "recent_events": [],
            "last_log_offset": 0,
            "last_updated_utc": None,
        }

    def _load_rules(self) -> Dict[str, Any]:
        if not self.config_file.exists():
            return {}
        try:
            if tomllib:
                with open(self.config_file, "rb") as f:
                    return tomllib.load(f)
        except Exception as e:
            sys.stderr.write(f"[{datetime.now().isoformat()}] [ERROR] Failed to load rules: {e}\n")
        return {}

    def poll_server_metrics(self) -> None:
        """Query server status, player list, and tick rate."""
        list_resp = self.rcon.command("list")
        if "RCON_" not in list_resp:
            self.state["server_online"] = True
            # Parse player count: 'There are X of Y players online: name1, name2'
            players = []
            m = re.search(r"online:\s*(.*)", list_resp, re.IGNORECASE)
            if m and m.group(1).strip():
                players = [p.strip() for p in m.group(1).split(",") if p.strip()]
            self.state["players_online"] = players
            self.state["player_count"] = len(players)
        else:
            self.state["server_online"] = False
            self.state["players_online"] = []
            self.state["player_count"] = 0

        tps_resp = self.rcon.command("tps")
        if "TPS from last 1m" in tps_resp or "tps" in tps_resp.lower():
            m = re.search(r"(\d+\.\d+)", tps_resp)
            if m:
                self.state["tps"] = float(m.group(1))

    def tail_and_parse_logs(self) -> List[str]:
        """Tails the Minecraft log file incrementally and returns newly discovered events."""
        if not self.log_path.exists():
            return []

        events: List[str] = []
        try:
            with open(self.log_path, "r", encoding="utf-8", errors="replace") as f:
                offset = self.state.get("last_log_offset", 0)
                file_size = os.path.getsize(self.log_path)
                if file_size < offset:
                    offset = 0  # Log rotated
                f.seek(offset)
                lines = f.readlines()
                self.state["last_log_offset"] = f.tell()

            for line in lines:
                event = self._parse_log_line(line.strip())
                if event:
                    events.append(event)
        except Exception as e:
            sys.stderr.write(f"[{datetime.now().isoformat()}] [ERROR] Log tail error: {e}\n")

        return events

    def _parse_log_line(self, line: str) -> Optional[str]:
        """Normalize significant Minecraft log lines into clean timeline events."""
        # Player join
        m_join = re.search(r"\[.*INFO\]: (\w+) joined the game", line)
        if m_join:
            player = m_join.group(1)
            self._handle_join_trigger(player)
            return f"JOIN: {player}"

        # Player quit
        m_quit = re.search(r"\[.*INFO\]: (\w+) left the game", line)
        if m_quit:
            return f"LEAVE: {m_quit.group(1)}"

        # Player death
        if re.search(r"\[.*INFO\]: (\w+) (was slain|fell|drowned|blew up|burned|hit the ground)", line):
            m_death = re.search(r"\[.*INFO\]: (.*)", line)
            if m_death:
                return f"DEATH: {m_death.group(1)}"

        # Chat message
        m_chat = re.search(r"\[.*INFO\]: <(\w+)> (.*)", line)
        if m_chat:
            return f"CHAT: <{m_chat.group(1)}> {m_chat.group(2)}"

        return None

    def _handle_join_trigger(self, player: str) -> None:
        """Trigger wizard greetings based on player permissions."""
        player_cfg = self.rules.get("players", {}).get(player, {})
        if player_cfg.get("allowed", False):
            title = player_cfg.get("title", "Honored Traveler")
            msg = f"[§5Merlin§r] Welcome back, {title} §b{player}§r!"
            self.rcon.command(f"say {msg}")

    def update_state_file(self, new_events: List[str]) -> None:
        """Persist state cache to disk for FastMCP and LLM consumption."""
        self.state["last_updated_utc"] = datetime.now(timezone.utc).isoformat()
        if new_events:
            combined = self.state["recent_events"] + new_events
            self.state["recent_events"] = combined[-50:]  # Keep latest 50 events

        try:
            if not self.state_file.parent.exists():
                self.state_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump(self.state, f, indent=2)
        except (PermissionError, OSError) as e:
            fallback = Path(__file__).parent / "merlin_state.json"
            sys.stderr.write(f"[{datetime.now().isoformat()}] [WARN] State write to {self.state_file} failed ({e}), using {fallback}\n")
            with open(fallback, "w", encoding="utf-8") as f:
                json.dump(self.state, f, indent=2)
            self.state_file = fallback

    def run_cycle(self) -> None:
        """Execute one complete monitoring loop."""
        self.poll_server_metrics()
        new_events = self.tail_and_parse_logs()
        self.update_state_file(new_events)


if __name__ == "__main__":
    guardian = MerlinGuardian()
    sys.stdout.write(f"[{datetime.now().isoformat()}] [INIT] Merlin Guardian Agent online on OCI.\n")
    sys.stdout.flush()
    try:
        while True:
            guardian.run_cycle()
            time.sleep(guardian.rules.get("server", {}).get("poll_interval_seconds", 5))
    except KeyboardInterrupt:
        sys.stdout.write(f"\n[{datetime.now().isoformat()}] [SHUTDOWN] Merlin Guardian stopping.\n")
        guardian.rcon.disconnect()

# end of file: ~/src/fekerr-dev/agents/mc/merlin/merlin_agent.py
