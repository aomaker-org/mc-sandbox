#!/usr/bin/env python3
# Path: tools/minecraft_heimdall_bot.py
# Description: Minecraft bot entity 'heimdall' driven by ESP32-S3 RF sniffer telemetry.
# Max Column: 80 Columns (comments/docs) / 120 Chars (code)

import argparse
import json
import os
import sys
import threading
import time

try:
    import serial  # type: ignore
except ImportError:
    serial = None

from javascript import AsyncTask, On, require  # type: ignore

# Load Mineflayer Node.js modules
mineflayer = require("mineflayer")
pathfinder = require("mineflayer-pathfinder")
minecraft_data = require("minecraft-data")

# Telemetry defaults
PORT_HEIMDALL = "/dev/ttyUSB0"
BAUD = 921600

# Global RF state driven by ESP32 Heimdall
latest_rf_state = {
    "rssi": -75.0,
    "channel": 1,
    "packet_rate": 0.0,
    "last_seen_mac": "00:00:00:00:00:00",
    "bearing_deg": 0.0,
    "hardware_connected": False,
}


def rf_telemetry_listener(port: str, baud: int):
    """Continuously reads raw RF frames from ESP32-S3 Heimdall hardware."""
    global latest_rf_state
    if serial is None:
        print("[-] pyserial not available. Running Heimdall bot in synthetic RF mode.")
        return

    while True:
        if not os.path.exists(port):
            latest_rf_state["hardware_connected"] = False
            time.sleep(2.0)
            continue

        try:
            print(f"[*] Opening Heimdall RF hardware bridge at {port} ({baud} baud)...")
            ser = serial.Serial(port, baud, timeout=0.2)
            ser.dtr = False
            ser.rts = False
            latest_rf_state["hardware_connected"] = True

            window_start = time.time()
            packet_window_count = 0

            while True:
                line = ser.readline().decode("utf-8", errors="replace").strip()
                if line:
                    # Parse RF sniffer frames: [BLE_SNIFF], [WIFI_SNIFF], [PEER_COMM]
                    packet_window_count += 1
                    if "rssi=" in line.lower() or "rssi:" in line.lower():
                        import re
                        m = re.search(r"rssi[:=]\s*(-?\d+)", line, re.IGNORECASE)
                        if m:
                            latest_rf_state["rssi"] = float(m.group(1))

                    if "chan=" in line.lower() or "ch=" in line.lower():
                        import re
                        m = re.search(r"ch(?:an)?[:=]\s*(\d+)", line, re.IGNORECASE)
                        if m:
                            latest_rf_state["channel"] = int(m.group(1))

                now = time.time()
                if now - window_start >= 1.0:
                    latest_rf_state["packet_rate"] = packet_window_count / (now - window_start)
                    packet_window_count = 0
                    window_start = now

        except Exception as exc:
            print(f"[-] Heimdall hardware link error: {exc}. Reconnecting in 3s...")
            latest_rf_state["hardware_connected"] = False
            time.sleep(3.0)


def main():
    parser = argparse.ArgumentParser(description="Heimdall RF Telemetry-Driven Minecraft Bot")
    parser.add_argument("--host", default="localhost", help="Minecraft proxy or server host")
    parser.add_argument("--port", type=int, default=25565, help="Minecraft port")
    parser.add_argument("--username", default="Heimdall", help="In-game bot name")
    parser.add_argument("--serial-port", default=PORT_HEIMDALL, help="Serial port for ESP32 Heimdall")
    args = parser.parse_args()

    # Start RF background telemetry thread
    rf_thread = threading.Thread(
        target=rf_telemetry_listener,
        args=(args.serial_port, BAUD),
        daemon=True
    )
    rf_thread.start()

    print(f"[*] Spawning '{args.username}' connecting to {args.host}:{args.port}...")
    bot = mineflayer.createBot({
        "host": args.host,
        "port": args.port,
        "username": args.username,
        "version": "1.21.11",
    })

    bot.loadPlugin(pathfinder.pathfinder)

    def send_chat(msg: str):
        try:
            clean = str(msg).split("\n")[0].strip()[:100]
            if clean:
                bot.chat(clean)
        except Exception as e:
            print(f"[-] Chat failed: {e}")

    @On(bot, "spawn")
    def handle_spawn(this):
        print(f"[+] Bot '{args.username}' has materialized in the world.")
        send_chat(f"Heimdall online. Senses tuned to ESP32 RF sniffer on {args.serial_port}.")

    @On(bot, "chat")
    def handle_chat(this, username, message, *extra):
        if username.lower() == args.username.lower():
            return
        msg = message.lower().strip()

        if "heimdall" in msg:
            if "status" in msg or "rf" in msg or "telemetry" in msg or "ping" in msg:
                hw = "LIVE" if latest_rf_state["hardware_connected"] else "SIMULATED"
                rssi = latest_rf_state["rssi"]
                ch = latest_rf_state["channel"]
                rate = round(latest_rf_state["packet_rate"], 1)
                send_chat(f"[Heimdall RF] HW: {hw} | RSSI: {rssi} dBm | Ch: {ch} | Rate: {rate} pkts/s")
            elif "scan" in msg or "sniff" in msg:
                send_chat(f"[Heimdall] Scanning 2.4 GHz spectrum... Bearing: 0 deg N-S axis antenna.")
            elif "follow" in msg:
                player = bot.players[username]
                if player and player.entity:
                    send_chat(f"Tracking your signal, {username}!")
                    mc_data = minecraft_data(bot.version)
                    movements = pathfinder.Movements(bot, mc_data)
                    bot.pathfinder.setMovements(movements)
                    goal = pathfinder.goals.GoalFollow(player.entity, 2)
                    bot.pathfinder.setGoal(goal)
            elif "stop" in msg:
                bot.pathfinder.setGoal(None)
                send_chat("Holding position.")

    @On(bot, "end")
    def handle_end(this, reason):
        print(f"[-] Bot connection closed: {reason}")

    # Keep alive
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("[*] Exiting Heimdall bot.")
        os._exit(0)


if __name__ == "__main__":
    main()

# end of file: tools/minecraft_heimdall_bot.py
