# Path: tools/chores/rotate_minecraft_logs.py
# Purpose: Rotates, compresses, and prunes Minecraft management and bot logs.
# Target OS: Linux Native / WSL2 (Ubuntu 24.04 / 26.04)
# Max Column: 80 Columns (comments/docs) / 120 Chars (code)

import argparse
import datetime
import gzip
import os
import shutil
import sys
from pathlib import Path
from typing import Dict, Any, List

REPO_ROOT = Path(__file__).resolve().parents[2]
LOGS_DIR = REPO_ROOT / "logs"
MAX_LOG_FILES_DEFAULT = 10


def rotate_minecraft_logs(
    logs_dir: Path = LOGS_DIR,
    keep_count: int = MAX_LOG_FILES_DEFAULT,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Scan manage_minecraft_*.log and compress/prune older log files."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    pattern = "manage_minecraft_*.log"

    # Find uncompressed log files matching the pattern
    log_files = sorted(
        [p for p in logs_dir.glob(pattern) if p.is_file()],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )

    compressed_files = []
    pruned_files = []

    # Files beyond the most recent keep_count should be compressed
    files_to_compress = log_files[keep_count:]
    for lf in files_to_compress:
        gz_target = lf.with_suffix(".log.gz")
        if not dry_run:
            with open(lf, "rb") as f_in:
                with gzip.open(gz_target, "wb") as f_out:
                    shutil.copyfileobj(f_in, f_out)
            lf.unlink()
        compressed_files.append(str(lf.name))

    # Next check compressed archives (.log.gz) and keep at most 2 * keep_count total
    all_gz = sorted(
        [p for p in logs_dir.glob("manage_minecraft_*.log.gz") if p.is_file()],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    max_gz_keep = keep_count * 2
    for gz in all_gz[max_gz_keep:]:
        if not dry_run:
            gz.unlink()
        pruned_files.append(str(gz.name))

    return {
        "logs_scanned": len(log_files),
        "kept_active": min(len(log_files), keep_count),
        "compressed": compressed_files,
        "pruned_archives": pruned_files,
        "dry_run": dry_run,
    }


def run() -> Dict[str, Any]:
    """Chore entrypoint for run_chore.py integration."""
    return rotate_minecraft_logs(dry_run=False)


def main():
    parser = argparse.ArgumentParser(description="Rotate Minecraft Management Logs")
    parser.add_argument("--keep", type=int, default=MAX_LOG_FILES_DEFAULT, help="Active uncompressed logs to keep")
    parser.add_argument("--dry-run", action="store_true", help="Simulate rotation without modifying disk")
    args = parser.parse_args()

    res = rotate_minecraft_logs(keep_count=args.keep, dry_run=args.dry_run)
    print(f"[+] Minecraft Log Rotation Completed:")
    print(f"    - Active Logs Kept : {res['kept_active']}")
    print(f"    - Compressed       : {len(res['compressed'])}")
    print(f"    - Pruned Archives  : {len(res['pruned_archives'])}")


if __name__ == "__main__":
    main()

# end of file: tools/chores/rotate_minecraft_logs.py
