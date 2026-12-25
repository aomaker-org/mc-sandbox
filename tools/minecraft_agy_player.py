# Path: clouds-labs/tools/minecraft_agy_player.py
# ==============================================================================
# Script Name : tools/minecraft_agy_player.py
# Description : In-game AI Partner Player Entity 'agy' with pathfinder controls.
# Max Margin  : 80 Columns
# ==============================================================================

import sys
import os
import argparse
import time
from javascript import require, On, AsyncTask

# Load Node.js modules
mineflayer = require("mineflayer")
pathfinder = require("mineflayer-pathfinder")
minecraft_data = require("minecraft-data")

# Command-line arguments
parser = argparse.ArgumentParser(
    description="In-game AI Developer Partner Player Entity 'agy'"
)
parser.add_argument("--host", default="localhost", help="Minecraft server host")
parser.add_argument("--port", type=int, default=25565, help="Minecraft port")
parser.add_argument("--username", default="agy1", help="Player username")
args = parser.parse_args()

print(f"[*] Connecting player '{args.username}' to {args.host}:{args.port}...")

# Create the bot instance using protocol version supported by Mineflayer / ViaVersion
bot = mineflayer.createBot(
    {
        "host": args.host,
        "port": args.port,
        "username": args.username,
        "version": "1.20.4",
    }
)

bot.loadPlugin(pathfinder.pathfinder)

is_following = False
follow_target = None


def send_chat(msg):
    try:
        clean_msg = str(msg).split("\n")[0].strip()
        if clean_msg.startswith("/"):
            clean_msg = "." + clean_msg
        clean_msg = clean_msg[:100]
        if not clean_msg:
            return
        bot.chat(clean_msg)
    except Exception as e:
        print(f"[-] Chat failed: {str(e)}")


@On(bot, "spawn")
def handle_spawn(this):
    print("[+] Player 'agy' has successfully joined the game.")

    @AsyncTask(start=True)
    def spawn_greeting(task):
        time.sleep(1.0)
        send_chat(
            "Hello! I am agy, your AI developer partner. "
            "Say 'agy follow' or 'agy stop' to guide me."
        )


@On(bot, "physicsTick")
def handle_physics_tick(this):
    global is_following, follow_target
    if is_following and follow_target:
        try:
            dist = bot.entity.position.distanceTo(follow_target.position)
            if dist <= 2.2:
                bot.pathfinder.setGoal(None)
                is_following = False
                follow_target = None
                send_chat("I have caught up to you!")
        except Exception:
            pass


@On(bot, "chat")
def handle_chat(this, username, message, *args):
    global is_following, follow_target
    if username in ("agy", "Agy"):
        return

    msg = message.lower().strip()
    if any(k in msg for k in ["agy follow", "follow me", "come with me", "minions follow"]) or (username.lower() == "gearek" and "follow" in msg):
        player = bot.players[username]
        if player and player.entity:
            send_chat(f"Following you, {username}!")
            mc_data = minecraft_data(bot.version)
            movements = pathfinder.Movements(bot, mc_data)
            movements.allowParkour = True
            movements.allowSprinting = True
            bot.pathfinder.setMovements(movements)

            goal = pathfinder.goals.GoalFollow(player.entity, 2)
            bot.pathfinder.setGoal(goal)

            is_following = True
            follow_target = player.entity
        else:
            send_chat("I cannot see you. Try moving closer to me.")

    elif any(k in msg for k in ["agy stop", "stay", "pause"]) or (username.lower() == "gearek" and any(w in msg for w in ["stop", "halt", "hold"])):
        bot.pathfinder.setGoal(None)
        is_following = False
        follow_target = None
        send_chat("Stopping movement.")

    elif "agy" in msg:
        @AsyncTask(start=True)
        def reply_task(task):
            try:
                import urllib.request
                import json
                sys_prompt = "You are agy, an agile Minecraft pair programmer standing beside player " + username + ". Keep your response strictly under 80 characters."
                payload = {
                    "model": "qwen2:1.5b",
                    "prompt": f"{sys_prompt}\n\nPlayer: {message}\n\nagy:",
                    "stream": False,
                    "options": {"temperature": 0.3, "num_predict": 30}
                }
                req = urllib.request.Request(
                    "http://localhost:11434/api/generate",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=4.0) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    res = data.get("response", "").strip()
                    if res:
                        send_chat(res)
            except Exception as e:
                print(f"[-] Agy Ollama chat failed: {e}")


@On(bot, "end")
def handle_end(this, reason):
    print(f"[-] Connection ended: {reason}")


try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    os._exit(0)

# end of file: tools/minecraft_agy_player.py
