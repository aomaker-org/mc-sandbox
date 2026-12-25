# Path: tools/test_minecraft_log_tail_rcon.py
# Purpose: Unit tests for Minecraft RCON log parsing, regex extraction, and summary logic.
# Max Column: 80 Columns (comments/docs) / 120 Chars (code)

import unittest
from io import StringIO
import sys
from tools.minecraft_log_tail_rcon import print_log_summary


class TestMinecraftLogTailRcon(unittest.TestCase):
    def test_log_summary_parsing(self):
        sample_logs = [
            "[12:00:00 INFO]: Starting minecraft server version 1.21.1",
            "[12:01:05 INFO]: UUID of player testuser is 1234-5678-abcd",
            "[12:01:06 INFO]: testuser[/192.168.1.50:54321] logged in with entity id 100",
            "[12:01:07 INFO]: testuser joined the game",
            "[12:02:10 INFO]: <testuser> Hello world from Minecraft!",
            "[12:03:15 WARN]: Can't keep up! Is the server overloaded?",
            "[12:04:00 ERROR]: Failed to save chunk -12, 45",
        ]

        # Capture stdout
        old_stdout = sys.stdout
        sys.stdout = captured = StringIO()
        try:
            print_log_summary(sample_logs, ["FG26 mirror standby ok"], ["WARN: Server overloaded"])
        finally:
            sys.stdout = old_stdout

        out = captured.getvalue()
        self.assertIn("OCI Log Lines : 7", out)
        self.assertIn("FG26 Log Lines: 1", out)
        self.assertIn("Issues Found  : 1", out)
        self.assertIn("WARN: Server overloaded", out)

    def test_log_summary_empty(self):
        old_stdout = sys.stdout
        sys.stdout = captured = StringIO()
        try:
            print_log_summary([], [], [])
        finally:
            sys.stdout = old_stdout

        out = captured.getvalue()
        self.assertIn("OCI Log Lines : 0", out)
        self.assertIn("FG26 Log Lines: 0", out)
        self.assertIn("Issues Found  : 0", out)


if __name__ == "__main__":
    unittest.main()

# end of file: tools/test_minecraft_log_tail_rcon.py
