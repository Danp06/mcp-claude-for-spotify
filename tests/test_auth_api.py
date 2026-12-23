import base64
import hashlib
import json
import os
import stat
import unittest
from urllib.parse import parse_qs, urlsplit

import httpx
from base import Case, track

from mcp_claude_for_spotify import auth, config, usage
from mcp_claude_for_spotify.errors import ApiError, AppError, LoginRequired


class Auth(Case):
    def test_pkce_y_state(self):
        verifier, challenge = auth.new_pkce()
        self.assertTrue(43 <= len(verifier) <= 128)
        expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        self.assertEqual(challenge, expected)
        query = parse_qs(urlsplit(auth.authorize_url("a" * 32, "xyz", challenge)).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["redirect_uri"], ["http://127.0.0.1:8888/callback"])
        self.assertNotIn("client_secret", query)
        self.assertEqual(auth.parse_callback("/callback?code=abc&state=xyz", "xyz"), "abc")
        for bad in ("/callback?code=abc&state=otro", "/callback?code=abc"):
            with self.assertRaises(AppError):
                auth.parse_callback(bad, "xyz")
        with self.assertRaises(LoginRequired):
            auth.parse_callback("/callback?error=access_denied&state=xyz", "xyz")

    def test_refresca_y_conserva_el_refresh_anterior(self):
        self.write_token(expires_in=-10)
        self.assertEqual(self.tokens.access_token(), "nuevo")
        self.assertEqual(self.tokens.load()["refresh_token"], "refresco")
        self.assertEqual(self.fake.token_requests[0],
                         {"grant_type": "refresh_token", "refresh_token": "refresco", "client_id": "a" * 32})

    def test_guarda_el_refresh_nuevo(self):
        self.write_token(expires_in=-10)
        self.fake.refresh_response["refresh_token"] = "rotado"
        self.tokens.access_token()
        self.assertEqual(self.tokens.load()["refresh_token"], "rotado")

    def test_sesion_vencida_borra_el_token(self):
        self.write_token(expires_in=-10)
        self.fake.refresh_response = httpx.Response(400, json={"error": "invalid_grant"})
        with self.assertRaises(LoginRequired):
            self.tokens.access_token()
        self.assertFalse(self.tokens.path.exists())

    def test_fallo_temporal_conserva_el_token(self):
        self.write_token(expires_in=-10)
        self.fake.refresh_response = httpx.Response(503)
        with self.assertRaises(AppError) as caught:
            self.tokens.access_token()
        self.assertNotIn("refresco", str(caught.exception))
        self.assertTrue(self.tokens.path.exists())

    def test_401_refresca_una_vez(self):
        self.fake.fail.append(("GET", "/me/tracks", httpx.Response(401)))
        self.svc.list_tracks("liked")
        self.assertEqual(len(self.fake.token_requests), 1)

    @unittest.skipIf(os.name == "nt", "permisos POSIX")
    def test_permisos_solo_para_el_dueno(self):
        self.assertEqual(stat.S_IMODE(self.tokens.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(config.config_dir().stat().st_mode), 0o700)


class Http(Case):
    def limited(self, method, path, **body):
        response = httpx.Response(429, headers={"Retry-After": "7"}, json={"error": body} if body else None)
        self.fake.fail.append((method, path, response))

    def test_paginacion_de_785(self):
        uris = self.fake.add_tracks(*[track(n) for n in range(785)])
        self.fake.liked = [(u, "2026-01-01T00:00:00Z") for u in uris]
        out = self.svc.list_tracks("liked")
        self.assertIn("785 elementos", out)
        self.assertEqual(len(self.svc.store.get("L1").entries), 785)
        self.assertEqual(len(self.fake.calls), 16)
        self.assertIn('show="501-785"', out)

    def test_429_respeta_retry_after(self):
        self.limited("GET", "/me/tracks")
        self.svc.list_tracks("liked")
        self.assertEqual(self.slept, [7])

    def test_cuota_agotada_no_reintenta(self):
        self.limited("GET", "/me/tracks", reason="QUOTA_EXCEEDED")
        with self.assertRaises(ApiError):
            self.svc.list_tracks("liked")
        self.assertEqual(self.slept, [])

    def test_cuenta_peticiones_y_anota_el_corte(self):
        self.assertEqual(usage.warning(1000), "")
        self.svc.list_tracks("liked")
        self.fake.fail.append(("GET", "/me/tracks", httpx.Response(
            429, headers={"Retry-After": "7500"}, json={"error": {"reason": "QUOTA_EXCEEDED"}})))
        with self.assertRaisesRegex(ApiError, "2 h 05 min"):
            self.svc.list_tracks("liked")
        self.assertEqual(usage.used(), (2, 2))
        self.assertEqual([(c["hour"], c["retry_after"]) for c in usage.cuts()], [(2, 7500)])
        self.assertIn("2 en 1 h", usage.report())
        self.assertIn("no alcance", usage.warning(1))

    def test_escritura_no_se_repite_tras_error_500(self):
        self.fake.fail.append(("POST", "/me/playlists", httpx.Response(500)))
        with self.assertRaises(AppError):
            self.svc.create_playlist("x", dry_run=False)
        self.assertEqual(len(self.fake.writes()), 1)

    def test_escritura_con_429_espera(self):
        self.limited("POST", "/me/playlists")
        self.svc.create_playlist("x", dry_run=False)
        self.assertEqual(self.slept, [7])
        self.assertEqual(len(self.fake.playlists), 1)

    def test_token_no_aparece_en_los_respaldos(self):
        self.svc.create_playlist("x", dry_run=False)
        for path in self.backups():
            self.assertNotIn("viejo", json.dumps(json.loads(path.read_text())))


if __name__ == "__main__":
    unittest.main()
