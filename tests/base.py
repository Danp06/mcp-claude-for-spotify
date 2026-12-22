import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from fake_spotify import PID, FakeSpotify, track  # noqa: E402,F401

from mcp_claude_for_spotify import config  # noqa: E402
from mcp_claude_for_spotify.api import Api  # noqa: E402
from mcp_claude_for_spotify.auth import TokenManager  # noqa: E402
from mcp_claude_for_spotify.playlists import Playlists  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        os.environ["MCP_SPOTIFY_HOME"] = folder.name
        os.environ["MCP_SPOTIFY_CLIENT_ID"] = "a" * 32
        self.fake = FakeSpotify()
        http = self.fake.client()
        self.addCleanup(http.close)
        self.tokens = TokenManager(http)
        self.write_token()
        self.slept = []
        self.api = Api(http, self.tokens, sleep=self.slept.append)
        self.svc = Playlists(self.api)

    def write_token(self, expires_in=3600):
        config.write_private(config.config_dir() / "token.json", {
            "access_token": "viejo", "refresh_token": "refresco", "expires_at": time.time() + expires_in,
            "authorized_at": time.time()})

    def playlist(self, *tracks):
        self.fake.playlist(self.fake.add_tracks(*tracks))
        self.svc.list_tracks(PID)
        return f"L{len(self.svc.store.listings)}"

    def uris(self, pid=PID):
        return self.fake.playlists[pid]["uris"]

    def backups(self):
        return sorted(config.backup_dir().glob("*.json"))
