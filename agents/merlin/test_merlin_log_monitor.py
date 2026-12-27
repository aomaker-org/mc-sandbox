"""Unit tests for agents/merlin/merlin_log_monitor.py."""

import unittest

from agents.merlin.merlin_log_monitor import (
    EchoLoopGuard,
    build_drop_sign_commands,
    dispatch_agy_command,
    parse_chat_line,
    process_log_line,
)


class TestMerlinLogMonitor(unittest.TestCase):
    def test_parse_agy_chat_line(self) -> None:
        line = "[18:01:02] [Server thread/INFO]: <Gearek> T agy: drop sign here"
        ev = parse_chat_line(line)
        self.assertIsNotNone(ev)
        self.assertEqual(ev.sender, "Gearek")
        self.assertEqual(ev.agy_command, "drop sign here")

    def test_echo_loop_guard_blocks_bot_and_duplicates(self) -> None:
        guard = EchoLoopGuard(ttl_seconds=10.0)
        self.assertIsNone(
            process_log_line("<[Merlin]> agy: echo", guard)
        )
        first = process_log_line("<Gearek> agy: ping", guard)
        self.assertIsNotNone(first)
        self.assertEqual(first["command"], "ping")
        # Immediate duplicate is suppressed.
        self.assertIsNone(process_log_line("<Gearek> agy: ping", guard))

    def test_model_hook_invoked(self) -> None:
        guard = EchoLoopGuard(ttl_seconds=10.0)
        out = process_log_line(
            "<Gearek> agy: status",
            guard,
            model_hook=lambda p: f"ok:{p['command']}",
        )
        self.assertEqual(out["reply"], "ok:status")

    def test_build_drop_sign_commands_nsew(self) -> None:
        cmds = build_drop_sign_commands(
            100, 64, -20, ["Merlin Note", "Line 2"], facing="E"
        )
        self.assertEqual(cmds[0], "/setblock 100 64 -20 minecraft:lightning_rod")
        self.assertIn("rotation=12", cmds[1])
        self.assertIn('"Merlin Note"', cmds[1])
        self.assertIn('"Line 2"', cmds[1])

    def test_invalid_facing_raises(self) -> None:
        with self.assertRaises(ValueError):
            build_drop_sign_commands(0, 64, 0, ["x"], facing="UP")

    def test_dispatch_agy_command(self) -> None:
        self.assertEqual(
            dispatch_agy_command({"command": "ping"})["route"],
            "local",
        )
        self.assertEqual(
            dispatch_agy_command({"command": "help"})["route"],
            "local",
        )
        self.assertEqual(
            dispatch_agy_command({"command": "status"})["route"],
            "local",
        )
        other = dispatch_agy_command({"command": "build a bridge"})
        self.assertEqual(other["route"], "needs_agent")
        self.assertIsNone(other["reply"])

    def test_process_log_line_includes_server_tag(self) -> None:
        guard = EchoLoopGuard(ttl_seconds=10.0)
        out = process_log_line("<Gearek> T agy: ping", guard, server="horizone-2641")
        self.assertIsNotNone(out)
        self.assertEqual(out["server"], "horizone-2641")
        plain = process_log_line("<Gearek> T agy: help", guard)
        self.assertNotIn("server", plain)

    def test_parse_not_secure_horizon_chat_line(self) -> None:
        line = "[20:24:25] [Server thread/INFO]: [Not Secure] <Gearek> agy: are you there?"
        ev = parse_chat_line(line)
        self.assertIsNotNone(ev)
        self.assertEqual(ev.timestamp, "20:24:25")
        self.assertEqual(ev.sender, "Gearek")
        self.assertEqual(ev.agy_command, "are you there?")


if __name__ == "__main__":
    unittest.main()
