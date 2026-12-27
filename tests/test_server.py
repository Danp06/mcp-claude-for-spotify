import json
import os
import subprocess
import sys
import unittest

from base import Case


class Stdio(Case):
    def test_por_stdio_solo_sale_protocolo(self):
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "find_duplicates", "arguments": {"list_id": "L9"}}},
        ]
        process = subprocess.Popen([sys.executable, "-m", "mcp_claude_for_spotify"], env=dict(os.environ),
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(process.kill)
        replies = {}
        for message in messages:
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()
            if "id" in message:
                reply = json.loads(process.stdout.readline())
                replies[reply["id"]] = reply
        rest, _ = process.communicate(timeout=20)
        self.assertEqual(rest, "")
        tools = {t["name"]: t for t in replies[2]["result"]["tools"]}
        self.assertEqual(len(tools), 20)
        writers = ["remove_liked", "save_liked", "create_playlist", "add_to_playlist", "remove_from_playlist",
                   "move_tracks", "rewrite_playlist", "copy_or_merge_playlists", "edit_playlist",
                   "unfollow_playlist", "follow_artist", "unfollow_artist", "restore_backup"]
        for name in writers:
            self.assertIs(tools[name]["inputSchema"]["properties"]["dry_run"]["default"], True, name)
            self.assertIs(tools[name]["annotations"]["readOnlyHint"], False, name)
        readers = {n for n, t in tools.items() if t["annotations"]["readOnlyHint"]}
        self.assertEqual(readers, set(tools) - set(writers) - {"playback"})
        self.assertTrue(replies[3]["result"]["isError"])
        self.assertIn("L9", replies[3]["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
