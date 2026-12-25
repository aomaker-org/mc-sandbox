# Path: clouds-labs/tools/manage_minecraft.py
# Python management CLI tool for OCI Minecraft docker stack

import os
import sys
import time
import argparse
import subprocess
from datetime import datetime

# Remote Target configuration
REMOTE_HOST = "163.192.22.222"
REMOTE_USER = "ubuntu"
SSH_KEY = os.path.expanduser("~/.ssh/oci-ssh.key")
DATE_STR = datetime.now().strftime("%y%m%d")
GDRIVE_DEST = f"gdrive:transfer/{DATE_STR}"
LOCAL_CONFIG = os.path.expanduser("~/.config/rclone/rclone.conf")
REMOTE_CONFIG = "/dev/shm/rclone.conf.tmp"

# Workspace log paths
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
WORKSPACE_DIR = os.path.dirname(SCRIPT_DIR)
import tempfile

try:
    LOGS_DIR = os.path.join(WORKSPACE_DIR, "logs")
    os.makedirs(LOGS_DIR, exist_ok=True)
    TIMESTAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
    LOG_FILE_PATH = os.path.join(LOGS_DIR, f"manage_minecraft_{TIMESTAMP}.log")
    LOG_FILE = open(LOG_FILE_PATH, "a", encoding="utf-8")
except OSError:
    LOGS_DIR = tempfile.gettempdir()
    TIMESTAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
    LOG_FILE_PATH = os.path.join(LOGS_DIR, f"manage_minecraft_{TIMESTAMP}.log")
    LOG_FILE = open(LOG_FILE_PATH, "a", encoding="utf-8")

# Quiet control variable
QUIET_MODE = False


def log(message, stream="STDOUT", force_console=False):
    """Logs timestamped messages to file and console."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    formatted = f"[{timestamp}] [{stream}] {message}\n"
    LOG_FILE.write(formatted)
    LOG_FILE.flush()
    if not QUIET_MODE or force_console or stream == "STDERR":
        console_stream = sys.stderr if stream == "STDERR" else sys.stdout
        console_stream.write(message + "\n")
        console_stream.flush()


def run_command(cmd, shell=False):
    """Executes local or remote commands, streaming output lines to log file."""
    log(f"Executing: {cmd if isinstance(cmd, str) else ' '.join(cmd)}", stream="DEBUG")
    try:
        proc = subprocess.Popen(
            cmd,
            shell=shell,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        while True:
            stdout_line = proc.stdout.readline()
            stderr_line = proc.stderr.readline()
            
            if not stdout_line and not stderr_line and proc.poll() is not None:
                break
            if stdout_line:
                log(stdout_line.strip(), stream="STDOUT")
            if stderr_line:
                log(stderr_line.strip(), stream="STDERR")
                
        rc = proc.wait()
        if rc != 0:
            log(f"Command failed with exit code {rc}", stream="STDERR")
            raise subprocess.CalledProcessError(rc, cmd)
    except Exception as e:
        log(f"Execution error details: {str(e)}", stream="STDERR")
        raise


def upload_rclone_config():
    """Uploads the local rclone configuration to remote RAM disk."""
    if not os.path.exists(LOCAL_CONFIG):
        log(f"ERROR: Local rclone config not found at {LOCAL_CONFIG}", stream="STDERR", force_console=True)
        sys.exit(1)
    log("Uploading local rclone configuration to remote RAM disk...", force_console=True)
    scp_cmd = [
        "scp", "-i", SSH_KEY, LOCAL_CONFIG,
        f"{REMOTE_USER}@{REMOTE_HOST}:{REMOTE_CONFIG}"
    ]
    run_command(scp_cmd)


def cleanup_rclone_config():
    """Cleans up the remote RAM disk configuration."""
    log("Cleaning up remote RAM disk rclone configuration...", force_console=True)
    cleanup_cmd = [
        "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
        f"rm -f {REMOTE_CONFIG}"
    ]
    try:
        run_command(cleanup_cmd)
    except Exception:
        log("Non-critical remote config cleanup failure.", stream="STDERR")


def cmd_up():
    """Starts the Minecraft containers on OCI VM."""
    log("Starting Minecraft Docker containers on OCI...", force_console=True)
    ssh_cmd = [
        "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
        "cd /opt/minecraft && sudo docker compose up -d"
    ]
    run_command(ssh_cmd)
    log("[+] Minecraft stack started.", force_console=True)


def get_command_output(cmd):
    """Executes a command and returns its stdout directly."""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
        return proc.stdout.strip()
    except subprocess.CalledProcessError as e:
        log(f"Command error: {e.stderr}", stream="STDERR")
        return ""


def cmd_down():
    """Stops the Minecraft containers on OCI VM, checking if players are online."""
    log("Checking if players are online before stopping server...", force_console=True)
    list_cmd = [
        "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
        "cd /opt/minecraft && sudo docker compose exec -T purpur rcon-cli list"
    ]
    list_output = get_command_output(list_cmd)
    
    # Check if there are active players online
    is_empty = "0 of a max" in list_output or "There are 0 players" in list_output or not list_output
    
    if not is_empty:
        log("Active players detected online! Initiating 60-second shutdown countdown...", force_console=True)
        
        # Initial warning
        broadcast_cmd = [
            "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
            "cd /opt/minecraft && sudo docker compose exec -T purpur rcon-cli \"tellraw @a [\\\"\\\",{\\\"text\\\":\\\"[Server] Shutdown initiated! Countdown: 60s. To abort, type \\\"},{\\\"text\\\":\\\"Merlin: pause shutdown\\\",\\\"color\\\":\\\"gold\\\"},{\\\"text\\\":\\\" in chat.\\\"}]\""
        ]
        subprocess.run(broadcast_cmd, capture_output=True)
        
        aborted = False
        # Count down from 60 to 0 in 10-second intervals
        for remaining in range(60, 0, -10):
            # Check if aborted in previous loop
            if aborted:
                break
                
            msg = f"tellraw @a [\"\",{{\"text\":\"[Server] Shutting down in {remaining} seconds! Type \"}},{{\"text\":\"Merlin: pause shutdown\",\"color\":\"gold\"}},{{\"text\":\" to abort.\"}}]"
            warn_cmd = [
                "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
                f"cd /opt/minecraft && sudo docker compose exec -T purpur rcon-cli \"{msg}\""
            ]
            subprocess.run(warn_cmd, capture_output=True)
            
            # Poll latest.log in 2-second sleep steps for a total of 10 seconds per outer iteration
            for _ in range(5):
                time.sleep(2)
                check_abort_cmd = [
                    "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
                    "tail -n 15 /opt/minecraft/purpur/logs/latest.log"
                ]
                recent_logs = get_command_output(check_abort_cmd)
                if "pause shutdown" in recent_logs.lower():
                    aborted = True
                    break
        
        if aborted:
            log("[+] Shutdown cancelled by player request.", force_console=True)
            abort_msg = "tellraw @a [\"\",{\"text\":\"[Server] Shutdown cancelled. Merlin has paused the spell!\",\"color\":\"green\"}]"
            abort_cmd = [
                "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
                f"cd /opt/minecraft && sudo docker compose exec -T purpur rcon-cli \"{abort_msg}\""
            ]
            subprocess.run(abort_cmd, capture_output=True)
            return

    # Proceed with normal shutdown
    log("Stopping Minecraft Docker containers on OCI...", force_console=True)
    # Save world cleanly first
    save_cmd = [
        "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
        "cd /opt/minecraft && sudo docker compose exec -T purpur rcon-cli save-all"
    ]
    subprocess.run(save_cmd, capture_output=True)
    time.sleep(2)
    
    ssh_cmd = [
        "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
        "cd /opt/minecraft && sudo docker compose down"
    ]
    run_command(ssh_cmd)
    log("[+] Minecraft stack stopped.", force_console=True)


def cmd_status():
    """Queries container and custom daemon status on OCI."""
    log("Fetching status for OCI Minecraft containers and resources...", force_console=True)
    ps_cmd = [
        "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
        "cd /opt/minecraft && sudo docker compose ps && echo '' && sudo docker compose stats --no-stream"
    ]
    run_command(ps_cmd)
    
    log("\nFetching status for custom OCI systemd daemons...", force_console=True)
    daemons_cmd = [
        "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
        "sudo systemctl status minecraft-npc --no-pager; echo ''; sudo systemctl status minecraft-minion-manager --no-pager"
    ]
    run_command(daemons_cmd)


def cmd_logs(service_name):
    """Tails logs for the Merlin NPC or Minion Manager systemd services."""
    log(f"Streaming logs for remote service: {service_name}...", force_console=True)
    ssh_cmd = [
        "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
        f"sudo journalctl -u {service_name} -n 50 -f"
    ]
    try:
        subprocess.run(ssh_cmd)
    except KeyboardInterrupt:
        print("")


def cmd_restart_daemons():
    """Restarts custom daemon services on the OCI VM."""
    log("Restarting custom Minecraft daemons via systemd...", force_console=True)
    ssh_cmd = [
        "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
        "sudo systemctl restart minecraft-npc minecraft-minion-manager"
    ]
    run_command(ssh_cmd)
    log("[+] Daemons restarted successfully.", force_console=True)


def cmd_sync_velocity():
    """Uploads local velocity.toml configuration and reloads Velocity proxy container."""
    local_conf = os.path.join(WORKSPACE_DIR, "docker", "minecraft", "velocity.toml")
    if not os.path.exists(local_conf):
        log(f"ERROR: velocity.toml not found at {local_conf}", stream="STDERR", force_console=True)
        return False

    log("Uploading velocity.toml to OCI /opt/minecraft/velocity/velocity.toml...", force_console=True)
    scp_cmd = [
        "scp", "-i", SSH_KEY, local_conf,
        f"{REMOTE_USER}@{REMOTE_HOST}:/tmp/velocity.toml"
    ]
    run_command(scp_cmd)

    remote_apply_cmd = [
        "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
        "sudo cp /tmp/velocity.toml /opt/minecraft/velocity/velocity.toml && "
        "sudo rm -f /tmp/velocity.toml && "
        "cd /opt/minecraft && sudo docker compose exec -T velocity velocity reload"
    ]
    run_command(remote_apply_cmd)
    log("[+] Velocity configuration synced and reloaded successfully.", force_console=True)
    return True



def cmd_backup(dry_run):
    """Executes a safe RCON-flushed backup of the Purpur data directory to Google Drive."""
    label = "Minecraft Server"
    tar_name = "minecraft-docker-backup.tar"
    remote_tar = f"/tmp/{tar_name}"
    
    log(f"Starting {label} backup...", force_console=True)
    
    if not dry_run:
        try:
            # Upload config for native rclone transfer
            upload_rclone_config()

            # 1. Turn off auto-saving and flush writes to disk
            log("Sending RCON save-off and save-all commands to Purpur...", force_console=True)
            rcon_freeze_cmd = [
                "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
                "cd /opt/minecraft && sudo docker compose exec -T purpur rcon-cli save-off && sudo docker compose exec -T purpur rcon-cli save-all"
            ]
            run_command(rcon_freeze_cmd)

            # 2. Create uncompressed tarball of purpur directory on host using sudo
            log(f"Creating uncompressed remote tarball at {remote_tar}...", force_console=True)
            tar_cmd = [
                "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
                f"sudo tar -cf {remote_tar} -C /opt/minecraft purpur"
            ]
            run_command(tar_cmd)

            # 3. Turn auto-saving back on
            log("Sending RCON save-on command to Purpur...", force_console=True)
            rcon_unfreeze_cmd = [
                "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
                "cd /opt/minecraft && sudo docker compose exec -T purpur rcon-cli save-on"
            ]
            run_command(rcon_unfreeze_cmd)

            # 4. Copy the tarball to GDrive natively using OCI rclone
            log(f"Copying tarball to Google Drive: {GDRIVE_DEST}/{tar_name}...", force_console=True)
            rclone_cmd = [
                "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
                f"rclone --config {REMOTE_CONFIG} copyto {remote_tar} {GDRIVE_DEST}/{tar_name} -v --drive-chunk-size 64M"
            ]
            run_command(rclone_cmd)

            log("[+] Backup upload complete.", force_console=True)

        finally:
            # 5. Local/Remote cleanup
            log("Cleaning up temporary archives...", force_console=True)
            cleanup_tar_cmd = [
                "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
                f"sudo rm -f {remote_tar}"
            ]
            try:
                run_command(cleanup_tar_cmd)
            except Exception:
                log("Non-critical remote tarball cleanup failure.", stream="STDERR")
            cleanup_rclone_config()
    else:
        log(f"[DRY-RUN] Would freeze writes: rcon-cli save-off && rcon-cli save-all", force_console=True)
        log(f"[DRY-RUN] Would create remote tarball: tar -cf {remote_tar} -C /opt/minecraft purpur", force_console=True)
        log(f"[DRY-RUN] Would unfreeze writes: rcon-cli save-on", force_console=True)
        log(f"[DRY-RUN] Would copy tarball to: {GDRIVE_DEST}/{tar_name}", force_console=True)
        log(f"[DRY-RUN] Would remove remote tarball: rm -f {remote_tar}", force_console=True)

    log(f"{label} backup completed.", force_console=True)


def cmd_schedule():
    """Prints suggested cron schedules to set up automation."""
    log("=============================================", force_console=True)
    log("       SUGGESTED MINECRAFT CRON RULES", force_console=True)
    log("=============================================", force_console=True)
    log("Add these lines to your crontab using 'crontab -e' to automate:", force_console=True)
    log("", force_console=True)
    log("# 1. Run live backup every midnight", force_console=True)
    log(f"0 0 * * * python3 {os.path.abspath(__file__)} backup --live --quiet", force_console=True)
    log("", force_console=True)
    log("# 2. Auto-stop server at 11 PM to save RAM/CPU", force_console=True)
    log(f"0 23 * * * python3 {os.path.abspath(__file__)} down --quiet", force_console=True)
    log("", force_console=True)
    log("# 3. Auto-start server at 8 AM", force_console=True)
    log(f"0 8 * * * python3 {os.path.abspath(__file__)} up --quiet", force_console=True)
    log("=============================================", force_console=True)


def update_local_properties(enable):
    """Updates the local server.properties mirror for white-list value."""
    path = os.path.join(WORKSPACE_DIR, "mirrors/oci/minecraft/server.properties")
    if os.path.exists(path):
        try:
            with open(path, "r") as f:
                lines = f.readlines()
            with open(path, "w") as f:
                for line in lines:
                    if line.startswith("white-list="):
                        f.write(f"white-list={'true' if enable else 'false'}\n")
                    else:
                        f.write(line)
            log(f"Updated local server.properties mirror to white-list={'true' if enable else 'false'}.", force_console=True)
        except Exception as e:
            log(f"Warning: Failed to update local server.properties mirror: {str(e)}", stream="STDERR", force_console=True)


def update_local_backup():
    """Fetches remote whitelist.json and updates the local backup copy."""
    remote_wl_cmd = [
        "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
        "sudo cat /opt/minecraft/purpur/whitelist.json"
    ]
    try:
        proc = subprocess.run(remote_wl_cmd, capture_output=True, text=True, check=True)
        import json
        wl_data = json.loads(proc.stdout)
        backup_path = os.path.join(WORKSPACE_DIR, "mirrors/oci/minecraft/whitelist_backup.json")
        with open(backup_path, "w") as f:
            json.dump(wl_data, f, indent=2)
        log(f"Updated local whitelist backup file: {backup_path}", force_console=True)
    except Exception as e:
        log(f"Failed to update local whitelist backup: {str(e)}", stream="STDERR", force_console=True)


def cmd_whitelist_on():
    """Turns the Minecraft whitelist on."""
    log("Enabling whitelist...", force_console=True)
    update_local_properties(True)
    remote_cmd = [
        "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
        "cd /opt/minecraft && sudo docker compose exec -T purpur rcon-cli whitelist on && sudo sed -i 's/white-list=false/white-list=true/g' /opt/minecraft/purpur/server.properties"
    ]
    run_command(remote_cmd)
    log("[+] Whitelist enabled.", force_console=True)


def cmd_whitelist_off():
    """Turns the Minecraft whitelist off."""
    log("Disabling whitelist...", force_console=True)
    update_local_properties(False)
    remote_cmd = [
        "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
        "cd /opt/minecraft && sudo docker compose exec -T purpur rcon-cli whitelist off && sudo sed -i 's/white-list=true/white-list=false/g' /opt/minecraft/purpur/server.properties"
    ]
    run_command(remote_cmd)
    log("[+] Whitelist disabled.", force_console=True)


def cmd_whitelist_add(player_name=None):
    """Adds a player to the whitelist, either directly or via an interactive menu."""
    if player_name:
        log(f"Adding player '{player_name}' to whitelist...", force_console=True)
        remote_cmd = [
            "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
            f"cd /opt/minecraft && sudo docker compose exec -T purpur rcon-cli \"whitelist add {player_name}\""
        ]
        run_command(remote_cmd)
        update_local_backup()
        return

    log("Scanning remote server logs for players...", force_console=True)
    remote_log_cmd = [
        "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
        "sudo zgrep -h \"UUID of player\" /opt/minecraft/purpur/logs/*.gz /opt/minecraft/purpur/logs/latest.log 2>>/opt/minecraft/purpur/logs/zgrep_err.log"
    ]
    
    import re
    try:
        proc = subprocess.run(remote_log_cmd, capture_output=True, text=True, check=True)
        log_lines = proc.stdout.splitlines()
    except subprocess.CalledProcessError as e:
        log(f"Failed to fetch remote logs: {e.stderr}", stream="STDERR", force_console=True)
        return

    detected_players = {}
    for line in log_lines:
        match = re.search(r"UUID of player (\S+) is (\S+)", line)
        if match:
            name, uuid = match.groups()
            detected_players[name] = uuid

    # Fetch current remote whitelist to check who is already whitelisted
    remote_wl_cmd = [
        "ssh", "-i", SSH_KEY, f"{REMOTE_USER}@{REMOTE_HOST}",
        "sudo cat /opt/minecraft/purpur/whitelist.json"
    ]
    import json
    current_whitelisted = set()
    try:
        proc = subprocess.run(remote_wl_cmd, capture_output=True, text=True, check=True)
        wl_data = json.loads(proc.stdout)
        for entry in wl_data:
            current_whitelisted.add(entry.get("name", "").lower())
    except Exception as e:
        log(f"Non-critical: could not load current whitelist json: {str(e)}", stream="DEBUG")

    candidates = []
    for name, uuid in detected_players.items():
        if name.lower() not in current_whitelisted:
            candidates.append((name, uuid))

    if not candidates:
        log("No new players detected in logs who are not already whitelisted.", force_console=True)
        return

    log("\nDetected players not currently whitelisted:", force_console=True)
    for idx, (name, uuid) in enumerate(candidates, start=1):
        print(f" {idx}) {name} (UUID: {uuid})")
    
    print("\nSelect a player to add to the whitelist, or press Enter/Ctrl+C to cancel.")
    try:
        choice = input("Enter number: ").strip()
        if not choice:
            return
        idx = int(choice) - 1
        if 0 <= idx < len(candidates):
            selected_name, selected_uuid = candidates[idx]
            cmd_whitelist_add(selected_name)
        else:
            print("Invalid selection.")
    except (ValueError, KeyboardInterrupt, EOFError):
        print("\nCancelled.")


def main():
    global QUIET_MODE
    
    parser = argparse.ArgumentParser(description="Minecraft Docker Management Tool for OCI VM.")
    parser.add_argument("action", choices=["up", "down", "status", "backup", "schedule", "logs", "restart-daemons", "sync-velocity", "whitelist-on", "whitelist-off", "whitelist-add"],
                        help="Action to perform on the Minecraft stack.")
    parser.add_argument("player", nargs="?", default=None,
                        help="Optional player name to add (only used with whitelist-add action).")
    parser.add_argument("-s", "--service", choices=["npc", "minions"], default="npc",
                        help="Service target for 'logs' command (defaults to npc).")
    parser.add_argument("-l", "--live", action="store_true", help="Execute backup live (defaults to dry-run).")
    parser.add_argument("-q", "--quiet", action="store_true", help="Suppress console outputs.")
    args = parser.parse_args()

    # Determine Quiet settings
    if args.quiet or os.environ.get("QUIET") in ["1", "true", "TRUE"]:
        QUIET_MODE = True

    # Validate SSH Key path
    if not os.path.exists(SSH_KEY):
        log(f"ERROR: SSH key not found at {SSH_KEY}", stream="STDERR", force_console=True)
        sys.exit(1)

    log(f"Initializing Minecraft command: {args.action}. Logs: {LOG_FILE_PATH}", force_console=True)

    try:
        if args.action == "up":
            cmd_up()
        elif args.action == "down":
            cmd_down()
        elif args.action == "status":
            cmd_status()
        elif args.action == "backup":
            cmd_backup(dry_run=not args.live)
        elif args.action == "schedule":
            cmd_schedule()
        elif args.action == "restart-daemons":
            cmd_restart_daemons()
        elif args.action == "sync-velocity":
            cmd_sync_velocity()
        elif args.action == "logs":
            svc = "minecraft-npc" if args.service == "npc" else "minecraft-minion-manager"
            cmd_logs(svc)
        elif args.action == "whitelist-on":
            cmd_whitelist_on()
        elif args.action == "whitelist-off":
            cmd_whitelist_off()
        elif args.action == "whitelist-add":
            cmd_whitelist_add(args.player)
    except Exception as e:
        log(f"[-] Execution aborted: {str(e)}", stream="STDERR", force_console=True)
        sys.exit(1)
    finally:
        LOG_FILE.close()


if __name__ == "__main__":
    main()

# end of file: clouds-labs/tools/manage_minecraft.py
