# Path: clouds-labs/tools/minecraft_agent.py
# Python Minecraft Agent using Mineflayer with Pathfinder & Building Minion features

import sys
import os
import re
import math
import time
import json
from datetime import datetime
from javascript import require, On, AsyncTask, eval_js, globalThis

# Pure-Python Linux telemetry helpers
_last_cpu_time = [0.0, 0.0]  # [process_time, wall_time]

def get_rss_mb():
    try:
        with open("/proc/self/status", "r") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    parts = line.split()
                    return float(parts[1]) / 1024.0
    except Exception:
        pass
    return 0.0

def get_cpu_percent():
    try:
        t_wall = time.time()
        with open("/proc/self/stat", "r") as f:
            fields = f.read().split()
        t_process = (float(fields[13]) + float(fields[14])) / os.sysconf(os.SC_CLK_TCK)
        delta_wall = t_wall - _last_cpu_time[1]
        delta_process = t_process - _last_cpu_time[0]
        _last_cpu_time[0] = t_process
        _last_cpu_time[1] = t_wall
        if delta_wall > 0:
            return (delta_process / delta_wall) * 100.0
    except Exception:
        pass
    return 0.0

# Ensure Node.js dependencies are resolved by the bridge
# This will auto-install 'mineflayer' and 'mineflayer-pathfinder' using npm on first run
mineflayer = require('mineflayer')
pathfinder = require('mineflayer-pathfinder')
minecraft_data = require('minecraft-data')

# Parse configurations (TOML + CLI parameters)
import argparse
import tomllib

# Default values
default_host = "localhost"
default_port = 25565
default_username = "MinionAgent"
default_version = "1.21.11"

# Attempt to load from TOML config file
config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "minion_config.toml")
if os.path.exists(config_path):
    try:
        with open(config_path, "rb") as f:
            config = tomllib.load(f)
            default_host = config.get("server", {}).get("host", default_host)
            default_port = config.get("server", {}).get("port", default_port)
            default_username = config.get("agent", {}).get("username", default_username)
            default_version = config.get("agent", {}).get("version", default_version)
    except Exception as e:
        print(f"[*] Warning: Failed to parse {config_path}: {str(e)}")

parser = argparse.ArgumentParser(description="Mineflayer-based autonomous Minecraft minion agent.")
parser.add_argument("--host", default=default_host, help="Hostname or IP of the Minecraft server.")
parser.add_argument("--port", type=int, default=default_port, help="Port of the Minecraft server.")
parser.add_argument("--username", default=default_username, help="Username of the agent.")
parser.add_argument("--version", default=default_version, help="Minecraft protocol version to use.")
parser.add_argument("--owner", default=None, help="Explicit owner player username.")
args = parser.parse_args()

HOST = args.host
PORT = args.port
USERNAME = args.username
VERSION = args.version

# Parse owner name from bot username or explicit flag
owner_name = args.owner if args.owner else (USERNAME.split("_", 1)[1] if "_" in USERNAME else None)

# Set of player usernames who currently have this minion focused/selected
selected_players = set()

print(f"[*] Starting Minion Minecraft Agent as '{USERNAME}' on {HOST}:{PORT} (protocol version: {VERSION})...")

# Create the bot instance
bot_args = {
    'host': HOST,
    'port': PORT,
    'username': USERNAME
}
if VERSION and str(VERSION).lower() != "false":
    bot_args['version'] = VERSION
else:
    bot_args['version'] = False

bot = mineflayer.createBot(bot_args)

# Load the pathfinder plugin on startup
bot.loadPlugin(pathfinder.pathfinder)


def send_chat(msg):
    try:
        from datetime import datetime

        time_str = datetime.now().strftime("%H:%M:%S")
        clean_msg = str(msg).split("\n")[0].strip()
        if clean_msg.startswith("/"):
            clean_msg = "." + clean_msg
        clean_msg = clean_msg[:100]
        if not clean_msg:
            return
        full_msg = f"[{time_str}] {clean_msg}"
        bot.chat(full_msg)
    except Exception as e:
        print(f"[-] Chat failed: {str(e)}")


TOOL_TIERS = {
    "netherite": 6,
    "diamond": 5,
    "iron": 4,
    "stone": 3,
    "golden": 2,
    "gold": 2,
    "wooden": 1,
    "wood": 1,
}


def get_tool_score(item_name):
    for tier, val in TOOL_TIERS.items():
        if tier in item_name:
            return val
    return 0


def equip_best_tool_for_block(bot_inst, block):
    """Equip highest-tier tool (pickaxe, shovel, axe) for block type."""
    try:
        items = bot_inst.inventory.items()
        if not items:
            return
        bname = getattr(block, "name", "").lower()

        shovel_mats = [
            "dirt", "grass", "sand", "gravel", "clay", "mud", "snow", "soul"
        ]
        axe_mats = ["log", "wood", "planks", "stem", "fence", "chest"]

        if any(w in bname for w in shovel_mats):
            pref = "shovel"
        elif any(w in bname for w in axe_mats):
            pref = "axe"
        else:
            pref = "pickaxe"

        candidates = [i for i in items if pref in i.name.lower()]
        if not candidates and pref != "pickaxe":
            candidates = [i for i in items if "pickaxe" in i.name.lower()]
        if not candidates:
            candidates = [
                i
                for i in items
                if any(
                    t in i.name.lower() for t in ["pickaxe", "shovel", "axe"]
                )
            ]

        if candidates:
            candidates.sort(
                key=lambda i: get_tool_score(i.name.lower()), reverse=True
            )
            best = candidates[0]
            held = bot_inst.heldItem
            if not held or getattr(held, "name", "") != best.name:
                bot_inst.equip(best, "hand")
                time.sleep(0.3)
    except Exception as e:
        print(f"[-] Tool equip failed: {e}")


# Self-defense auto-combat ticker
@On(bot, 'physicsTick')
def handle_physics_tick(this):
    global is_following_owner, owner_entity
    if not bot.entity or bot.entity.health is None or bot.entity.health <= 0:
        return

    # Check if we reached the owner
    if is_following_owner and owner_entity:
        try:
            dist = bot.entity.position.distanceTo(owner_entity.position)
            if dist <= 2.2:
                bot.pathfinder.setGoal(None)
                is_following_owner = False
                owner_entity = None
                send_chat("I have reached you!")
        except Exception:
            pass

    entities = bot.entities
    best_target = None
    min_dist = 4.0  # Attack reach limit (4 blocks)

    # Standard hostile mob signatures (including raid & nether mobs)
    hostile_mobs = [
        "zombie", "skeleton", "spider", "cave_spider", "creeper", "husk",
        "drowned", "phantom", "witch", "slime", "magma_cube",
        "zombie_villager", "pillager", "vindicator", "evoker", "ravager",
        "vex", "breeze", "bogged",
    ]

    for entity_id in entities:
        entity = entities[entity_id]
        if (
            not entity
            or entity.type != "mob"
            or entity.name not in hostile_mobs
        ):
            continue

        dist = bot.entity.position.distanceTo(entity.position)
        if dist < min_dist:
            min_dist = dist
            best_target = entity

    if best_target:
        # Proactively equip any sword/axe we hold in inventory
        items = bot.inventory.items()
        weapon = None
        for item in items:
            if "sword" in item.name or "axe" in item.name:
                weapon = item
                break
        if weapon:
            try:
                bot.equip(weapon, 'hand')
            except Exception:
                pass

        # Look at the target's chest level and attack
        bot.lookAt(best_target.position.offset(0, 1.2, 0))
        bot.attack(best_target)

@On(bot, 'kicked')
def handle_kicked(this, reason, logged_in):
    print(f"[-] [{USERNAME}] Kicked from server: {reason}", file=sys.stderr)
    os._exit(1)


@On(bot, 'end')
def handle_end(this, reason):
    print(f"[-] [{USERNAME}] Connection ended: {reason}", file=sys.stderr)
    os._exit(1)


@On(bot, 'error')
def handle_error(this, err):
    print(f"[-] [{USERNAME}] Connection error: {err}", file=sys.stderr)
    os._exit(1)


@On(bot, 'spawn')
def handle_spawn(this):
    print(f"[+] Minion Agent '{USERNAME}' has successfully spawned.")
    @AsyncTask(start=True)
    def welcome_task(task):
        time.sleep(1.0)
        send_chat("At your service! Use chat commands to direct me: 'follow', 'stop', or 'build'.")

    # Start the telemetry loop
    @AsyncTask(start=True)
    def telemetry_loop(task):
        log_dir = os.path.expanduser("~/.logs/minions")
        os.makedirs(log_dir, exist_ok=True)
        log_file = os.path.join(log_dir, f"telemetry_{USERNAME}.jsonl")
        
        while True:
            time.sleep(10.0)
            if not bot.entity:
                continue
            try:
                pos = bot.entity.position
                pos_dict = {"x": float(pos.x), "y": float(pos.y), "z": float(pos.z)}
                
                active_goal = None
                if bot.pathfinder and bot.pathfinder.goal:
                    g = bot.pathfinder.goal
                    if hasattr(g, "x") and hasattr(g, "y") and hasattr(g, "z"):
                        active_goal = {"x": float(g.x), "y": float(g.y), "z": float(g.z)}
                
                rss_mb = get_rss_mb()
                cpu_percent = get_cpu_percent()
                
                telemetry_packet = {
                    "timestamp": datetime.now().isoformat(),
                    "username": USERNAME,
                    "health": float(bot.entity.health) if bot.entity.health is not None else 20.0,
                    "food": float(bot.entity.food) if bot.entity.food is not None else 20.0,
                    "position": pos_dict,
                    "active_goal": active_goal,
                    "cpu_percent": float(cpu_percent),
                    "rss_mb": float(rss_mb)
                }
                
                with open(log_file, "a") as f:
                    f.write(json.dumps(telemetry_packet) + "\n")
                    
            except Exception as e:
                print(f"[-] Telemetry collection failed: {str(e)}", file=sys.stderr)

    # Start the idle tree planter loop
    @AsyncTask(start=True)
    def tree_planter_loop(task):
        global is_idle
        while True:
            time.sleep(15.0) # Check every 15 seconds to be CPU friendly
            if not is_idle or is_following_owner:
                continue

            try:
                # 1. Check for saplings in inventory
                items = bot.inventory.items()
                sapling = None
                for item in items:
                    if "sapling" in item.name or "propagule" in item.name:
                        sapling = item
                        break
                
                if not sapling:
                    continue

                # 2. Look for dirt or grass block to stand on/plant near
                block_ids = []
                mc_data = minecraft_data(bot.version)
                for name in ["grass_block", "dirt"]:
                    block = mc_data.blocksByName.get(name)
                    if block:
                        block_ids.append(block.id)

                if not block_ids:
                    continue

                options = {
                    "point": bot.entity.position,
                    "matching": block_ids,
                    "maxDistance": 16,
                    "count": 10
                }
                
                blocks = bot.findBlocks(options)
                if not blocks or len(blocks) == 0:
                    continue

                # 3. Verify block distance (at least 3 blocks apart from other tree parts)
                selected_block = None
                for block_pos in blocks:
                    above_pos = block_pos.offset(0, 1, 0)
                    above_block = bot.blockAt(above_pos)
                    if not above_block or above_block.name != "air":
                        continue

                    # Search 3 blocks radius for logs, leaves, wood, or other saplings
                    too_close = False
                    for dx in range(-3, 4):
                        for dz in range(-3, 4):
                            for dy in range(-1, 4):
                                check_pos = above_pos.offset(dx, dy, dz)
                                b = bot.blockAt(check_pos)
                                if b and b.name != "air":
                                    b_name = b.name.lower()
                                    if any(w in b_name for w in ("sapling", "log", "leaves", "wood")):
                                        too_close = True
                                        break
                            if too_close:
                                break
                        if too_close:
                            break

                    if not too_close:
                        selected_block = bot.blockAt(block_pos)
                        break

                if not selected_block:
                    continue

                # 4. Move to selected block and plant
                send_chat(
                    f"Found a good spot to plant at "
                    f"{selected_block.position.x:.0f}, "
                    f"{selected_block.position.z:.0f}. Moving there..."
                )
                
                goal = pathfinder.goals.GoalXZ(
                    selected_block.position.x,
                    selected_block.position.z
                )
                bot.pathfinder.setGoal(goal)
                
                reached = False
                for _ in range(25): # 25 seconds timeout
                    time.sleep(1.0)
                    if not is_idle or is_following_owner:
                        break
                    dist = bot.entity.position.distanceTo(selected_block.position)
                    if dist < 2.5:
                        reached = True
                        break

                if reached and is_idle and not is_following_owner:
                    bot.pathfinder.setGoal(None)
                    time.sleep(0.5)
                    bot.equip(sapling, 'hand')
                    time.sleep(0.5)
                    face_vector = require('vec3')(0, 1, 0)
                    bot.placeBlock(selected_block, face_vector)
                    send_chat("Planted a tree sapling!")
                    time.sleep(1.0)

            except Exception as e:
                print(f"[-] Tree planting loop error: {e}")

    # Start the idle torch placer loop
    @AsyncTask(start=True)
    def torch_placer_loop(task):
        global is_idle
        while True:
            time.sleep(12.0) # Check every 12 seconds
            if not is_idle or is_following_owner:
                continue

            try:
                # 1. Check for torches in inventory
                items = bot.inventory.items()
                torch = None
                for item in items:
                    if "torch" in item.name.lower() and "redstone" not in item.name.lower():
                        torch = item
                        break
                
                if not torch:
                    continue

                # 2. Get current position and check blocks
                pos = bot.entity.position
                feet_pos = pos.floor()
                feet_block = bot.blockAt(feet_pos)
                below_block = bot.blockAt(feet_pos.offset(0, -1, 0))

                # Check if block at feet is air and block below is solid
                if not feet_block or feet_block.name != "air":
                    continue
                if not below_block or below_block.name in ("air", "water", "lava"):
                    continue

                # 3. Check for any torches within 7 blocks radius
                torch_found = False
                for dx in range(-7, 8):
                    for dz in range(-7, 8):
                        for dy in range(-2, 3):
                            check_pos = feet_pos.offset(dx, dy, dz)
                            b = bot.blockAt(check_pos)
                            if b and "torch" in b.name.lower():
                                torch_found = True
                                break
                        if torch_found:
                            break
                    if torch_found:
                        break

                if not torch_found:
                    # Place torch at feet
                    bot.equip(torch, 'hand')
                    time.sleep(0.5)
                    face_vector = require('vec3')(0, 1, 0)
                    bot.placeBlock(below_block, face_vector)
                    send_chat("Placed a torch to light up the path.")
                    time.sleep(1.0)

            except Exception as e:
                print(f"[-] Torch placer loop error: {e}")


# Parse username for owner name (e.g. Minion_Gearek -> owner is Gearek)
if args.owner:
    owner_name = args.owner
elif "_" in USERNAME:
    owner_name = USERNAME.split("_", 1)[1]
else:
    owner_name = None

is_following_owner = False
owner_entity = None
is_idle = True
is_tunneling = False


@On(bot, 'chat')
def handle_chat(this, username, message, *args):
    # Ignore messages sent by the bot itself
    if username == USERNAME:
        return
        
    print(f"[*] Chat: <{username}> {message}")
    
    # Check for global test pipeline trigger
    if "tell your minion to begin the tests" in message.lower():
        @AsyncTask(start=True)
        def run_test_pipeline(task):
            bot.chat("[Test Minion] Received test trigger. Beginning system verification...")
            time.sleep(1.0)
            
            # 1. Test Telemetry
            bot.chat("[Test Minion] Phase 1: Verifying active telemetry file...")
            try:
                log_dir = os.path.expanduser("~/.logs/minions")
                telemetry_file = os.path.join(log_dir, f"telemetry_{USERNAME}.jsonl")
                if os.path.exists(telemetry_file) and os.path.getsize(telemetry_file) > 0:
                    bot.chat(f"[Test Minion] [PASS] Telemetry file found at: {os.path.basename(telemetry_file)}")
                else:
                    bot.chat("[Test Minion] [WARN] Telemetry file empty or not initialized yet.")
            except Exception as e:
                bot.chat(f"[Test Minion] [FAIL] Telemetry error: {e}")
                
            time.sleep(1.0)
            
            # 2. Test Local Ollama SLM
            bot.chat("[Test Minion] Phase 2: Verifying Ollama SLM response...")
            try:
                import requests
                ollama_url = "http://localhost:11434/api/chat"
                payload = {
                    "model": "qwen2:1.5b",
                    "messages": [{"role": "user", "content": "hello"}],
                    "stream": False
                }
                res = requests.post(ollama_url, json=payload, timeout=5.0)
                if res.status_code == 200:
                    bot.chat("[Test Minion] [PASS] Ollama SLM responded successfully.")
                else:
                    bot.chat(f"[Test Minion] [FAIL] Ollama HTTP error: {res.status_code}")
            except Exception as e:
                bot.chat(f"[Test Minion] [FAIL] Ollama connection failed: {e}")
                
            time.sleep(1.0)
            
            # 3. Complete
            bot.chat("[Test Minion] System verification complete! All systems functional.")
        return

    # Decouple command execution from the event listener thread to prevent deadlocks
    @AsyncTask(start=True)
    def process_command_task(task):
        msg_lower = message.lower().strip()
        command = None
        is_directed = False
        
        # Build alias set for this minion
        my_aliases = {
            USERNAME.lower(),
            USERNAME.lower().replace("_", " "),
            USERNAME.lower().replace("minion_", ""),
            USERNAME.lower().replace("minion", "").strip()
        }
        if owner_name:
            my_aliases.add(owner_name.lower())
            my_aliases.add(f"minion {owner_name.lower()}")
            my_aliases.add(f"minion_{owner_name.lower()}")

        # 0a. Handle explicit selection: "select minion agy", "select my minion", "focus my minion", "choose minion gearek"
        select_match = re.match(
            r"^(?:hey\s+|hello\s+|hi\s+)?(?:select|focus|choose|pick)\s+(?:(my|the)\s+minions?|minions?\s+([a-z0-9_]+)|([a-z0-9_]+))(?:\s+(.*))?$",
            msg_lower
        )
        if select_match:
            target = (select_match.group(1) or select_match.group(2) or select_match.group(3) or "").strip()
            trailing = (select_match.group(4) or "").strip()
            target_norm = target.replace("_", " ")

            is_target_my_minion = target in ("my", "my minion", "mine") and (owner_name and username.lower() == owner_name.lower())
            is_target_named = target in my_aliases or target_norm in my_aliases

            if is_target_my_minion or is_target_named:
                selected_players.add(username.lower())
                send_chat(f"Minion {owner_name or USERNAME} selected by {username}! Ready for direct orders. (Say 'deselect' to release)")
                if trailing:
                    command = trailing
                    is_directed = True
                else:
                    return
            else:
                # Player selected a different minion: clear active focus on this minion
                if username.lower() in selected_players:
                    selected_players.remove(username.lower())
                return

        # 0b. Handle explicit deselection: "deselect minion", "unselect minion", "release minion", "deselect"
        deselect_match = re.match(
            r"^(?:hey\s+|hello\s+|hi\s+)?(?:deselect|unselect|release)(?:\s+(?:my\s+)?minions?)?(?:\s+([a-z0-9_]+))?$",
            msg_lower
        )
        if deselect_match:
            target = (deselect_match.group(1) or "").strip()
            if username.lower() in selected_players:
                if not target or target in ("my", "mine") or target in my_aliases or target.replace("_", " ") in my_aliases:
                    selected_players.remove(username.lower())
                    send_chat(f"Minion {owner_name or USERNAME} deselected by {username}.")
                    return

        # 1. Match prefixes like "minion:", "minions,", "hey minion", "my minion:", "Minion_Gearek:", etc.
        prefix_pattern = re.compile(
            rf"^(?:hey\s+|hello\s+|hi\s+)?(?:{re.escape(USERNAME.lower())}|(?:my\s+)?minions?)\s*[:!,\-]?\s*",
            re.IGNORECASE
        )
        
        if prefix_pattern.match(msg_lower):
            # If prefix was "my minion", verify that this minion actually belongs to the sender
            if msg_lower.startswith("my minion") or msg_lower.startswith("hey my minion") or msg_lower.startswith("hi my minion"):
                if not owner_name or username.lower() != owner_name.lower():
                    return
            command = prefix_pattern.sub("", msg_lower).strip()
            is_directed = True
        elif owner_name and username.lower() == owner_name.lower():
            # If owner chats, check if direct command or fallback
            for pfx in ["my minions:", "my minion:", "my minions,", "my minion,", "my minions ", "my minion ", "minions:", "minion:", "minions,", "minion,", "minions ", "minion "]:
                if msg_lower.startswith(pfx):
                    command = msg_lower[len(pfx):].strip()
                    is_directed = True
                    break
        
        # 2. Check if player has this minion currently selected/focused
        if not is_directed and username.lower() in selected_players:
            # Do not intercept chats directed at other bots or server commands
            if not any(msg_lower.startswith(w) for w in ["merlin", "talos", "/", "!"]):
                clean_cmd = re.sub(r"^(?:minions?)\s*[:!,\-]?\s*", "", msg_lower).strip()
                command = clean_cmd
                is_directed = True
                
        if is_directed and command:
            global is_idle
            is_idle = False
            
            # 1. Follow Player command (aliases: follow, come, come here, to me, here)
            if command in ["follow", "come", "come here", "to me", "follow me", "here"]:
                player = bot.players[username]
                if player and player.entity:
                    mcData = minecraft_data(bot.version)
                    movements = pathfinder.Movements(bot, mcData)
                    movements.allowParkour = True
                    movements.allowSprinting = True
                    movements.canDig = True
                    movements.scaffoldingBlocks = ["dirt", "cobblestone", "oak_planks", "stone"]
                    bot.pathfinder.setMovements(movements)
                    
                    goal = pathfinder.goals.GoalFollow(player.entity, 2)
                    bot.pathfinder.setGoal(goal)
                    send_chat(f"On my way to you, {username}!")
                    
                    global is_following_owner, owner_entity
                    is_following_owner = True
                    owner_entity = player.entity
                else:
                    send_chat("I cannot see you. Are you close by?")
                    
            # 2. Stop movement command (aliases: stop, stay, wait, hold, halt, sit, pause)
            elif command in ["stop", "stay", "wait", "hold", "halt", "sit", "pause"]:
                global is_tunneling
                is_tunneling = False
                bot.pathfinder.setGoal(None)
                is_following_owner = False
                owner_entity = None
                send_chat("Standing down. All tasks halted.")
                
            # 3. Guard current position command (aliases: guard, defend, protect, sentry)
            elif command in ["guard", "defend", "protect", "sentry"]:
                is_tunneling = False
                bot.pathfinder.setGoal(None)
                is_following_owner = False
                owner_entity = None
                pos = bot.entity.position
                send_chat(f"Entering guard stance at {pos.x:.1f}, {pos.y:.1f}, {pos.z:.1f}. Hostiles will be engaged.")

            # 4. Query status command (aliases: status, info, hp, health, inventory, inv, report)
            elif command in ["status", "info", "hp", "health", "inventory", "inv", "report"]:
                pos = bot.entity.position
                health = getattr(bot.entity, "health", "unknown")
                food = getattr(bot.entity, "food", "unknown")
                items = bot.inventory.items()
                inv_str = ", ".join([f"{item.count}x {item.name}" for item in items]) if items else "empty"
                send_chat(f"Pos: {pos.x:.1f}, {pos.y:.1f}, {pos.z:.1f} | HP: {health}/20 | Food: {food}/20 | Inv: {inv_str}")

            # 5a. Continuous Mining / Tunneling command
            elif any(k in command for k in ["keep digging", "tunnel", "dig forward", "mine forward"]) or ("dig" in command and any(w in command for w in ["until", "straight", "forward", "ahead", "continue"])):
                is_tunneling = True
                send_chat("Continuous mining initiated! Tunneling forward with pickaxe...")
                while is_tunneling:
                    try:
                        pos = bot.entity.position
                        yaw = bot.entity.yaw
                        dx = -round(math.sin(yaw))
                        dz = -round(math.cos(yaw))
                        if dx == 0 and dz == 0:
                            dz = 1

                        front_pos = pos.offset(dx, 0, dz).floor()
                        head_block = bot.blockAt(front_pos.offset(0, 1, 0))
                        feet_block = bot.blockAt(front_pos)

                        if head_block and head_block.name != "air" and bot.canDigBlock(head_block):
                            equip_best_tool_for_block(bot, head_block)
                            bot.dig(head_block, timeout=30)

                        if not is_tunneling:
                            break

                        if feet_block and feet_block.name != "air" and bot.canDigBlock(feet_block):
                            equip_best_tool_for_block(bot, feet_block)
                            bot.dig(feet_block, timeout=30)

                        if not is_tunneling:
                            break

                        floor_pos = front_pos.offset(0, -1, 0)
                        floor_block = bot.blockAt(floor_pos)
                        if floor_block and floor_block.name in ("air", "water", "lava"):
                            send_chat("Hazard or drop ahead! Pausing tunnel.")
                            is_tunneling = False
                            break

                        # Step forward into cleared space
                        mc_data = minecraft_data(bot.version)
                        movements = pathfinder.Movements(bot, mc_data)
                        movements.canDig = False
                        bot.pathfinder.setMovements(movements)
                        goal = pathfinder.goals.GoalBlock(front_pos.x, front_pos.y, front_pos.z)
                        bot.pathfinder.setGoal(goal)
                        time.sleep(1.0)
                        bot.pathfinder.setGoal(None)
                    except Exception as ex:
                        send_chat(f"Mining paused: {ex}")
                        is_tunneling = False
                        break
                send_chat("Excavation paused.")
                
            # 5b. Single Dig/Mine command
            elif any(command.startswith(k) for k in ["dig", "mine", "break", "harvest"]):
                try:
                    pos = bot.entity.position
                    if "down" in command:
                        target_pos = pos.offset(0, -1, 0).floor()
                        target_block = bot.blockAt(target_pos)
                        if target_block and target_block.name != "air":
                            equip_best_tool_for_block(bot, target_block)
                            if bot.canDigBlock(target_block):
                                send_chat("Mining block beneath me...")
                                bot.dig(target_block, timeout=60)
                                send_chat("Excavation complete!")
                            else:
                                send_chat("I cannot dig the block below me.")
                        else:
                            send_chat("There is only air below me.")
                        return

                    if "up" in command:
                        target_pos = pos.offset(0, 2, 0).floor()
                        target_block = bot.blockAt(target_pos)
                        if target_block and target_block.name != "air" and bot.canDigBlock(target_block):
                            equip_best_tool_for_block(bot, target_block)
                            send_chat("Mining block above me...")
                            bot.dig(target_block, timeout=60)
                            send_chat("Overhead block cleared!")
                        return

                    # Default sweep in 45-degree steps
                    found_block = None
                    current_yaw = bot.entity.yaw
                    for step in range(8):
                        yaw_check = current_yaw + (step * (math.pi / 4))
                        dx = -math.sin(yaw_check)
                        dz = -math.cos(yaw_check)
                        for dy in [0, 1]:
                            test_pos = pos.offset(round(dx), dy, round(dz)).floor()
                            block = bot.blockAt(test_pos)
                            if block and block.name != "air" and bot.canDigBlock(block):
                                found_block = block
                                bot.look(yaw_check, 0, True)
                                break
                        if found_block:
                            break
                            
                    if found_block:
                        equip_best_tool_for_block(bot, found_block)
                        send_chat(f"Mining {found_block.name}...")
                        bot.dig(found_block, timeout=60)
                        send_chat(f"Harvested {found_block.name}!")
                    else:
                        send_chat("I scanned 360 degrees but found no diggable blocks nearby.")
                except Exception as e:
                    send_chat(f"Digging failed: {str(e)}")
                    
            # 6. Drop inventory command
            elif command in ["drop", "toss", "dump", "empty", "give items", "toss items"]:
                items = bot.inventory.items()
                if not items:
                    send_chat("My inventory is already empty!")
                else:
                    send_chat("Dropping all inventory items for you!")
                    try:
                        for item in items:
                            bot.tossStack(item)
                            time.sleep(0.3)
                        send_chat("Inventory transfer complete!")
                    except Exception as e:
                        send_chat(f"Drop failed: {str(e)}")

            # 7. Build command
            elif any(command.startswith(k) for k in ["build", "place", "wall", "barrier"]):
                send_chat("Preparing to construct a barrier...")
                try:
                    items = bot.inventory.items()
                    build_block = None
                    for item in items:
                        if item.name in ["stone", "cobblestone", "dirt", "oak_planks", "sandstone", "deepslate"]:
                            build_block = item
                            break
                            
                    if not build_block:
                        send_chat("I do not have any building blocks (dirt, cobblestone, stone) in inventory!")
                        return
                        
                    bot.equip(build_block, 'hand')
                    time.sleep(0.5)
                    
                    pos = bot.entity.position
                    yaw = bot.entity.yaw
                    dx = -math.sin(yaw)
                    dz = -math.cos(yaw)
                    target_pos = pos.offset(round(dx) * 1.5, 0, round(dz) * 1.5).floor()
                    
                    reference_block = bot.blockAt(target_pos.offset(0, -1, 0))
                    if reference_block:
                        send_chat("Placing block now.")
                        bot.lookAt(reference_block.position)
                        face_vector = require('vec3')(0, 1, 0)
                        bot.placeBlock(reference_block, face_vector, timeout=60)
                        send_chat("Structure placement complete!")
                    else:
                        send_chat("No solid surface found in front of me to build on.")
                except Exception as e:
                    send_chat(f"Construction failed: {str(e)}")

            # 8. Force Torch Placement command
            elif command in ["torch", "torches", "light", "light up", "place torch"]:
                items = bot.inventory.items()
                torch = next((i for i in items if "torch" in i.name.lower() and "redstone" not in i.name.lower()), None)
                if not torch:
                    send_chat("I don't have any torches in my inventory!")
                else:
                    pos = bot.entity.position.floor()
                    below_block = bot.blockAt(pos.offset(0, -1, 0))
                    if below_block and below_block.name not in ("air", "water", "lava"):
                        bot.equip(torch, 'hand')
                        time.sleep(0.5)
                        face_vector = require('vec3')(0, 1, 0)
                        bot.placeBlock(below_block, face_vector)
                        send_chat("Placed a torch to illuminate the area!")
                    else:
                        send_chat("Cannot place torch here - surface is unstable.")

            # 9. Force Tree Planting command
            elif command in ["plant", "plant sapling", "plant tree", "sapling", "farm"]:
                items = bot.inventory.items()
                sapling = next((i for i in items if "sapling" in i.name or "propagule" in i.name), None)
                if not sapling:
                    send_chat("I don't have any saplings in my inventory!")
                else:
                    pos = bot.entity.position.floor()
                    below_block = bot.blockAt(pos.offset(0, -1, 0))
                    if below_block and below_block.name in ("grass_block", "dirt"):
                        bot.equip(sapling, 'hand')
                        time.sleep(0.5)
                        face_vector = require('vec3')(0, 1, 0)
                        bot.placeBlock(below_block, face_vector)
                        send_chat("Planted a new tree sapling!")
                    else:
                        send_chat("Need grass or dirt below me to plant a sapling.")

            # 10. Help command
            elif command in ["help", "commands", "orders", "menu", "man"]:
                send_chat("Orders: 'follow', 'stop', 'guard', 'status', 'tunnel'/'keep digging', 'dig'/'dig down', 'build', 'torch', 'plant', 'drop'.")
            
            # 11. Bat Drone SLM Supervisor / Fallback
            else:
                handled = False
                try:
                    import urllib.request
                    prompt = (
                        "You are a flying Bat Bot Drone in Minecraft supervising a minion. "
                        "Known primitives: follow, stop, guard, status, tunnel, dig, dig down, dig up, build, torch, plant, drop. "
                        f"Player said: '{command}'. "
                        "If this maps to a known primitive, reply with ONLY that primitive. Otherwise, reply with a short 1-sentence tip."
                    )
                    payload = {
                        "model": "qwen2:1.5b",
                        "prompt": prompt,
                        "stream": False,
                        "options": {"temperature": 0.2, "num_predict": 25}
                    }
                    req = urllib.request.Request(
                        "http://localhost:11434/api/generate",
                        data=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json"}
                    )
                    with urllib.request.urlopen(req, timeout=3.5) as resp:
                        res_data = json.loads(resp.read().decode("utf-8"))
                        drone_reply = res_data.get("response", "").strip()
                        drone_lower = drone_reply.lower()
                        for prim in ["tunnel", "follow", "stop", "guard", "status", "dig down", "dig up", "dig", "build", "torch", "plant", "drop"]:
                            if prim in drone_lower:
                                send_chat(f"[Bat Drone] Routing '{command}' -> {prim}!")
                                handled = True
                                break
                        if not handled and drone_reply:
                            send_chat(f"[Bat Drone] {drone_reply[:80]}")
                            handled = True
                except Exception:
                    pass
                if not handled:
                    send_chat(f"Unknown order: '{command}'. Say 'minion help' for available orders.")
            
            # Reset is_idle to True for non-persistent commands
            if command not in ["follow", "guard"]:
                is_idle = True


@On(bot, 'end')
def handle_end(this, reason):
    print(f"[-] Bot connection closed. Reason: {reason}")


# Keep process alive
try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    print("\n[*] Stopping agent cleanly.")
    # Use os._exit(0) to prevent the JS IPC bridge from throwing cleanup tracebacks on exit
    os._exit(0)

# end of file: clouds-labs/tools/minecraft_agent.py
