"""Merlin v0: stdlib-only server log parser, echo-loop guard, and sign-dropper.

Tracks Horizon / Velocity log lines, extracts `agy:` (`T agy:`) commands while
suppressing bot/system echo loops, builds copper-pole NSEW sign-drop commands,
and exposes a pluggable local model hook interface (no Ollama wrapper).
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Callable, Optional

# Minecraft standing sign rotation values for cardinal facing directions.
FACING_TO_ROTATION = {
    "S": 0,
    "W": 4,
    "N": 8,
    "E": 12,
}

# Prefixes treated as bot/system output to avoid Merlin echo loops.
IGNORED_SENDER_PREFIXES = ("[merlin]", "[agy]", "[server]", "[system]")

CHAT_LINE_RE = re.compile(
    r"^(?:\[(?P<ts>[^\]]+)\]\s*)?"
    r"(?:\[[^\]]+\]:\s*)?"
    r"(?:\[Not Secure\]\s+)?"
    r"<(?P<sender>[^>]+)>\s*(?P<message>.+)$"
)
AGY_PREFIX_RE = re.compile(r"^(?:T\s+)?agy:\s*(?P<cmd>.+)$", re.IGNORECASE)


@dataclass(frozen=True)
class ChatEvent:
    timestamp: str
    sender: str
    message: str
    agy_command: Optional[str] = None


def parse_chat_line(line: str) -> Optional[ChatEvent]:
    """Parse a Minecraft chat log line; return None if it is not chat."""
    m = CHAT_LINE_RE.match(line.strip())
    if not m:
        return None
    sender = m.group("sender").strip()
    message = m.group("message").strip()
    ts = (m.group("ts") or "").strip()

    agy_cmd: Optional[str] = None
    am = AGY_PREFIX_RE.match(message)
    if am:
        agy_cmd = am.group("cmd").strip()

    return ChatEvent(timestamp=ts, sender=sender, message=message, agy_command=agy_cmd)


class EchoLoopGuard:
    """Suppresses bot/system senders and duplicate messages within a TTL."""

    def __init__(self, ttl_seconds: float = 10.0) -> None:
        self.ttl_seconds = ttl_seconds
        self._seen: dict[tuple[str, str], float] = {}

    def allow(self, event: ChatEvent, now: Optional[float] = None) -> bool:
        ts = time.monotonic() if now is None else now
        sender_lc = event.sender.lower()
        msg_lc = event.message.lower()

        if any(sender_lc.startswith(p) for p in IGNORED_SENDER_PREFIXES):
            return False
        if any(msg_lc.startswith(p) for p in IGNORED_SENDER_PREFIXES):
            return False

        # Prune expired entries.
        cutoff = ts - self.ttl_seconds
        self._seen = {k: v for k, v in self._seen.items() if v >= cutoff}

        key = (sender_lc, msg_lc)
        if key in self._seen:
            return False
        self._seen[key] = ts
        return True


def _escape_snbt_text(text: str, max_len: int = 15) -> str:
    """Trim and JSON-escape a single sign line for safe SNBT embedding."""
    trimmed = text[:max_len]
    return json.dumps(trimmed)


def build_drop_sign_commands(
    x: int,
    y: int,
    z: int,
    lines: list[str],
    facing: str = "N",
    pole_block: str = "minecraft:lightning_rod",
    sign_block: str = "minecraft:oak_sign",
) -> list[str]:
    """Return dry-run /setblock commands for a copper pole topped by a sign.

    Places `pole_block` at (x, y, z) and `sign_block` at (x, y + 1, z) facing
    one of N, S, E, W with up to 4 lines of text.
    """
    direction = facing.upper()
    if direction not in FACING_TO_ROTATION:
        raise ValueError(f"facing must be one of {sorted(FACING_TO_ROTATION)}, got {facing!r}")

    rotation = FACING_TO_ROTATION[direction]
    padded = (list(lines) + ["", "", "", ""])[:4]
    msg_items = ",".join(_escape_snbt_text(ln) for ln in padded)

    pole_cmd = f"/setblock {x} {y} {z} {pole_block}"
    sign_cmd = (
        f"/setblock {x} {y + 1} {z} {sign_block}[rotation={rotation}]"
        f"{{front_text:{{messages:[{msg_items}]}}}}"
    )
    return [pole_cmd, sign_cmd]


# Pluggable local model hook: takes a structured event dict and returns an
# optional response string. No Ollama wrapper dependency.
ModelHook = Callable[[dict], Optional[str]]


def process_log_line(
    line: str,
    guard: EchoLoopGuard,
    model_hook: Optional[ModelHook] = None,
    server: Optional[str] = None,
) -> Optional[dict]:
    """Process one log line; return an action dict when triggered, else None."""
    event = parse_chat_line(line)
    if event is None or event.agy_command is None:
        return None
    if not guard.allow(event):
        return None

    payload = {
        "timestamp": event.timestamp,
        "sender": event.sender,
        "command": event.agy_command,
    }
    if server:
        payload["server"] = server
    if model_hook is not None:
        reply = model_hook(payload)
        if reply is not None:
            payload["reply"] = reply
    return payload


def dispatch_agy_command(event: dict) -> dict:
    """Fast, zero-token dispatcher for parsed `T agy:` events.

    Handles trivial built-ins locally and flags everything else as
    `needs_agent` so downstream local-SLM or AGY workers can pick it up.
    """
    cmd = (event.get("command") or "").strip()
    cmd_lc = cmd.lower()
    if cmd_lc == "ping":
        return {"route": "local", "reply": "[Merlin] pong"}
    if cmd_lc == "help":
        return {
            "route": "local",
            "reply": "[Merlin] T agy: ping | help | status | <anything else -> agent>",
        }
    if cmd_lc == "status":
        return {"route": "local", "reply": "[Merlin] watcher online"}
    return {"route": "needs_agent", "reply": None}


def main(argv: Optional[list[str]] = None) -> int:
    """CLI emitting actionable `T agy:` events as JSONL."""
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Merlin T agy: chat event extractor")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--stdin", action="store_true", help="Read log lines from stdin")
    src.add_argument("--file", help="Read log lines from a file path")
    parser.add_argument("--ttl", type=float, default=10.0, help="Echo-loop dedupe TTL (seconds)")
    parser.add_argument("--server", default=None, help="Server name tag to include in emitted JSONL events")
    args = parser.parse_args(argv)

    guard = EchoLoopGuard(ttl_seconds=args.ttl)
    if args.stdin:
        lines = sys.stdin
        for line in lines:
            event = process_log_line(line, guard, server=args.server)
            if event is not None:
                print(json.dumps(event), flush=True)
    else:
        with open(args.file, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                event = process_log_line(line, guard, server=args.server)
                if event is not None:
                    print(json.dumps(event), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
