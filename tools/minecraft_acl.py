#!/usr/bin/env python3
# Path: clouds-labs/tools/minecraft_acl.py
"""Player Access Control List (ACL) & Role Boundary Validator.

Loads player definitions and role boundaries from manifests/minecraft/player_acl.json
to govern bot interactions, RCON access, and token utilization budgets.
"""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import sys
from typing import Any, Optional

DEFAULT_MANIFEST_PATH = (
    Path(__file__).parent.parent / "manifests" / "minecraft" / "player_acl.json"
)


@dataclass
class RolePolicy:
    """Security policy definition for an ACL role."""

    name: str
    description: str
    can_issue_rcon: bool
    can_control_bot: bool
    can_trigger_llm: bool
    token_rate_limit_per_hour: int
    allowed_commands: list[str]
    canned_response: Optional[str] = None
    silent_ignore: bool = False


class MinecraftACL:
    """Evaluates player identity and role boundaries."""

    def __init__(self, manifest_path: Optional[Path] = None) -> None:
        self.manifest_path = manifest_path or DEFAULT_MANIFEST_PATH
        self.default_role: str = "guest"
        self.roles: dict[str, RolePolicy] = {}
        self.players: dict[str, str] = {}
        self.load_manifest()

    def load_manifest(self) -> None:
        """Load ACL rules from the declarative JSON manifest."""
        if not self.manifest_path.is_file():
            # Fallback to minimal secure defaults if manifest is missing
            self.default_role = "guest"
            self.roles = {
                "guest": RolePolicy(
                    name="guest",
                    description="Default unauthenticated guest",
                    can_issue_rcon=False,
                    can_control_bot=False,
                    can_trigger_llm=False,
                    token_rate_limit_per_hour=0,
                    allowed_commands=["help", "ping"],
                    canned_response="Access restricted by laboratory ACL.",
                )
            }
            return

        with open(self.manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        self.default_role = data.get("default_role", "guest")
        raw_roles = data.get("roles", {})
        for role_name, rdata in raw_roles.items():
            self.roles[role_name] = RolePolicy(
                name=role_name,
                description=rdata.get("description", ""),
                can_issue_rcon=rdata.get("can_issue_rcon", False),
                can_control_bot=rdata.get("can_control_bot", False),
                can_trigger_llm=rdata.get("can_trigger_llm", False),
                token_rate_limit_per_hour=rdata.get(
                    "token_rate_limit_per_hour", 0
                ),
                allowed_commands=rdata.get("allowed_commands", []),
                canned_response=rdata.get("canned_response"),
                silent_ignore=rdata.get("silent_ignore", False),
            )

        raw_players = data.get("players", {})
        for username, udata in raw_players.items():
            self.players[username.lower()] = udata.get(
                "role", self.default_role
            )

    def get_player_role(self, username: str) -> RolePolicy:
        """Resolve a username to its assigned RolePolicy."""
        clean_user = username.strip().lower()
        role_name = self.players.get(clean_user, self.default_role)
        return self.roles.get(role_name, self.roles[self.default_role])

    def authorize_command(
        self, username: str, command: str
    ) -> tuple[bool, str]:
        """Authorize a player command against role boundaries."""
        policy = self.get_player_role(username)

        if policy.silent_ignore:
            return False, "User blocked by ACL."

        if "*" in policy.allowed_commands:
            return True, f"Authorized as {policy.name}"

        clean_cmd = command.strip().lower()
        if clean_cmd in policy.allowed_commands:
            return True, f"Authorized as {policy.name}"

        if policy.canned_response:
            return False, policy.canned_response

        return (
            False,
            f"Permission denied for role '{policy.name}': command '{clean_cmd}' not allowed.",
        )


def main() -> None:
    """CLI testing helper for Minecraft ACL verification."""
    import argparse

    parser = argparse.ArgumentParser(description="Minecraft ACL Validator")
    parser.add_argument("--check", type=str, help="Player username to check")
    parser.add_argument("--cmd", type=str, default="help", help="Command to test")
    args = parser.parse_args()

    acl = MinecraftACL()

    if args.check:
        role = acl.get_player_role(args.check)
        allowed, msg = acl.authorize_command(args.check, args.cmd)
        print(f"Player : {args.check}")
        print(f"Role   : {role.name} ({role.description})")
        print(f"Command: '{args.cmd}' -> {'ALLOWED' if allowed else 'DENIED'}")
        print(f"Reason : {msg}")
    else:
        print(f"Loaded {len(acl.roles)} roles and {len(acl.players)} registered players.")
        print(f"Default role: {acl.default_role}")


if __name__ == "__main__":
    main()

# end of file: clouds-labs/tools/minecraft_acl.py
