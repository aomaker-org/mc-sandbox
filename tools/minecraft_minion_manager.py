# Path: clouds-labs/tools/minecraft_minion_manager.py
# Server-side daemon to dynamically spawn/manage player minion bots on OCI

import os
import re
import sys
import time
import signal
import subprocess

LOG_FILE_PATH = "/opt/minecraft/purpur/logs/latest.log"
MINION_SCRIPT = "/opt/minecraft/tools/minecraft_agent.py"

# Regex patterns for joins and leaves
JOIN_PATTERN = re.compile(r"\[Server thread/INFO\]:\s*(\w+)\s*joined the game")
LEAVE_PATTERN = re.compile(r"\[Server thread/INFO\]:\s*(\w+)\s*left the game")

# Track active subprocesses: {player_name: subprocess.Popen}
active_minions = {}

def send_rcon_command(command):
    """Executes a command via Purpur's RCON console."""
    rcon_cmd = [
        "sudo", "docker", "compose", "-f", "/opt/minecraft/compose.yaml",
        "exec", "-T", "purpur", "rcon-cli", command
    ]
    try:
        subprocess.run(rcon_cmd, capture_output=True, text=True, check=True)
    except subprocess.CalledProcessError as e:
        print(f"[-] RCON Execution Error: {e.stderr.strip()}", file=sys.stderr)

def get_rcon_output(command):
    """Executes a command via RCON and returns the stdout."""
    rcon_cmd = [
        "sudo", "docker", "compose", "-f", "/opt/minecraft/compose.yaml",
        "exec", "-T", "purpur", "rcon-cli", command
    ]
    try:
        proc = subprocess.run(rcon_cmd, capture_output=True, text=True, check=True)
        return proc.stdout.strip()
    except subprocess.CalledProcessError as e:
        print(f"[-] RCON Execution Error: {e.stderr.strip()}", file=sys.stderr)
        return ""

def is_whitelist_enabled():
    """Checks if whitelist is enabled in server.properties."""
    properties_path = "/opt/minecraft/purpur/server.properties"
    if os.path.exists(properties_path):
        try:
            with open(properties_path, "r") as f:
                for line in f:
                    if line.strip().startswith("white-list="):
                        return "true" in line.lower()
        except Exception as e:
            print(f"[-] Error reading server.properties: {str(e)}", file=sys.stderr)
    return False

def spawn_minion(player_name):
    """Whitelists and spawns a dedicated minion bot for a player."""
    if player_name in active_minions:
        print(f"[!] Minion for {player_name} is already active.")
        return

    minion_name = f"Minion_{player_name}"
    print(f"[*] Spawning {minion_name} for player {player_name}...")

    # Check if whitelist is currently enabled in configuration
    whitelist_was_enabled = is_whitelist_enabled()

    if whitelist_was_enabled:
        # Temporarily disable whitelist so the bot can connect without a pre-cached profile
        send_rcon_command("whitelist off")
    
    # Wait 5 seconds to bypass Velocity proxy's connection-throttle limit for the same IP
    time.sleep(5.0)

    # 2. Spawn the minion process using system Node modules on OCI
    cmd = [
        sys.executable, "-u", MINION_SCRIPT,
        "--username", minion_name,
        "--host", "localhost",
        "--port", "25565"
    ]
    log_file_path = f"/opt/minecraft/tools/minion_{player_name}.log"
    print(f"[*] Logging {minion_name} output to {log_file_path}")
    try:
        with open(log_file_path, "a", encoding="utf-8") as log_file:
            proc = subprocess.Popen(
                cmd,
                stdout=log_file,
                stderr=log_file,
                preexec_fn=os.setpgrp # Decouple process group
            )
        active_minions[player_name] = proc
        print(f"[+] Successfully spawned {minion_name} (PID: {proc.pid})")
        
        # Re-enable whitelist after bot completes login and registers its profile
        def re_enable_whitelist():
            time.sleep(10.0)
            send_rcon_command(f"whitelist add {minion_name}")
            if whitelist_was_enabled:
                send_rcon_command("whitelist on")
                print(f"[+] Re-enabled whitelist and added {minion_name}")
            else:
                print(f"[+] Added {minion_name} to whitelist roster (whitelist is currently off).")

        import threading
        threading.Thread(target=re_enable_whitelist, daemon=True).start()
    except Exception as e:
        print(f"[-] Failed to spawn minion: {str(e)}", file=sys.stderr)
        if whitelist_was_enabled:
            send_rcon_command("whitelist on")

def kill_minion(player_name):
    """Terminates and un-whitelists the player's minion bot."""
    if player_name not in active_minions:
        return

    minion_name = f"Minion_{player_name}"
    print(f"[*] Stopping minion {minion_name}...")

    proc = active_minions[player_name]
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
    except Exception as e:
        print(f"[-] Error terminating minion process: {str(e)}", file=sys.stderr)

    # Remove from whitelist
    send_rcon_command(f"whitelist remove {minion_name}")
    active_minions.pop(player_name, None)
    print(f"[+] Minion {minion_name} stopped and un-whitelisted.")

def trigger_session_sync(wait=False):
    """Invokes sync_session_logs.py asynchronously in a non-blocking subprocess."""
    sync_script = "/opt/minecraft/tools/sync_session_logs.py"
    if not os.path.exists(sync_script):
        sync_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sync_session_logs.py")
    cmd = [sys.executable, sync_script, "--quiet"]
    print(f"[*] Triggering session sync: {' '.join(cmd)}")
    try:
        if wait:
            subprocess.run(cmd, capture_output=True, text=True, timeout=30.0)
        else:
            import threading
            def run_subprocess():
                try:
                    subprocess.run(cmd, capture_output=True, text=True, timeout=30.0)
                except Exception as e:
                    print(f"[-] Background session sync failed: {e}", file=sys.stderr)
            threading.Thread(target=run_subprocess, daemon=True).start()
    except Exception as e:
        print(f"[-] Failed to launch session sync: {e}", file=sys.stderr)

def monitor_logs():
    """Tails latest.log, handling rotation and join/leave events."""
    if not os.path.exists(LOG_FILE_PATH):
        print(f"[-] Log file not found at: {LOG_FILE_PATH}")
        sys.exit(1)

    print(f"[*] Starting Minion Manager. Monitoring {LOG_FILE_PATH}...")

    # Spawn minions for already online players on startup
    try:
        list_output = get_rcon_output("list")
        if "online:" in list_output:
            players_part = list_output.split("online:", 1)[1]
            players = [p.strip() for p in players_part.split(",")]
            for player in players:
                if not player.strip():
                    continue
                parts = player.split()
                if not parts:
                    continue
                clean_player = parts[-1] # strip formatting/prefixes
                if (
                    clean_player
                    and not clean_player.startswith("Minion")
                    and clean_player not in ("Merlin", "agy", "Agy")
                ):
                    print(f"[*] Found online player on startup: {clean_player}")
                    spawn_minion(clean_player)
    except Exception as e:
        print(f"[-] Failed to check online players on startup: {e}")

    f = open(LOG_FILE_PATH, "r", encoding="utf-8", errors="ignore")
    f.seek(0, os.SEEK_END)
    last_inode = os.stat(LOG_FILE_PATH).st_ino

    while True:
        # Check for log rotation
        if os.path.exists(LOG_FILE_PATH):
            try:
                current_stat = os.stat(LOG_FILE_PATH)
                if current_stat.st_ino != last_inode or current_stat.st_size < f.tell():
                    print("[*] Log rotation detected. Reopening latest.log...")
                    f.close()
                    f = open(LOG_FILE_PATH, "r", encoding="utf-8", errors="ignore")
                    last_inode = current_stat.st_ino
            except Exception as e:
                print(f"[*] Accessing log file failed: {str(e)}")
                time.sleep(1)
                continue

        line = f.readline()
        if not line:
            time.sleep(0.5)
            continue

        # Process join match
        join_match = JOIN_PATTERN.search(line)
        if join_match:
            player_name = join_match.group(1).strip()
            # Ignore bot joins
            if player_name.startswith("Minion") or player_name == "Merlin":
                continue
            spawn_minion(player_name)

        # Process leave match
        leave_match = LEAVE_PATTERN.search(line)
        if leave_match:
            player_name = leave_match.group(1).strip()
            if player_name.startswith("Minion") or player_name == "Merlin":
                continue
            kill_minion(player_name)
            if not active_minions:
                trigger_session_sync(wait=False)

if __name__ == "__main__":
    def sigterm_handler(signum, frame):
        print("\n[*] SIGTERM received. Shutting down Minion Manager gracefully...")
        for player in list(active_minions.keys()):
            kill_minion(player)
        trigger_session_sync(wait=True)
        sys.exit(0)

    signal.signal(signal.SIGTERM, sigterm_handler)

    try:
        monitor_logs()
    except KeyboardInterrupt:
        print("\n[*] KeyboardInterrupt received. Shutting down Minion Manager.")
        # Terminate any running minions
        for player in list(active_minions.keys()):
            kill_minion(player)
        trigger_session_sync(wait=True)
        sys.exit(0)
