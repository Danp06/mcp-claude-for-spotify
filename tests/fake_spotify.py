"""Spotify simulado sobre httpx.MockTransport. Todos los datos son inventados."""
import json
from urllib.parse import parse_qs

import httpx


def track(n, name=None, artists=("Artista",), ms=200_000, explicit=False, **extra):
    tid = f"{n:022d}"
    return {"type": "track", "id": tid, "uri": f"spotify:track:{tid}", "name": name or f"Canción {n}",
            "artists": [{"name": a} for a in artists], "duration_ms": ms, "explicit": explicit, **extra}


PID = "P" * 22


class FakeSpotify:
    def __init__(self):
        self.catalog = {}
        self.liked = []  # (uri, added_at)
        self.library = set()  # artistas y playlists
        self.playlists = {}
        self.calls = []
        self.fail = []  # respuestas forzadas: (método, fragmento de ruta, respuesta)
        self.refresh_response = {"access_token": "nuevo", "expires_in": 3600}
        self.token_requests = []
        self.devices = []
        self.next_id = 0

    def add_tracks(self, *tracks):
        for t in tracks:
            self.catalog[t["uri"]] = t
        return [t["uri"] for t in tracks]

    def playlist(self, uris, pid=PID, name="Mezcla"):
        self.playlists[pid] = {"name": name, "description": "", "public": False,
                               "uris": list(uris), "version": 1}
        self.library.add(f"spotify:playlist:{pid}")
        return pid

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self.handle))

    def writes(self):
        return [c for c in self.calls if c[0] != "GET"]

    def handle(self, request):
        if request.url.host == "accounts.spotify.com":
            self.token_requests.append({k: v[0] for k, v in parse_qs(request.content.decode()).items()})
            if isinstance(self.refresh_response, httpx.Response):
                return self.refresh_response
            return httpx.Response(200, json=self.refresh_response)
        method, path = request.method, request.url.path.removeprefix("/v1")
        query = dict(request.url.params)
        body = json.loads(request.content) if request.content else None
        self.calls.append((method, path, query, body))
        for i, (m, fragment, response) in enumerate(self.fail):
            if m == method and fragment in path:
                del self.fail[i]
                return response
        return self.route(method, path, query, body)

    def page(self, rows, query, cap):
        limit, offset = int(query.get("limit", 20)), int(query.get("offset", 0))
        assert limit <= cap, f"limit {limit} > {cap}"
        more = offset + limit < len(rows)
        return httpx.Response(200, json={"items": rows[offset:offset + limit], "next": "x" if more else None})

    def snapshot(self, pid):
        p = self.playlists[pid]
        return f"s{p['version']}-{hash(tuple(p['uris']))}"

    def meta(self, pid):
        p = self.playlists[pid]
        return {"type": "playlist", "id": pid, "uri": f"spotify:playlist:{pid}", "name": p["name"],
                "description": p["description"], "public": p["public"], "collaborative": False,
                "snapshot_id": self.snapshot(pid), "items": {"total": len(p["uris"])},
                "owner": {"display_name": "yo"}}

    def route(self, method, path, query, body):
        ok = httpx.Response
        parts = path.strip("/").split("/")
        if path == "/me/tracks":
            rows = [{"added_at": at, "track": self.catalog[u]} for u, at in self.liked]
            return self.page(rows, query, 50)
        if path == "/me/library/contains":
            uris = query["uris"].split(",")
            assert len(uris) <= 40
            saved = self.library | {u for u, _ in self.liked}
            return ok(200, json=[u in saved for u in uris])
        if path == "/me/library":
            uris = query["uris"].split(",")
            assert len(uris) <= 40 and body is None
            for uri in uris:
                if ":track:" in uri:
                    self.liked = [x for x in self.liked if x[0] != uri]
                    if method == "PUT":
                        self.liked.insert(0, (uri, "2026-12-22T00:00:00Z"))
                elif method == "PUT":
                    self.library.add(uri)
                else:
                    self.library.discard(uri)
            return ok(200)
        if path == "/me/playlists" and method == "GET":
            return self.page([self.meta(p) for p in self.playlists], query, 50)
        if path == "/me/playlists":
            self.next_id += 1
            pid = f"N{self.next_id:021d}"
            self.playlist([], pid, body["name"])
            self.playlists[pid].update(description=body["description"], public=body["public"])
            return ok(201, json=self.meta(pid))
        if parts[0] == "playlists":
            pid = parts[1]
            p = self.playlists[pid]
            if len(parts) == 2:
                if method == "PUT":
                    p.update(body)
                    return ok(200)
                return ok(200, json=self.meta(pid))
            assert parts[2] == "items", "endpoint retirado"
            if method == "GET":
                rows = [self.row(u) for u in p["uris"]]
                return self.page(rows, query, 100)
            if method == "POST":
                assert len(body["uris"]) <= 100
                p["uris"] += body["uris"]
            elif method == "DELETE":
                assert set(body) <= {"items", "snapshot_id"} and len(body["items"]) <= 100
                gone = {i["uri"] for i in body["items"]}
                p["uris"] = [u for u in p["uris"] if u not in gone]
            elif "uris" in body:
                assert len(body["uris"]) <= 100
                p["uris"] = list(body["uris"])
            else:
                assert body["snapshot_id"] == self.snapshot(pid), "snapshot viejo"
                start, before, length = body["range_start"], body["insert_before"], body["range_length"]
                block = p["uris"][start:start + length]
                rest = p["uris"][:start] + p["uris"][start + length:]
                at = before if before <= start else before - length
                p["uris"] = rest[:at] + block + rest[at:]
            p["version"] += 1
            return ok(200, json={"snapshot_id": self.snapshot(pid)})
        if path == "/me/player/devices":
            return ok(200, json={"devices": self.devices})
        if path.startswith("/me/player/"):
            return ok(204)
        if path == "/search":
            assert int(query["limit"]) <= 10
            return ok(200, json={"tracks": {"items": list(self.catalog.values())[:10], "next": None}})
        raise AssertionError(f"ruta inesperada: {method} {path}")

    def row(self, uri):
        item = self.catalog.get(uri)
        return {"added_at": "2026-01-01T00:00:00Z", "item": item,
                "is_local": bool(item and item.get("is_local"))}
