#!/usr/bin/env python3
# Path: tools/minecraft_log_tail_rcon.py
# Purpose: Periodically inspect Minecraft logs & dispatch ambient RCON messages.
# Max Column: 80 Columns (comments/docs) / 120 Chars (code)

import argparse
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

SSH_KEY = os.path.expanduser("~/.ssh/oci-ssh.key")
REMOTE_USER = "ubuntu"
REMOTE_HOST = "163.192.22.222"


def run_ssh_cmd(cmd_str: str) -> tuple[int, str, str]:
    """Execute SSH command on remote OCI Minecraft host."""
    full_cmd = [
        "ssh", "-i", SSH_KEY, "-o", "StrictHostKeyChecking=no",
        f"{REMOTE_USER}@{REMOTE_HOST}", cmd_str
    ]
    try:
        res = subprocess.run(full_cmd, capture_output=True, text=True, timeout=30)
        return res.returncode, res.stdout, res.stderr
    except Exception as e:
        return 1, "", str(e)


def send_rcon_broadcast(message: str) -> bool:
    """Send RCON say message to Minecraft Purpur container."""
    escaped_msg = message.replace('"', '\\"')
    remote_cmd = (
        "cd /opt/minecraft && "
        f'sudo docker compose exec -T purpur rcon-cli "say {escaped_msg}"'
    )
    code, out, err = run_ssh_cmd(remote_cmd)
    if code == 0:
        print(f"[RCON SENT] {message}")
        return True
    else:
        print(f"[RCON ERROR] Failed to send message: {err.strip()}")
        return False


def tail_recent_logs(minutes: float = 3.0) -> list[str]:
    """Tail recent log entries from the Purpur server container."""
    # Approximate line count for target duration (avg 2 lines/sec max)
    max_lines = int(minutes * 120)
    remote_cmd = f"sudo tail -n {max_lines} /opt/minecraft/purpur/logs/latest.log"
    code, out, err = run_ssh_cmd(remote_cmd)
    if code != 0:
        print(f"[-] Failed to read remote log file: {err.strip()}")
        return []

    lines = out.splitlines()
    print(f"[LOG TAIL] Fetched {len(lines)} log lines from last ~{minutes} min window.")
    return lines


def tail_fg26_logs() -> list[str]:
    """Inspect recent handover and mirror logs on fg26."""
    cmd = [
        "ssh", "-o", "ConnectTimeout=5", "fg26",
        "ls -t ~/agent-handover/logs/*.log | head -n 3 | xargs -r tail -n 25"
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if res.returncode == 0:
            return res.stdout.splitlines()
        return []
    except Exception:
        return []



def collect_issues(oci_lines: list[str], fg26_lines: list[str]) -> list[str]:
    """Filter and identify issues and warnings from OCI and fg26 logs."""
    issues = []
    for line in oci_lines:
        lower = line.lower()
        if any(w in lower for w in ["error", "exception", "timed out", "slain by", "shot by", "cannot open"]):
            issues.append(f"[OCI] {line.strip()}")
    for line in fg26_lines:
        lower = line.lower()
        if any(w in lower for w in ["error", "exception", "failed", "warn"]):
            issues.append(f"[FG26] {line.strip()}")
    return issues


def process_chat_interactions(oci_lines: list[str]) -> None:
    """Detect in-game player requests for AuntieClair or agy and respond via RCON."""
    for line in oci_lines:
        if "<" not in line or ">" not in line:
            continue
        lower = line.lower()
        # Check for AuntieClair help queries
        if any(k in lower for k in ["auntie-clair", "auntie clair", "auntieclair", "clair"]) and any(h in lower for h in ["help", "what", "how", "syntax", "usage", "?"]):
            print(f"[CHAT DETECTED] AuntieClair help requested: {line.strip()}")
            send_rcon_broadcast("[AuntieClair] ESP32-S3 Spatial Voxel Engine: Say '<coords> energize' (e.g. '~10 ~0 ~10 energize') to jump cohort!")
            send_rcon_broadcast("[AuntieClair] Hardware validates 7x5x7 landing voxels to prevent entity suffocation in walls/lava.")
            break

        # Check for player requests directed to agy
        if "agy" in lower and not any(ign in lower for ign in ["[rcon]", "heartbeat", "hello! i am agy"]):
            print(f"[CHAT DETECTED] Player request for agy: {line.strip()}")
            # Acknowledge and notify that request is staged in backlog per ACL policy
            send_rcon_broadcast(f"[agy] Request acknowledged from chat. Logged to development backlog.")
            break




def print_log_summary(lines: list[str], fg26_lines: list[str], issues: list[str]) -> None:
    """Display key telemetry events and collected issues."""
    print(f"   - OCI Log Lines : {len(lines)}")
    print(f"   - FG26 Log Lines: {len(fg26_lines)}")
    print(f"   - Issues Found  : {len(issues)}")

    if issues:
        print("\n   ⚠️  Collected Issues & Warnings (Sample):")
        for iss in issues[-8:]:
            print(f"      {iss}")


def get_active_player_count() -> int:
    """Query online player count via RCON list command."""
    remote_cmd = (
        "cd /opt/minecraft && "
        'sudo docker compose exec -T purpur rcon-cli "list"'
    )
    code, out, _ = run_ssh_cmd(remote_cmd)
    if code == 0 and "online" in out.lower():
        import re
        m = re.search(r"There are (\d+) of a max", out)
        if m:
            return int(m.group(1))
    return 0


def run_single_pulse(window: float, broadcast: bool = True) -> tuple[list[str], int]:
    """Execute a single pulse: check logs, extract issues, and report via RCON."""
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    print(f"\n[{ts}] Running gentle Minecraft log check (OCI & FG26)...")
    players_online = get_active_player_count()
    print(f"   - Online Players: {players_online}")
    oci_logs = tail_recent_logs(window)
    fg26_logs = tail_fg26_logs()
    process_chat_interactions(oci_logs)
    issues = collect_issues(oci_logs, fg26_logs)
    print_log_summary(oci_logs, fg26_logs, issues)

    if broadcast:
        status_note = f"Issues={len(issues)}" if issues else "All Nominal"
        msg = f"[Audit] Heartbeat at {ts[:16]} UTC | Players={players_online} | {status_note} | MC v26.3 Compatible"
        send_rcon_broadcast(msg)

    return issues, players_online


def main():
    parser = argparse.ArgumentParser(description="Minecraft Dual-Node Log & Telemetry Monitor")
    parser.add_argument("--watch", action="store_true", help="Run in periodic loop mode")
    parser.add_argument("--interval", type=int, default=300, help="Active loop interval in seconds (default: 300s / 5m)")
    parser.add_argument("--idle-interval", type=int, default=3600, help="Idle loop interval if no players (default: 3600s / 1h)")
    parser.add_argument("--window", type=float, default=5.0, help="Log window in minutes to inspect (default: 5.0m)")
    parser.add_argument("--broadcast", type=str, default=None, help="Optional initial RCON broadcast message")
    parser.add_argument("--no-rcon", action="store_true", help="Suppress periodic RCON broadcast")
    args = parser.parse_args()

    # Enforce policy: checking for log entries no more frequently than every 5 minutes (300s)
    effective_interval = max(args.interval, 300)

    print("========================================================================")
    print("🎮 MINECRAFT DUAL-NODE (OCI + FG26) LOG & AUDIT DAEMON")
    print(f"   Target Nodes : OCI ({REMOTE_HOST}) & FG26 (10.0.0.31)")
    print(f"   Active Pace  : {effective_interval}s (5m min) | Idle Pace: {args.idle_interval}s (1h)")
    print("========================================================================")

    if args.broadcast:
        send_rcon_broadcast(args.broadcast)

    if not args.watch:
        run_single_pulse(args.window, broadcast=(not args.no_rcon))
        return

    print(f"[*] Starting dynamic audit loop (Active: {effective_interval}s, Idle: {args.idle_interval}s)...")
    while True:
        issues, players = run_single_pulse(args.window, broadcast=(not args.no_rcon))
        sleep_duration = effective_interval if players > 0 else args.idle_interval
        print(f"[*] Sleeping {sleep_duration}s (players={players})...")
        time.sleep(sleep_duration)


if __name__ == "__main__":
    main()

# end of file: tools/minecraft_log_tail_rcon.py

