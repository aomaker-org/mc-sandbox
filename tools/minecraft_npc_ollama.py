# Path: clouds-labs/tools/minecraft_npc_ollama.py
# Python script to parse Minecraft server logs and respond as an AI NPC via Ollama
# Includes Short-term Context Memory and Long-term Fact Extraction

import os
import re
import sys
import json
import time
import signal
import requests
import subprocess

# Import Talos Rule compiler
sys.path.append("/opt/minecraft/services/brain")
sys.path.append(
    os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "services/brain",
    )
)
try:
    from talos_rules import compile_intent
except ImportError:
    compile_intent = None

try:
    from memory_manager import MemoryManager
except ImportError:
    MemoryManager = None


def execute_talos_macro(player_name, payload):
    """Translates Talos compiled macro payload into RCON commands."""
    action = payload.get("action")
    if action == "build_perimeter":
        mat = payload.get("material", "minecraft:iron_bars")
        rad = payload.get("radius", 2)
        # Use fill outline to create a hollow cage around the player
        cmd = (
            f"execute at {player_name} run fill "
            f"~-{rad} ~ ~-{rad} ~+{rad} ~+2 ~+{rad} {mat} outline"
        )
        print(f"[+] Talos executing perimeter build: {cmd}")
        send_rcon_command(cmd)
        send_rcon_command(
            f"tellraw @a {{\"text\":\"<Talos> Clank! Built a perimeter "
            f"cage of {mat} around you!\",\"color\":\"gold\"}}"
        )
    elif action == "gather_and_craft":
        target = payload.get("recipe", "minecraft:turtle_helmet")
        cmd = f"give {player_name} {target}"
        print(f"[+] Talos executing gather and craft: {cmd}")
        send_rcon_command(cmd)
        send_rcon_command(
            f"tellraw @a {{\"text\":\"<Talos> Scurry! Gathered scutes "
            f"and crafted {target}!\",\"color\":\"gold\"}}"
        )
    elif action == "apply_potion":
        pot = payload.get("potion", "minecraft:turtle_master")
        cmd = (
            f"execute at {player_name} run effect give "
            f"@e[type=iron_golem,limit=5,distance=..15] resistance 30 2"
        )
        print(f"[+] Talos executing potion buff: {cmd}")
        send_rcon_command(cmd)
        send_rcon_command(
            f"tellraw @a {{\"text\":\"<Talos> Splash! Infused nearby "
            f"Golems with {pot} resistance!\",\"color\":\"gold\"}}"
        )
    elif action == "redstone_trap":
        cmd = f"execute at {player_name} run setblock ~ ~ ~ oak_trapdoor keep"
        print(f"[+] Talos executing trap placement: {cmd}")
        send_rcon_command(cmd)
        send_rcon_command(
            f"tellraw @a {{\"text\":\"<Talos> Click! Armed redstone "
            f"trapdoors!\",\"color\":\"gold\"}}"
        )


# Log file path resolution for baremetal fg26 and OCI VM
def _resolve_log_path():
    env_path = os.environ.get("MINECRAFT_LOG_PATH")
    if env_path and os.path.exists(env_path):
        return env_path
    candidates = [
        "/home/fekerr/srv/minecraft/purpur/logs/latest.log",
        "/opt/minecraft/purpur/logs/latest.log",
        os.path.expanduser("~/srv/minecraft/purpur/logs/latest.log"),
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return candidates[0]

LOG_FILE_PATH = _resolve_log_path()

def _resolve_memories_path():
    env_mem = os.environ.get("MINECRAFT_MEMORIES_PATH")
    if env_mem and (os.path.exists(env_mem) or os.access(os.path.dirname(env_mem) or ".", os.W_OK)):
        return env_mem
    primary = "/opt/minecraft/tools/npc_memories.json"
    parent_dir = os.path.dirname(primary)
    if os.path.exists(primary) or (os.path.exists(parent_dir) and os.access(parent_dir, os.W_OK)):
        return primary
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "npc_memories.json")

MEMORIES_FILE_PATH = _resolve_memories_path()
try:
    memory_mgr = MemoryManager(MEMORIES_FILE_PATH) if MemoryManager else None
except Exception as _e:
    memory_mgr = None

def log_in_game_issue(player_name, issue_content):
    """Logs in-game bug reports and unhandled intent failures for AI review."""
    from datetime import datetime
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = f"[{timestamp}] [{player_name}] {issue_content}\n"
    
    primary_log = "/opt/minecraft/purpur/logs/in-game-issues.log"
    fallback_log = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "logs", "in-game-issues.log"
    )
    target_log = primary_log if os.path.exists(os.path.dirname(primary_log)) else fallback_log
    try:
        os.makedirs(os.path.dirname(target_log), exist_ok=True)
        with open(target_log, "a", encoding="utf-8") as f:
            f.write(entry)
        print(f"[+] In-game issue recorded in {target_log}: '{issue_content}'")
    except Exception as err:
        print(f"[-] Failed to write to issue log: {err}", file=sys.stderr)

# NPC Settings
NPC_NAME = os.environ.get("NPC_NAME", "Merlin")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/chat")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2:1.5b")  # Resource-safe model
SHOW_META = os.environ.get("MERLIN_SHOW_META", "true").lower() in ["true", "1", "yes"]
ALLOWED_COMMANDS = ["time set", "gamemode", "weather", "summon", "tp"]

# Dictionary mapping friendly item names to official Minecraft namespace IDs
ITEM_MAPPING = {
    "steak": "cooked_beef",
    "gold": "gold_ingot",
    "iron": "iron_ingot",
    "wood": "oak_log",
    "stone": "stone",
    "coal": "coal",
    "emerald": "emerald",
    "sword": "iron_sword",
    "pickaxe": "iron_pickaxe",
    "axe": "iron_axe",
    "shovel": "iron_shovel",
}

SYSTEM_PROMPT = """You are Merlin, a wise wizard NPC in a Minecraft world. Keep replies short (1-2 sentences) and magical.

You MUST use this format:
[REASONING]
<brief thoughts>
[REPLY]
<character dialogue> [CMD: <command>] or [GIVE: <item>]

Rules for magic commands:
- If player asks for food/items, you MUST append '[GIVE: <item>]' to your [REPLY]. (Valid items: steak, diamond, cookie, stick, bread, golden_apple). E.g. '[GIVE: steak]'
- If player asks to teleport/bring their minion, you MUST append '[CMD: tp Minion_<Player> <Player>]' to your [REPLY]. E.g. '[CMD: tp Minion_Gearek Gearek]'
- If player asks to save a location, you MUST append '[CMD: save_location <name>]' to your [REPLY]. E.g. '[CMD: save_location lobby]'
- If player asks to change time/weather, append '[CMD: time set day]' or '[CMD: weather clear]' to your [REPLY].
- If player asks to send an email, mail, or dispatch an alert, you MUST append '[EMAIL: recipient | subject | body]' to your [REPLY]. E.g. '[EMAIL: admin@aomaker.org | System Alert | Golems are angry]'
- If player asks to free, relocate, or help a stuck entity near them (e.g. 'help the iron golem near me'), you MUST append '[CMD: free_entity <entity_type>]' to your [REPLY]. E.g. '[CMD: free_entity iron_golem]'

Example exchanges:
1. User: Merlin are you there?
Response:
[REASONING]
Player is greeting me.
[REPLY]
Indeed I am, traveler! What secrets do you seek?

2. User: merlin tp minion to me
Response:
[REASONING]
Player wants their minion teleported to them. I will execute the tp command.
[REPLY]
With a wave of my staff, your servant shall appear! [CMD: tp Minion_Gearek Gearek]

3. User: merlin give me food
Response:
[REASONING]
Player is hungry. I will give them steak.
[REPLY]
Partake in some cooked beef to restore your strength! [GIVE: steak]

4. User: merlin send an email to admin@aomaker.org subject Creepers body Creepers spotted near gateway
Response:
[REASONING]
Player wants to send an email to admin@aomaker.org. I will format the email tag.
[REPLY]
A spectral raven shall fly with your words to admin@aomaker.org! [EMAIL: admin@aomaker.org | Creepers | Creepers spotted near gateway]

5. User: merlin help the iron golem near me it is stuck
Response:
[REASONING]
Player wants to free a stuck iron golem near them. I will execute the free_entity command.
[REPLY]
Let the earth release its grip on the iron giant! [CMD: free_entity iron_golem]"""

# Regex to detect players messaging in game chat:
# Matches any chat line: [Not Secure] <Player> Message
CHAT_PATTERN = re.compile(r"\[Async Chat Thread.*INFO\]:(?:\s*\[Not Secure\])?\s*[\[<]([^\]>]+)[\]>]\s*(.*)", re.IGNORECASE)


def send_fake_mail(recipient, subject, body):
    """Sends a HTTP-based fake mail alert to the peer node."""
    import socket
    import urllib.request
    
    hostname = socket.gethostname().lower()
    # OCI gateway target is Azure (10.99.0.2), Azure target is OCI (10.99.0.1)
    if "gateway" in hostname or "oci" in hostname or "mc-sandbox-vm" in hostname:
        peer_ip = "10.99.0.2"
    else:
        peer_ip = "10.99.0.1"
        
    payload = {
        "sender": f"merlin@{hostname}",
        "recipient": recipient,
        "subject": subject,
        "body": body
    }
    
    url = f"http://{peer_ip}:8025/send"
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(
        url, data=data,
        headers={'Content-Type': 'application/json'},
        method='POST'
    )
    try:
        print(f"[+] Attempting fake mail delivery to {peer_ip}:8025/send...")
        with urllib.request.urlopen(req, timeout=5) as response:
            res_body = response.read().decode('utf-8')
            res_data = json.loads(res_body)
            return res_data.get("status") == "delivered"
    except Exception as e:
        print(f"[-] Email delivery failed to {peer_ip}: {str(e)}", file=sys.stderr)
        return False


def retrieve_fake_mail(recipient):
    """Retrieves HTTP-based fake mail for a given recipient from the peer node."""
    import socket
    import urllib.request
    
    hostname = socket.gethostname().lower()
    # OCI gateway target is Azure (10.99.0.2), Azure target is OCI (10.99.0.1)
    if "gateway" in hostname or "oci" in hostname or "mc-sandbox-vm" in hostname:
        peer_ip = "10.99.0.2"
    else:
        peer_ip = "10.99.0.1"
        
    url = f"http://{peer_ip}:8025/list?recipient={recipient}"
    try:
        print(f"[+] Attempting to retrieve fake mail from {peer_ip}:8025/list...")
        req = urllib.request.Request(url, method='GET')
        with urllib.request.urlopen(req, timeout=5) as response:
            res_body = response.read().decode('utf-8')
            return json.loads(res_body)
    except Exception as e:
        print(f"[-] Email retrieval failed from {peer_ip}: {str(e)}", file=sys.stderr)
        return []


def load_memories():
    """Loads long-term player memories and history from JSON file."""
    if memory_mgr:
        return memory_mgr.load_memories()
    if os.path.exists(MEMORIES_FILE_PATH):
        try:
            with open(MEMORIES_FILE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[-] Error reading memories file: {str(e)}", file=sys.stderr)
    return {}


def save_memories(memories):
    """Saves updated player memories and history to JSON file."""
    if memory_mgr:
        memory_mgr.save_memories(memories)
        return
    try:
        with open(MEMORIES_FILE_PATH, "w", encoding="utf-8") as f:
            json.dump(memories, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[-] Error writing memories file: {str(e)}", file=sys.stderr)


RCON_HOST = os.environ.get("RCON_HOST", "10.99.0.26")
RCON_PORT = int(os.environ.get("RCON_PORT", "25575"))
RCON_PASS = os.environ.get("RCON_PASSWORD", "0519bd4786696ecaa3d95ff1")


def _execute_rcon_tcp(command, host=None, port=None, password=None):
    """Executes a command via native TCP Minecraft RCON socket."""
    import socket
    import struct

    h = host or RCON_HOST
    p = port or RCON_PORT
    pw = password or RCON_PASS

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(4.0)
    try:
        s.connect((h, p))
        # Auth packet: type 3 (SERVERDATA_AUTH)
        auth_pkg = (
            struct.pack("<iii", 14 + len(pw) - 4, 1, 3)
            + pw.encode("utf-8")
            + b"\x00\x00"
        )
        s.sendall(auth_pkg)
        resp = s.recv(4096)
        if len(resp) < 12:
            return None
        length, req_id, p_type = struct.unpack("<iii", resp[:12])
        if req_id == -1:
            print(f"[-] RCON TCP Authentication failed to {h}:{p}", file=sys.stderr)
            return None

        # Command packet: type 2 (SERVERDATA_EXECCOMMAND)
        cmd_pkg = (
            struct.pack("<iii", 14 + len(command) - 4, 2, 2)
            + command.encode("utf-8")
            + b"\x00\x00"
        )
        s.sendall(cmd_pkg)
        resp = s.recv(4096)
        if len(resp) >= 12:
            return resp[12:-2].decode("utf-8", errors="ignore").strip()
        return ""
    finally:
        s.close()


def send_rcon_command(command):
    """Executes a command inside the Purpur container using RCON."""
    try:
        res = _execute_rcon_tcp(command)
        if res is not None:
            return
    except Exception:
        pass

    # Fallback to docker / compose execution
    compose_fg26 = "/home/fekerr/srv/minecraft/compose.yaml"
    compose_oci = "/opt/minecraft/compose.yaml"
    docker_candidates = [
        ["sg", "docker", "-c", f"docker exec minecraft-purpur-1 rcon-cli '{command}'"],
        ["docker", "exec", "minecraft-purpur-1", "rcon-cli", command],
        ["docker", "compose", "-f", compose_fg26, "exec", "-T", "purpur", "rcon-cli", command],
        ["sudo", "docker", "compose", "-f", compose_oci, "exec", "-T", "purpur", "rcon-cli", command],
    ]
    for rcon_cmd in docker_candidates:
        try:
            subprocess.run(rcon_cmd, capture_output=True, text=True, check=True)
            return
        except Exception:
            continue
    print(f"[-] RCON Execution Error across all dispatch backends for: {command}", file=sys.stderr)


def get_rcon_output(command):
    """Executes a command inside the Purpur container using RCON and returns the output."""
    try:
        res = _execute_rcon_tcp(command)
        if res is not None:
            return res
    except Exception:
        pass

    # Fallback to docker / compose execution
    compose_fg26 = "/home/fekerr/srv/minecraft/compose.yaml"
    compose_oci = "/opt/minecraft/compose.yaml"
    docker_candidates = [
        ["sg", "docker", "-c", f"docker exec minecraft-purpur-1 rcon-cli '{command}'"],
        ["docker", "exec", "minecraft-purpur-1", "rcon-cli", command],
        ["docker", "compose", "-f", compose_fg26, "exec", "-T", "purpur", "rcon-cli", command],
        ["sudo", "docker", "compose", "-f", compose_oci, "exec", "-T", "purpur", "rcon-cli", command],
    ]
    for rcon_cmd in docker_candidates:
        try:
            proc = subprocess.run(rcon_cmd, capture_output=True, text=True, check=True)
            return proc.stdout.strip()
        except Exception:
            continue
    return ""


def resolve_player_minion(player_name):
    """Resolves the active in-game minion username for a given player."""
    candidates = [
        f"Minion_{player_name}1",
        f"Minion_{player_name}",
    ]
    pl = player_name.lower()
    if pl.startswith("henry"):
        candidates.extend(["Minion_Henry1", "Minion_Henry"])
    elif pl.startswith("flying") or pl.startswith("flip"):
        candidates.extend(["Minion_Flip1", "Minion_Flip"])
    elif pl.startswith("gearek"):
        candidates.extend(["Minion_Gearek1", "Minion_Gearek"])

    try:
        online = get_rcon_output("list")
        for c in candidates:
            if c.lower() in online.lower():
                return c
    except Exception:
        pass
    return candidates[0]


def extract_new_facts(player_name, message, assistant_reply):
    """Asks Ollama to extract new long-term facts about the player from the dialogue exchange."""
    extractor_prompt = (
        f"Analyze this conversation exchange between player '{player_name}' and wizard 'Merlin'. "
        f"Identify and extract any new permanent facts about player '{player_name}' (e.g. preferences, "
        f"current actions, locations, wants). Avoid generic comments or greetings.\n"
        f"Player: {message}\n"
        f"Merlin: {assistant_reply}\n\n"
        f"Return ONLY a flat list of new facts as simple bullet points (e.g. '* Wants some steak', '* Prefers diamonds'), "
        f"or return 'None' if no new permanent facts are disclosed. Do not write introductory text."
    )
    
    payload = {
        "model": OLLAMA_MODEL,
        "messages": [
            {"role": "system", "content": "You are a factual summary engine."},
            {"role": "user", "content": extractor_prompt}
        ],
        "stream": False
    }
    
    try:
        response = requests.post(OLLAMA_URL, json=payload, timeout=15)
        response.raise_for_status()
        result = response.json()["message"]["content"].strip()
        
        # Parse extracted facts
        new_facts = []
        if "none" not in result.lower():
            for line in result.split("\n"):
                line = line.strip().lstrip("*-• ").strip()
                if line:
                    new_facts.append(line)
        return new_facts
    except Exception as e:
        print(f"[-] Fact extraction failed: {str(e)}", file=sys.stderr)
        return []


def query_ollama(player_name, message, player_profile, global_locations):
    """Queries Ollama, passing short-term history, injecting facts, and saved locations."""
    
    # 1. Fetch long-term facts
    facts = player_profile.get("facts", [])
    history = player_profile.get("history", [])
    
    # Inject facts and locations into system prompt
    custom_system_prompt = SYSTEM_PROMPT
    if facts:
        facts_str = "\n".join(f"- {fact}" for fact in facts)
        custom_system_prompt += f"\n\nHere are long-term facts you remember about player {player_name}:\n{facts_str}"

    if global_locations:
        locs_str = "\n".join(f"- '{name}': {coords[0]:.1f} {coords[1]:.1f} {coords[2]:.1f}" for name, coords in global_locations.items())
        custom_system_prompt += f"\n\nHere are the saved teleport locations currently registered in this world:\n{locs_str}"

    # 2. Build the messages queue
    messages = [{"role": "system", "content": custom_system_prompt}]
    
    # Append last 5 exchanges (10 messages) of context history
    for exchange in history[-5:]:
        messages.append({"role": "user", "content": exchange["user"]})
        messages.append({"role": "assistant", "content": exchange["assistant"]})
        
    # Append the current prompt
    messages.append({"role": "user", "content": f"Message from player {player_name}: {message}"})
    
    payload = {
        "model": OLLAMA_MODEL,
        "messages": messages,
        "stream": False
    }
    
    import time
    start_time = time.time()
    try:
        response = requests.post(OLLAMA_URL, json=payload, timeout=120)
        response.raise_for_status()
        resp_json = response.json()
        duration = time.time() - start_time
        
        # Parse Ollama internal telemetry metrics (nanoseconds converted to standard units)
        total_ns = resp_json.get("total_duration", 0)
        load_ns = resp_json.get("load_duration", 0)
        prompt_eval_ns = resp_json.get("prompt_eval_duration", 0)
        prompt_eval_tokens = resp_json.get("prompt_eval_count", 0)
        eval_ns = resp_json.get("eval_duration", 0)
        eval_tokens = resp_json.get("eval_count", 0)
        speed = eval_tokens / (eval_ns / 1e9) if eval_ns > 0 else 0.0
        
        print(f"[telemetry] Ollama API response received in {duration:.2f} seconds.")
        print(f"[telemetry] Metrics: Total={total_ns/1e9:.2f}s | "
              f"Load={load_ns/1e6:.1f}ms | "
              f"PromptEval={prompt_eval_ns/1e9:.2f}s ({prompt_eval_tokens} tokens) | "
              f"Generation={eval_ns/1e9:.2f}s ({eval_tokens} tokens) | "
              f"Speed={speed:.1f} tok/s")
              
        telemetry = {
            "duration": duration,
            "speed": speed,
            "total_s": total_ns / 1e9,
            "eval_s": eval_ns / 1e9,
            "prompt_eval_tokens": prompt_eval_tokens,
            "eval_tokens": eval_tokens,
        }
        raw_content = resp_json["message"]["content"].strip()
        if "is awaiting" in raw_content or "message from" in raw_content and "Merlin" in raw_content:
            raw_content = "By the arcane arts, I hear your call, traveler!"
        return raw_content, telemetry
    except Exception as e:
        duration = time.time() - start_time
        print(f"[-] Ollama query failure after {duration:.2f} seconds: {str(e)}", file=sys.stderr)
        return "I feel a disturbance in the mana flow... (API Error)", {"duration": duration, "speed": 0.0}


def monitor_logs():
    """Continuously monitors the log file, parsing for NPC mentions."""
    if not os.path.exists(LOG_FILE_PATH):
        print(f"[-] Target log file not found at: {LOG_FILE_PATH}")
        print("Please verify Minecraft server is running and log path is correct.")
        sys.exit(1)

    print(f"[*] Monitoring {LOG_FILE_PATH} for chats to '{NPC_NAME}'...")
    
    memories = load_memories()

    # Open file and seek to the end
    f = open(LOG_FILE_PATH, "r", encoding="utf-8", errors="ignore")
    f.seek(0, os.SEEK_END)
    last_inode = os.stat(LOG_FILE_PATH).st_ino
    
    while True:
        # Check if file was rotated or truncated
        if os.path.exists(LOG_FILE_PATH):
            try:
                current_stat = os.stat(LOG_FILE_PATH)
                if current_stat.st_ino != last_inode or current_stat.st_size < f.tell():
                    print("[*] Log file rotation detected. Reopening latest.log...")
                    f.close()
                    f = open(LOG_FILE_PATH, "r", encoding="utf-8", errors="ignore")
                    last_inode = current_stat.st_ino
            except Exception as e:
                # Handle temporary file locking/access delay on container recreate
                print(f"[*] Accessing log file failed temporarily: {str(e)}")
                time.sleep(1)
                continue
        
        line = f.readline()
        if not line:
            time.sleep(0.5)
            continue
            
        # Check for matches
        match = CHAT_PATTERN.search(line)
        if match:
            player_name = match.group(1).strip()
            message = match.group(2).strip()
            
            # Skip messages sent by Merlin himself or the bot to avoid self-talk loops
            if player_name.lower() in [NPC_NAME.lower(), "merlin", "merlin1", "minionagent", "talos"]:
                continue

            msg_lower = message.lower()
            is_merlin = "merlin" in msg_lower
            is_talos = "talos" in msg_lower
            is_spellbook = any(k in msg_lower for k in ["spellbook", "spell book"])

            # Only respond to messages that mention "merlin", "talos", or "spellbook"
            if not (is_merlin or is_talos or is_spellbook):
                continue

            print(f"[+] Player '{player_name}' says: '{message}'")

            # Clean message text without bot identifiers or polite particles
            clean_query = re.sub(
                r"(?i)\b(merlin|merlin1|talos|please|can\s+you|could\s+you)\b",
                "",
                message
            ).strip(" :,!?")

            # 1. Check if this is a manual sync command
            if any(kw in msg_lower for kw in ["sync", "backup logs"]):
                print(f"[+] Player '{player_name}' triggered manual logs sync.")
                sync_script = "/opt/minecraft/tools/sync_session_logs.py"
                if not os.path.exists(sync_script):
                    sync_script = os.path.join(
                        os.path.dirname(os.path.abspath(__file__)),
                        "sync_session_logs.py"
                    )
                cmd = [sys.executable, sync_script, "--quiet"]
                try:
                    subprocess.Popen(cmd, preexec_fn=os.setpgrp)
                    send_rcon_command(
                        f"tellraw @a {{\"text\":\"[Merlin] Session logs and telemetry synced to Google Drive.\",\"color\":\"gold\"}}"
                    )
                except Exception as e:
                    print(f"[-] Failed to spawn sync_session_logs: {e}", file=sys.stderr)
                continue

            # 2. Check if this is a Talos automaton macro or direct trigger
            talos_direct_keywords = [
                "buff golem", "buff golems", "build perimeter", "cage",
                "harvest scute", "gather scute", "scute hoard",
                "redstone trap", "breeze trap"
            ]
            if compile_intent and (is_talos or any(kw in msg_lower for kw in talos_direct_keywords)):
                db_path = "/opt/minecraft/services/brain/knowledge.db"
                if not os.path.exists(db_path):
                    db_path = os.path.join(
                        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "services/brain", "knowledge.db"
                    )
                payload, telemetry = compile_intent(clean_query if clean_query else message, db_path)
                if payload and payload.get("action") not in ("help", "error", "custom"):
                    send_rcon_command(
                        f"tellraw @a {{\"text\":\"<Talos> Clank! Engaging automaton gears for '{clean_query}'!\",\"color\":\"gold\"}}"
                    )
                    execute_talos_macro(player_name, payload)
                    continue
                elif is_talos and payload and payload.get("action") == "help":
                    send_rcon_command(
                        f"tellraw {player_name} {{\"text\":\"=== 🤖 Talos Automaton Manual ===\",\"color\":\"gold\",\"bold\":true}}"
                    )
                    send_rcon_command(
                        f"tellraw {player_name} [\"\",{{\"text\":\"  • Cage: \",\"color\":\"gray\"}},{{\"text\":\"'talos build perimeter' / 'cage'\",\"color\":\"aqua\"}}]"
                    )
                    send_rcon_command(
                        f"tellraw {player_name} [\"\",{{\"text\":\"  • Buff: \",\"color\":\"gray\"}},{{\"text\":\"'talos buff golem'\",\"color\":\"aqua\"}}]"
                    )
                    send_rcon_command(
                        f"tellraw {player_name} [\"\",{{\"text\":\"  • Traps: \",\"color\":\"gray\"}},{{\"text\":\"'talos redstone trap'\",\"color\":\"aqua\"}}]"
                    )
                    send_rcon_command(
                        f"tellraw {player_name} [\"\",{{\"text\":\"  • Harvest: \",\"color\":\"gray\"}},{{\"text\":\"'talos harvest scutes'\",\"color\":\"aqua\"}}]"
                    )
                    continue

            # 3. Check for golem forgiveness / calming spell
            forgive_triggers = [
                "forgive", "calm golem", "calm the golem", "calm golems",
                "soothe golem", "soothe the golem", "pacify golem",
                "reset golem", "stop golem anger", "unaggro golem",
                "un-aggro golem"
            ]
            if any(kw in msg_lower for kw in forgive_triggers):
                print(f"[+] Player '{player_name}' requested golem forgiveness.")
                cmd_time = (
                    f"execute at {player_name} run data modify entity "
                    f"@e[type=iron_golem,limit=5,distance=..25] AngerTime set value 0"
                )
                cmd_target = (
                    f"execute at {player_name} run data modify entity "
                    f"@e[type=iron_golem,limit=5,distance=..25] AngryAt set value []"
                )
                send_rcon_command(cmd_time)
                send_rcon_command(cmd_target)
                send_rcon_command(
                    f"tellraw @a {{\"text\":\"<{NPC_NAME}> The Iron Golems' anger is washed away. You are forgiven, traveler.\",\"color\":\"gold\"}}"
                )
                continue

            # 4. Check if this is an issue/log/bug request
            if any(k in msg_lower for k in ["issue:", "log:", "bug:", "report:"]):
                issue_content = re.sub(
                    r"(?i).*(issue|log|bug|report):\s*", "", message
                ).strip()
                log_in_game_issue(player_name, issue_content)
                send_rcon_command(
                    f"tellraw @a {{\"text\":\"<{NPC_NAME}> I have inscribed that issue in my spellbook, traveler!\",\"color\":\"gold\"}}"
                )
                continue

            # 5. Check for Entity Rescue / Unstick Intent (CHECKED BEFORE GENERAL HELP)
            entity_rescue_keywords = ["free", "stuck", "unstick", "rescue", "relocate"]
            is_entity_rescue = (
                any(kw in msg_lower for kw in entity_rescue_keywords) or
                ("help" in msg_lower and any(ent in msg_lower for ent in ["golem", "villager", "horse", "minion", "allay", "npc", "entity", "wolf", "dog"]))
            )
            if is_entity_rescue:
                entity_type = "iron_golem"
                if "villager" in msg_lower:
                    entity_type = "villager"
                elif "minion" in msg_lower:
                    entity_type = resolve_player_minion(player_name)
                elif "horse" in msg_lower:
                    entity_type = "horse"
                elif "allay" in msg_lower:
                    entity_type = "allay"
                elif "wolf" in msg_lower or "dog" in msg_lower:
                    entity_type = "wolf"

                if entity_type.startswith("Minion_"):
                    rcon_tp_cmd = f"execute at {player_name} run tp {entity_type} {player_name}"
                    readable_name = "minion"
                else:
                    rcon_tp_cmd = (
                        f"execute at {player_name} run tp "
                        f"@e[type=minecraft:{entity_type},limit=1,sort=nearest,distance=..25] ~ ~1 ~"
                    )
                    readable_name = entity_type.replace("_", " ")

                print(f"[+] Executing entity rescue ({readable_name}): {rcon_tp_cmd}")
                send_rcon_command(rcon_tp_cmd)
                send_rcon_command(
                    f"tellraw @a {{\"text\":\"<{NPC_NAME}> By the powers of dislocation, I have freed the nearest {readable_name}!\",\"color\":\"gold\"}}"
                )
                continue

            # 6. Check if this is a general help request
            help_triggers = {"help", "commands", "spells", "spellbook", "guide", "man", "menu", "orders"}
            message_words = set(re.findall(r"\b\w+\b", msg_lower))
            if message_words.intersection(help_triggers):
                print(f"[+] Player '{player_name}' requested help/spellbook.")
                send_rcon_command(
                    f"tellraw {player_name} {{\"text\":\"=== ✨ Merlin & Talos Spellbook ✨ ===\",\"color\":\"gold\",\"bold\":true}}"
                )
                send_rcon_command(
                    f"tellraw {player_name} {{\"text\":\"🧙‍♂️ Merlin Spells:\",\"color\":\"yellow\",\"bold\":true}}"
                )
                send_rcon_command(
                    f"tellraw {player_name} [\"\",{{\"text\":\"  • Food/Items: \",\"color\":\"gray\"}},{{\"text\":\"'give me steak/cookie/bread'\",\"color\":\"light_purple\"}}]"
                )
                send_rcon_command(
                    f"tellraw {player_name} [\"\",{{\"text\":\"  • Teleport Minion: \",\"color\":\"gray\"}},{{\"text\":\"'tp minion to me' / 'bring minion'\",\"color\":\"light_purple\"}}]"
                )
                send_rcon_command(
                    f"tellraw {player_name} [\"\",{{\"text\":\"  • Waypoints: \",\"color\":\"gray\"}},{{\"text\":\"'save location <name>'\",\"color\":\"light_purple\"}}]"
                )
                send_rcon_command(
                    f"tellraw {player_name} [\"\",{{\"text\":\"  • Weather & Time: \",\"color\":\"gray\"}},{{\"text\":\"'set day' / 'weather clear'\",\"color\":\"light_purple\"}}]"
                )
                send_rcon_command(
                    f"tellraw {player_name} [\"\",{{\"text\":\"  • Free Stuck Golem: \",\"color\":\"gray\"}},{{\"text\":\"'help the iron golem' / 'free golem'\",\"color\":\"light_purple\"}}]"
                )
                send_rcon_command(
                    f"tellraw {player_name} [\"\",{{\"text\":\"  • Forgive Anger: \",\"color\":\"gray\"}},{{\"text\":\"'merlin forgive me' / 'calm golem'\",\"color\":\"light_purple\"}}]"
                )
                send_rcon_command(
                    f"tellraw {player_name} [\"\",{{\"text\":\"  • Email Alerts: \",\"color\":\"gray\"}},{{\"text\":\"'send email to <addr> subject <subj> body <body>'\",\"color\":\"light_purple\"}}]"
                )
                send_rcon_command(
                    f"tellraw {player_name} [\"\",{{\"text\":\"  • Read Email: \",\"color\":\"gray\"}},{{\"text\":\"'check email' / 'read mail'\",\"color\":\"light_purple\"}}]"
                )
                send_rcon_command(
                    f"tellraw {player_name} [\"\",{{\"text\":\"  • Log Issue: \",\"color\":\"gray\"}},{{\"text\":\"'issue: <message>'\",\"color\":\"light_purple\"}}]"
                )
                send_rcon_command(
                    f"tellraw {player_name} {{\"text\":\"🤖 Talos Automation:\",\"color\":\"yellow\",\"bold\":true}}"
                )
                send_rcon_command(
                    f"tellraw {player_name} [\"\",{{\"text\":\"  • Build Cage: \",\"color\":\"gray\"}},{{\"text\":\"'talos build perimeter' / 'cage'\",\"color\":\"aqua\"}}]"
                )
                send_rcon_command(
                    f"tellraw {player_name} [\"\",{{\"text\":\"  • Buff Golems: \",\"color\":\"gray\"}},{{\"text\":\"'talos buff golem'\",\"color\":\"aqua\"}}]"
                )
                send_rcon_command(
                    f"tellraw {player_name} [\"\",{{\"text\":\"  • Trapdoors: \",\"color\":\"gray\"}},{{\"text\":\"'talos redstone trap'\",\"color\":\"aqua\"}}]"
                )
                send_rcon_command(
                    f"tellraw {player_name} [\"\",{{\"text\":\"  • Harvest Scutes: \",\"color\":\"gray\"}},{{\"text\":\"'talos harvest scutes'\",\"color\":\"aqua\"}}]"
                )
                continue

            # 7. Check if this is a mail check request
            if any(kw in msg_lower for kw in ["check mail", "check email", "read mail", "read email"]):
                print(f"[+] Player '{player_name}' requested email check.")
                emails = retrieve_fake_mail(player_name)
                
                if not emails:
                    send_rcon_command(
                        f"tellraw {player_name} {{\"text\":\"<{NPC_NAME}> Your mailbox is empty, traveler!\",\"color\":\"gold\"}}"
                    )
                else:
                    send_rcon_command(
                        f"tellraw {player_name} {{\"text\":\"=== 📬 Your Mailbox ({len(emails)} Messages) ===\",\"color\":\"gold\",\"bold\":true}}"
                    )
                    for idx, m in enumerate(emails[-5:], start=1):
                        send_rcon_command(
                            f"tellraw {player_name} [\"\",{{\"text\":\"{idx}. From: \",\"color\":\"gray\"}},{{\"text\":\"{m.get('sender')}\",\"color\":\"yellow\"}},{{\"text\":\" | Subj: \",\"color\":\"gray\"}},{{\"text\":\"{m.get('subject')}\",\"color\":\"aqua\"}}]"
                        )
                        body_lines = m.get('body', '').split('\n')
                        for bline in body_lines[:3]:
                            if bline.strip():
                                send_rcon_command(
                                    f"tellraw {player_name} {{\"text\":\"   {bline}\",\"color\":\"white\"}}"
                                )
                        if len(body_lines) > 3:
                            send_rcon_command(
                                f"tellraw {player_name} {{\"text\":\"   ...\",\"color\":\"gray\",\"italic\":true}}"
                            )
                continue

            # 8. Fast-Paths for common deterministic spells (Minion TP, Weather/Time, Food)
            if any(kw in msg_lower for kw in ["tp minion", "bring minion", "bring my minion", "summon minion", "teleport minion", "call minion"]):
                minion_bot = resolve_player_minion(player_name)
                rcon_tp_cmd = f"execute at {player_name} run tp {minion_bot} {player_name}"
                print(f"[+] Fast-path teleport minion: {rcon_tp_cmd}")
                send_rcon_command(rcon_tp_cmd)
                send_rcon_command(
                    f"tellraw @a {{\"text\":\"<{NPC_NAME}> With a wave of my staff, your minion appears!\",\"color\":\"gold\"}}"
                )
                continue

            if any(kw in msg_lower for kw in ["clear weather", "weather clear", "clear sky", "clear skies", "stop rain"]):
                send_rcon_command("weather clear")
                send_rcon_command(
                    f"tellraw @a {{\"text\":\"<{NPC_NAME}> I banish the storm clouds! Let clear skies shine.\",\"color\":\"gold\"}}"
                )
                continue

            if any(kw in msg_lower for kw in ["set day", "make day", "daytime", "time day", "sunup"]):
                send_rcon_command("time set day")
                send_rcon_command(
                    f"tellraw @a {{\"text\":\"<{NPC_NAME}> Let the morning sun illuminate our realm!\",\"color\":\"gold\"}}"
                )
                continue

            if any(kw in msg_lower for kw in ["set night", "make night", "nighttime", "time night", "sundown"]):
                send_rcon_command("time set night")
                send_rcon_command(
                    f"tellraw @a {{\"text\":\"<{NPC_NAME}> The shadows fall as night descends upon the realm.\",\"color\":\"gold\"}}"
                )
                continue

            if any(kw in msg_lower for kw in ["torch", "torches", "light the way", "illuminate", "light"]):
                send_rcon_command(f"give {player_name} torch 16")
                send_rcon_command(
                    f"tellraw @a {{\"text\":\"<{NPC_NAME}> Fiat lux! May these torches guide your path in the dark!\",\"color\":\"gold\"}}"
                )
                continue

            if any(kw in msg_lower for kw in ["cookie", "cookies"]):
                send_rcon_command(f"give {player_name} cookie 4")
                send_rcon_command(
                    f"tellraw @a {{\"text\":\"<{NPC_NAME}> Freshly baked from the mystic oven—enjoy these cookies!\",\"color\":\"gold\"}}"
                )
                continue

            if any(kw in msg_lower for kw in ["bucket", "buckets"]):
                send_rcon_command(f"give {player_name} bucket 2")
                send_rcon_command(
                    f"tellraw @a {{\"text\":\"<{NPC_NAME}> Take these iron buckets for your adventures!\",\"color\":\"gold\"}}"
                )
                continue

            if any(kw in msg_lower for kw in ["pickaxe"]):
                send_rcon_command(f"give {player_name} iron_pickaxe 1")
                send_rcon_command(
                    f"tellraw @a {{\"text\":\"<{NPC_NAME}> Here is an iron pickaxe to shape the earth!\",\"color\":\"gold\"}}"
                )
                continue

            if any(kw in msg_lower for kw in ["give steak", "give food", "feed me", "feed us", "give me food", "give me steak"]):
                send_rcon_command(f"give {player_name} cooked_beef 4")
                send_rcon_command(
                    f"tellraw @a {{\"text\":\"<{NPC_NAME}> Partake in these hearty steaks to restore your strength!\",\"color\":\"gold\"}}"
                )
                continue
            
            # Retrieve or initialize player profile
            if player_name not in memories:
                memories[player_name] = {"facts": [], "history": []}
            profile = memories[player_name]
            
            # Fetch AI response using profile (long-term facts + history + global locations)
            global_locations = memories.get("global_locations", {})
            response, tele = query_ollama(player_name, message, profile, global_locations)
            
            # Parse reasoning and reply sections
            reasoning_match = re.search(r"\[REASONING\]\s*(.*?)\s*(?=\[REPLY\]|$)", response, re.DOTALL | re.IGNORECASE)
            reply_match = re.search(r"\[REPLY\]\s*(.*)", response, re.DOTALL | re.IGNORECASE)
            
            reasoning = reasoning_match.group(1).strip() if reasoning_match else ""
            reply = reply_match.group(1).strip() if reply_match else response.strip()
            
            dur = tele.get("duration", 0.0)
            spd = tele.get("speed", 0.0)
            
            # Broadcast meta/reasoning if enabled
            if SHOW_META and reasoning:
                print(f"[+] {NPC_NAME}-M (Reasoning): '{reasoning}' ({dur:.2f}s | {spd:.1f} tok/s)")
                timing_str = f" ({dur:.2f}s | {spd:.1f} tok/s)" if dur > 0 else ""
                tellraw_meta = (
                    f"tellraw @a [\"\",{{\"text\":\"<{NPC_NAME}-M> \",\"color\":\"gray\",\"italic\":true}},"
                    f"{{\"text\":\"{reasoning}\",\"color\":\"dark_gray\",\"italic\":true}},"
                    f"{{\"text\":\"{timing_str}\",\"color\":\"dark_aqua\",\"italic\":true}}]"
                )
                send_rcon_command(tellraw_meta)

            # Check if Merlin decided to ignore the chat message
            if "[ignore]" in reply.lower():
                print(f"[debug] Merlin ignored message: '{message}'")
                continue
            
            # Parse for item grant tags [GIVE: item_id]
            give_match = re.search(r"\[GIVE[:\s]+([a-z0-9_:]+)\]", reply, re.IGNORECASE)
            item_granted = None
            if give_match:
                item_granted = give_match.group(1)
                # Strip the tag from the text reply so it stays clean in-game
                reply = re.sub(r"\[GIVE[:\s]+([a-z0-9_:]+)\]", "", reply, flags=re.IGNORECASE).strip()
                # Resolve to official Minecraft namespace ID
                item_id_mapped = ITEM_MAPPING.get(item_granted.lower(), item_granted)
                print(f"[+] Merlin grants {player_name} item: '{item_id_mapped}' (requested: '{item_granted}')")
                send_rcon_command(f"give {player_name} {item_id_mapped}")

            # Parse for email tags [EMAIL: recipient | subject | body]
            email_match = re.search(r"\[EMAIL[:\s]+([^|\]]+)\|([^|\]]+)\|(.*?)\]", reply, re.IGNORECASE)
            if email_match:
                recipient = email_match.group(1).strip()
                subject = email_match.group(2).strip()
                body = email_match.group(3).strip()
                # Strip the tag from the text reply so it stays clean in-game
                reply = re.sub(r"\[EMAIL[:\s]+([^|\]]+)\|([^|\]]+)\|(.*?)\]", "", reply, flags=re.IGNORECASE).strip()
                print(f"[+] Merlin sending fake mail to {recipient} with subject '{subject}'")
                
                success = send_fake_mail(recipient, subject, body)
                if success:
                    send_rcon_command(
                        f"tellraw @a {{\"text\":\"<{NPC_NAME}> A spectral raven has successfully delivered your message to {recipient}!\",\"color\":\"green\"}}"
                    )
                else:
                    send_rcon_command(
                        f"tellraw @a {{\"text\":\"<{NPC_NAME}> Alas! The spectral raven vanished in the nether ether; delivery failed.\",\"color\":\"red\"}}"
                    )

            # Parse for magic command tags [CMD: command]
            cmd_match = re.search(r"\[CMD[:\s]+(.*?)\]", reply, re.IGNORECASE)
            if cmd_match:
                raw_cmd = cmd_match.group(1).strip()
                raw_cmd_lower = raw_cmd.lower()
                # Strip command tag from text reply so it stays clean in-game
                reply = re.sub(r"\[CMD[:\s]+(.*?)\]", "", reply, flags=re.IGNORECASE).strip()
                
                # Check for save_location command
                if raw_cmd_lower.startswith("save_location"):
                    parts = raw_cmd.split()
                    if len(parts) >= 2:
                        loc_name = parts[1]
                        if len(parts) == 5:
                            try:
                                x = float(parts[2])
                                y = float(parts[3])
                                z = float(parts[4])
                                if "global_locations" not in memories:
                                    memories["global_locations"] = {}
                                memories["global_locations"][loc_name] = [x, y, z]
                                print(f"[+] Saved location '{loc_name}' at explicit coordinates: {x}, {y}, {z}")
                                save_memories(memories)
                                send_rcon_command(f"tellraw @a {{\"text\":\"<Merlin> I have bound the coordinates of '{loc_name}' to my memories at {x:.1f}, {y:.1f}, {z:.1f}!\",\"color\":\"gold\"}}")
                                # Place a waypoint sign
                                sign_nbt = f"{{front_text:{{messages:['{{\"text\":\"[Waypoint]\",\"color\":\"dark_blue\"}}','{{\"text\":\"{loc_name}\",\"color\":\"gold\"}}','{{\"text\":\"\"}}','{{\"text\":\"\"}}']}}}}"
                                send_rcon_command(f"setblock {int(x)} {int(y)} {int(z)} oak_sign{sign_nbt} keep")
                            except ValueError:
                                print(f"[-] Invalid coordinates in save_location: {raw_cmd}")
                        elif len(parts) == 2:
                            # Retrieve player position using RCON
                            rcon_output = get_rcon_output(f"data get entity {player_name} Pos")
                            pos_match = re.search(r"\[\s*(-?[0-9.]+)[df]?,\s*(-?[0-9.]+)[df]?,\s*(-?[0-9.]+)[df]?\s*\]", rcon_output)
                            if pos_match:
                                x = float(pos_match.group(1))
                                y = float(pos_match.group(2))
                                z = float(pos_match.group(3))
                                if "global_locations" not in memories:
                                    memories["global_locations"] = {}
                                memories["global_locations"][loc_name] = [x, y, z]
                                print(f"[+] Saved player {player_name} current position as '{loc_name}': {x}, {y}, {z}")
                                save_memories(memories)
                                send_rcon_command(f"tellraw @a {{\"text\":\"<Merlin> I have marked this location as '{loc_name}' in my wizard mind ({x:.1f}, {y:.1f}, {z:.1f})!\",\"color\":\"gold\"}}")
                                # Place a waypoint sign at the player's feet
                                sign_nbt = f"{{front_text:{{messages:['{{\"text\":\"[Waypoint]\",\"color\":\"dark_blue\"}}','{{\"text\":\"{loc_name}\",\"color\":\"gold\"}}','{{\"text\":\"\"}}','{{\"text\":\"\"}}']}}}}"
                                send_rcon_command(f"execute at {player_name} run setblock ~ ~ ~ oak_sign{sign_nbt} keep")
                            else:
                                print(f"[-] Failed to parse coordinates for player {player_name} from RCON: {rcon_output}")
                
                # Check for free_entity command
                elif raw_cmd_lower.startswith("free_entity"):
                    parts = raw_cmd.split()
                    entity_type = parts[1] if len(parts) >= 2 else "iron_golem"
                    if ":" not in entity_type:
                        entity_type = f"minecraft:{entity_type}"
                    
                    rcon_tp_cmd = f"execute at {player_name} run tp @e[type={entity_type},limit=1,sort=nearest,distance=..20] ~ ~1 ~"
                    print(f"[+] Executing free_entity: {rcon_tp_cmd}")
                    send_rcon_command(rcon_tp_cmd)
                    
                    readable_type = entity_type.replace("minecraft:", "").replace("_", " ")
                    send_rcon_command(
                        f"tellraw @a {{\"text\":\"<{NPC_NAME}> I have cast a dislocation spell to free the nearest {readable_type}!\",\"color\":\"gold\"}}"
                    )

                # Safe command whitelist check (prefix matches)
                elif any(raw_cmd_lower.startswith(prefix) for prefix in ALLOWED_COMMANDS):
                    final_cmd = raw_cmd
                    # Target the requesting player if command is a gamemode change without args
                    if raw_cmd_lower.startswith("gamemode") and len(raw_cmd.split()) == 2:
                        final_cmd = f"{raw_cmd} {player_name}"
                    # Execute summon command at requesting player coordinates
                    elif raw_cmd_lower.startswith("summon"):
                        final_cmd = f"execute at {player_name} run {raw_cmd}"
                    elif raw_cmd_lower.startswith("tp ") and "minion" in raw_cmd_lower:
                        minion_target = resolve_player_minion(player_name)
                        final_cmd = f"execute at {player_name} run tp {minion_target} {player_name}"
                    
                    print(f"[+] Merlin executes magic command: '{final_cmd}'")
                    send_rcon_command(final_cmd)
                else:
                    print(f"[-] Blocked unauthorized command execution attempt: '{raw_cmd}'")

            print(f"[+] {NPC_NAME} response: '{reply}' ({dur:.2f}s)")
            
            # Format tellraw for rich color outputs with latency telemetry badge in game
            latency_badge = f" ({dur:.2f}s)" if dur > 0 else ""
            escaped_reply = reply.replace('"', '\\"')
            tellraw_cmd = (
                f"tellraw @a [\"\",{{\"text\":\"<{NPC_NAME}> \",\"color\":\"gold\",\"bold\":true}},"
                f"{{\"text\":\"{escaped_reply}\",\"color\":\"gold\"}},"
                f"{{\"text\":\"{latency_badge}\",\"color\":\"dark_gray\",\"italic\":true}}]"
            )
            send_rcon_command(tellraw_cmd)
            
            # Update player profile history (only if query succeeded)
            if "disturbance in the mana flow" not in reply:
                profile["history"].append({"user": message, "assistant": reply})
                # Cap history at 20 entries to prevent files from ballooning
                if len(profile["history"]) > 20:
                    profile["history"].pop(0)

                # Extract and store new facts dynamically
                new_facts = extract_new_facts(player_name, message, reply)
                if new_facts:
                    for fact in new_facts:
                        if fact not in profile["facts"]:
                            print(f"[+] Extracted new fact about {player_name}: '{fact}'")
                            profile["facts"].append(fact)
                    # Keep facts list reasonably capped
                    if len(profile["facts"]) > 10:
                        profile["facts"].pop(0)
            else:
                log_in_game_issue(player_name, f"Ollama query/mana error on: '{message}'")

            # Persist updated memories to disk
            save_memories(memories)


if __name__ == "__main__":
    def sigterm_handler(signum, frame):
        print("\n[*] SIGTERM received. Shutting down NPC daemon gracefully...")
        sys.exit(0)

    signal.signal(signal.SIGTERM, sigterm_handler)

    try:
        monitor_logs()
    except KeyboardInterrupt:
        print("\n[*] KeyboardInterrupt received. Shutting down NPC daemon.")
        sys.exit(0)

# end of file: clouds-labs/tools/minecraft_npc_ollama.py
