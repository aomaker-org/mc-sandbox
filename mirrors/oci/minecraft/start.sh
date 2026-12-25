#!/bin/bash
# ==============================================================================
# Path:        /opt/minecraft/start.sh
# Purpose:     Start the Minecraft Velocity + Purpur Docker Compose stack
# ==============================================================================

cd /opt/minecraft
# Run docker compose up in the foreground so systemd can track it
docker compose up
