# Path: tools/chores/minecraft_health_check.py
# Purpose: Chore module checking OCI Minecraft container stack & systemd daemons.
# Max Column: 80 Columns (comments/docs) / 120 Chars (code)

import argparse
import json
import os
import subprocess
import sys
import time

# Ensure repo root is on sys.path
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(SCRIPT_DIR)
REPO_ROOT = os.path.dirname(TOOLS_DIR)
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tools.hlc_clock import HybridLogicalClock


def run(timeout_sec: int = 10) -> dict:
    """Execute OCI Minecraft container stack and daemon health check."""
    start_time = time.time()
    clock = HybridLogicalClock(node_id="minecraft-health-chore")
    hlc_str = clock.format_iso_hlc(clock.now())
    manage_script = os.path.join(TOOLS_DIR, "manage_minecraft.py")

    cmd = [sys.executable, manage_script, "status"]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        duration = round(time.time() - start_time, 4)
        if proc.returncode == 0:
            status_val = "SUCCESS"
        elif proc.returncode == 255 or "ssh" in proc.stderr.lower() or "connection" in proc.stderr.lower():
            status_val = "UNREACHABLE"
        else:
            status_val = "FAILED"

        return {
            "chore": "minecraft_health_check",
            "status": status_val,
            "duration_sec": duration,
            "details": {
                "returncode": proc.returncode,
                "stdout_summary": proc.stdout[-500:] if proc.stdout else "",
                "stderr_summary": proc.stderr[-500:] if proc.stderr else "",
            },
            "hlc_timestamp": hlc_str,
        }
    except subprocess.TimeoutExpired:
        duration = round(time.time() - start_time, 4)
        return {
            "chore": "minecraft_health_check",
            "status": "TIMEOUT",
            "duration_sec": duration,
            "error": f"Health check timed out after {timeout_sec}s",
            "details": {},
            "hlc_timestamp": hlc_str,
        }
    except Exception as err:
        duration = round(time.time() - start_time, 4)
        return {
            "chore": "minecraft_health_check",
            "status": "FAILED",
            "duration_sec": duration,
            "error": str(err),
            "details": {},
            "hlc_timestamp": hlc_str,
        }


def main():
    parser = argparse.ArgumentParser(description="Minecraft Health Check Chore")
    parser.add_argument("--timeout", type=int, default=10, help="Command timeout in seconds")
    parser.add_argument("--json", action="store_true", help="Output JSON results")
    args = parser.parse_args()

    result = run(timeout_sec=args.timeout)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"[*] Chore: {result['chore']} | Status: {result['status']}")
        if result["status"] == "SUCCESS":
            print("    Health check output retrieved successfully.")
        else:
            print(f"    Error/Status Details: {result.get('error') or result.get('details')}")


if __name__ == "__main__":
    main()

# end of file: tools/chores/minecraft_health_check.py
