#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ==============================================================================
# Path:         tools/mirror_minecraft_configs.py
# Purpose:      Mirror Minecraft config files from OCI server to local git repo.
# Usage:        python3 mirror_minecraft_configs.py
# ==============================================================================
import os
import subprocess

# Target remote details
REMOTE_HOST = "oci-gateway"
REMOTE_FILES = {
    "/opt/minecraft/purpur/server.properties": "server.properties",
    "/opt/minecraft/purpur/bukkit.yml": "bukkit.yml",
    "/opt/minecraft/purpur/spigot.yml": "spigot.yml",
    "/opt/minecraft/purpur/purpur.yml": "purpur.yml",
    "/opt/minecraft/velocity/velocity.toml": "velocity.toml",
    "/opt/minecraft/compose.yaml": "compose.yaml",
    "/opt/minecraft/start.sh": "start.sh",
    "/etc/systemd/system/minecraft.service": "minecraft.service"
}

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
WORKSPACE_DIR = os.path.dirname(SCRIPT_DIR)
MIRROR_DIR = os.path.join(WORKSPACE_DIR, "mirrors", "oci", "minecraft")

def main():
    print(f"[*] Starting Minecraft config mirroring from {REMOTE_HOST}...")
    os.makedirs(MIRROR_DIR, exist_ok=True)
    
    success_count = 0
    for remote_path, local_name in REMOTE_FILES.items():
        local_path = os.path.join(MIRROR_DIR, local_name)
        print(f"  -> Pulling {remote_path} ...")
        
        # Pull using scp
        scp_cmd = ["scp", f"{REMOTE_HOST}:{remote_path}", local_path]
        res = subprocess.run(scp_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        
        if res.returncode == 0:
            print(f"     🟢 Mirrored successfully to mirrors/oci/minecraft/{local_name}")
            success_count += 1
        else:
            print(f"     🔴 Failed to pull: {res.stderr.strip()}")
            
    print(f"[*] Mirroring complete. {success_count}/{len(REMOTE_FILES)} files pulled successfully.")

if __name__ == "__main__":
    main()

# end of file: tools/mirror_minecraft_configs.py
