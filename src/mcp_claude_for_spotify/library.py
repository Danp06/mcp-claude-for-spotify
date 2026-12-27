"""Lecturas, Me gusta, artistas y reproducción."""
import re

from . import backups, duplicates, models
from .api import Api, chunks
from .errors import AppError
from .models import Entry, Listing, Store, entry_from

PREVIEW = "Vista previa: no he cambiado nada. Para aplicarlo, repite la llamada con dry_run=false (solo si el usuario dice que sí)."


def bullet(entries, limit: int = 100) -> str:
    lines = [f"  - {e.label()}" for e in entries[:limit]]
    if len(entries) > limit:
        lines.append(f"  … y {len(entries) - limit} más")
    return "\n".join(lines)


class Library:
    """Lecturas y cambios que no tocan el contenido de una playlist."""

    def __init__(self, api: Api, store: Store | None = None):
        self.api = api
        self.store = store or Store()
        self._cache: dict[str, tuple[str, list[Entry]]] = {}  # playlist -> (snapshot_id, canciones)

    # ---------- lectura ----------

    def read_liked(self) -> list[Entry]:
        return [entry_from(row.get("track"), row.get("added_at"))
                for row in self.api.paginate("/me/tracks", 50)]

    def read_playlist(self, playlist_id: str, force: bool = False) -> tuple[dict, list[Entry]]:
        """Si el snapshot_id no cambió, reutiliza las canciones ya leídas (1 petición
        en vez de 1 por cada 100). force=True las vuelve a pedir siempre."""
        meta = self.api.get(f"/playlists/{playlist_id}")
        snapshot = meta.get("snapshot_id")
        cached = self._cache.get(playlist_id)
        if not force and snapshot and cached and cached[0] == snapshot:
            return meta, list(cached[1])
        rows = self.api.paginate(f"/playlists/{playlist_id}/items", 100, additional_types="track,episode")
        entries = [entry_from(r.get("item"), r.get("added_at"), r.get("is_local", False)) for r in rows]
        if snapshot:
            self._cache[playlist_id] = (snapshot, list(entries))
        return meta, entries

    def playlist_id(self, ref: str) -> str:
        """Acepta "L1:3" (número dentro de una lista), un ID, una URI o un enlace."""
        match = re.fullmatch(r"\s*([Ll]\d+):(\d+)\s*", ref)
        if match:
            (entry,) = self.store.select(match[1], match[2])
            if entry.kind != "playlist":
                raise AppError(f"{ref} no es una playlist.")
            return entry.id
        match = re.fullmatch(r"\s*(?:spotify:playlist:|https://open\.spotify\.com/(?:intl-[a-z]+/)?playlist/)?"
                             r"([A-Za-z0-9]{22})(?:\?.*)?\s*", ref)
        if not match:
            raise AppError("No reconozco esa playlist. Usa list_playlists y pasa «L1:3».")
        return match[1]

    def list_playlists(self) -> str:
        rows = self.api.paginate("/me/playlists", 50)
        listing = self.store.add("playlists", "Mis playlists", [entry_from(r) for r in rows if r])
        return models.render(listing)

    def list_tracks(self, source: str, show: str | None = None) -> str:
        if source.strip().lower() == "liked":
            listing = self.store.add("liked", "Me gusta", self.read_liked())
        else:
            pid = self.playlist_id(source)
            meta, entries = self.read_playlist(pid, force=True)  # pedir leer es leer de verdad
            listing = self.store.add("playlist", f"Playlist «{meta.get('name')}»", entries,
                                     playlist_id=pid, snapshot_id=meta.get("snapshot_id"))
        return models.render(listing, show)

    def search(self, query: str, types: str = "track", page: int = 1) -> str:
        kinds = [t.strip() for t in types.split(",") if t.strip()]
        if not kinds or set(kinds) - {"track", "artist", "album", "playlist"}:
            raise AppError("types admite: track, artist, album, playlist.")
        if not 1 <= page <= 100:
            raise AppError("page va de 1 a 100.")
        result = self.api.get("/search", q=query, type=",".join(kinds), limit=10, offset=(page - 1) * 10)
        entries, more = [], False
        for kind in kinds:
            block = result.get(kind + "s") or {}
            more = more or bool(block.get("next"))
            entries += [entry_from(o) for o in block.get("items") or [] if o]
        listing = self.store.add("search", f"Búsqueda «{query}», página {page}", entries)
        return _with_kinds(listing) + (f"\n(Hay más: page={page + 1}.)" if more else "")

    def top_and_recent(self, time_range: str = "medium_term", limit: int = 20) -> str:
        if time_range not in ("short_term", "medium_term", "long_term"):
            raise AppError("time_range: short_term, medium_term o long_term.")
        limit = min(max(limit, 1), 50)
        top = self.api.get("/me/top/tracks", time_range=time_range, limit=limit)
        artists = self.api.get("/me/top/artists", time_range=time_range, limit=limit)
        recent = self.api.get("/me/player/recently-played", limit=limit)
        sections = [
            ("Más escuchadas", [entry_from(o) for o in top.get("items") or []]),
            ("Artistas más escuchados", [entry_from(o) for o in artists.get("items") or []]),
            ("Recientes", [entry_from(r.get("track")) for r in recent.get("items") or []]),
        ]
        listing = self.store.add("top", f"Más escuchadas y recientes ({time_range})",
                                 [e for _, part in sections for e in part])
        lines = [f"list_id={listing.list_id} · {listing.title}"]
        n = 0
        for title, part in sections:
            lines.append(f"## {title}")
            for entry in part:
                n += 1
                lines.append(f"{n}. {entry.line()}")
        return "\n".join(lines)

    def find_duplicates(self, list_id: str) -> str:
        """Informe de repetidas; no cambia nada."""
        listing = self.store.get(list_id)
        safe, review = duplicates.find(listing.entries)
        extra = sum(len(g.drop) for g in safe)
        lines = [f"{listing.title} ({listing.list_id}): {len(safe)} repetidas seguras "
                 f"({extra} copias de más) y {len(review)} grupos para revisar."]

        def show(n: int) -> str:
            return f"{n}. {listing.entries[n - 1].line()}"

        if safe:
            lines.append("\n## Seguras (se conserva la agregada más recientemente)")
            for group in safe:
                kept = listing.entries[group.keep - 1]
                warning = "  ⚠ la que se conserva no está disponible" if not kept.available else ""
                lines.append(f"conservar {show(group.keep)}{warning}")
                lines += [f"   quitar {show(n)}" for n in group.drop]
            lines.append("Números a quitar: " + ",".join(str(n) for g in safe for n in g.drop))
        if review:
            lines.append("\n## Revisar (decide el usuario, no quitar por defecto)")
            for group in review:
                lines.append("- " + "; ".join(group.reasons))
                lines += [f"   {show(n)}" for n in group.numbers]
        return "\n".join(lines)

    # ---------- Me gusta y artistas ----------

    def contains(self, uris: list[str]) -> list[bool]:
        flags: list[bool] = []
        for batch in chunks(uris, 40):
            flags += self.api.get("/me/library/contains", uris=",".join(batch))
        return flags

    def set_library(self, uris: list[str], saved: bool) -> None:
        for batch in chunks(uris, 40):
            self.api.request("PUT" if saved else "DELETE", "/me/library", params={"uris": ",".join(batch)})

    def change_library(self, operation: str, list_id: str, numbers: str, kind: str,
                       saved: bool, what: str, dry_run: bool) -> str:
        """Agrega o quita de la biblioteca (Me gusta, artistas). Solo toca lo que no está ya así,
        para que el respaldo deshaga exactamente lo que cambió."""
        chosen = self.store.select(list_id, numbers)
        wrong = [e for e in chosen if e.kind != kind or not e.uri or e.is_local]
        if wrong:
            raise AppError(f"Esto no se puede usar aquí:\n{bullet(wrong)}")
        unique = list({e.uri: e for e in chosen}.values())
        state = self.contains([e.uri for e in unique])
        pending = [e for e, has in zip(unique, state) if has != saved]
        skipped = len(unique) - len(pending)
        note = f"\n({skipped} ya estaban así; no se tocan.)" if skipped else ""
        if not pending:
            return "No hay nada que cambiar." + note
        summary = f"{what} {len(pending)}:\n{bullet(pending)}{note}"
        if dry_run:
            return f"{summary}\n\n{PREVIEW}"
        data = {"changed": [{"uri": e.uri, "name": e.label(), "added_at": e.added_at} for e in pending],
                "saved": saved}
        if kind == "track":
            listing = self.store.get(list_id.split(":")[0])
            liked = listing.entries if listing.source == "liked" else self.read_liked()
            data["liked_before"] = [{"uri": e.uri, "added_at": e.added_at} for e in liked]
        backup_id = backups.save(operation, data)
        uris = [e.uri for e in pending]
        try:
            self.set_library(uris, saved)
        except AppError as exc:
            raise AppError(f"{exc}\nEl cambio pudo quedar a medias. Respaldo: {backup_id}") from None
        failed = [e for e, has in zip(pending, self.contains(uris)) if has != saved]
        check = "Comprobado: el cambio quedó aplicado." if not failed else \
            f"⚠ Al releer, {len(failed)} no quedaron:\n{bullet(failed)}"
        return f"{summary}\n\n{check}\nRespaldo: {backup_id}"

    # ---------- reproducción ----------

    def playback(self, action: str, list_id: str | None = None, numbers: str | None = None,
                 device: str | None = None) -> str:
        """Controla el reproductor. No usa vista previa: no cambia la biblioteca."""
        if action == "status":
            state = self.api.get("/me/player")
            if not state or not state.get("item"):
                return "No está sonando nada (o no hay un dispositivo activo)."
            what = entry_from(state["item"])
            playing = "Sonando" if state.get("is_playing") else "En pausa"
            seconds = (state.get("progress_ms") or 0) // 1000
            return (f"{playing}: {what.line()} · va en {seconds // 60}:{seconds % 60:02d} · "
                    f"en {(state.get('device') or {}).get('name', '?')}")
        devices = (self.api.get("/me/player/devices") or {}).get("devices") or []
        if action == "devices":
            if not devices:
                return "No hay dispositivos. Abre Spotify en el computador o el teléfono."
            return "\n".join(f"- {d['name']} ({d.get('type')}){' · activo' if d.get('is_active') else ''}"
                             for d in devices)
        params = {}
        if device:
            found = [d for d in devices if device.casefold() in d["name"].casefold() and d.get("id")]
            if len(found) != 1:
                raise AppError(f"«{device}» no identifica un único dispositivo. Usa la acción devices.")
            params["device_id"] = found[0]["id"]
        elif not any(d.get("is_active") for d in devices):
            names = ", ".join(d["name"] for d in devices)
            raise AppError(
                "No hay un dispositivo activo. Abre Spotify y pon a sonar algo un momento"
                + (f", o dime en cuál de estos: {names}." if names else "."))

        chosen = self.store.select(list_id, numbers) if list_id else []
        if action == "play":
            body = None
            if chosen:
                body = self._play_body(self.store.get(list_id), numbers, chosen)
            self.api.request("PUT", "/me/player/play", params=params or None, json=body)
            return "Reproduciendo" + (f": {chosen[0].label()}" if chosen else ".")
        if action == "queue":
            if not chosen or any(e.kind not in ("track", "episode") or not e.restorable for e in chosen):
                raise AppError("Para la cola indica canciones disponibles (list_id y numbers).")
            if len(chosen) > 50:
                raise AppError("Máximo 50 a la cola por vez.")
            for entry in chosen:
                self.api.request("POST", "/me/player/queue", params={"uri": entry.uri, **params})
            return f"En la cola:\n{bullet(chosen)}"
        calls = {"pause": ("PUT", "/me/player/pause", "Pausado."),
                 "next": ("POST", "/me/player/next", "Siguiente."),
                 "previous": ("POST", "/me/player/previous", "Anterior.")}
        if action not in calls:
            raise AppError("Acciones: status, devices, play, pause, next, previous, queue.")
        method, path, done = calls[action]
        self.api.request(method, path, params=params or None)
        return done

    def _play_body(self, listing: Listing, numbers, chosen) -> dict:
        """Qué enviar a Spotify: una playlist se reproduce como tal, para que siga con la
        canción siguiente; una selección va como canciones sueltas."""
        first = chosen[0]
        if first.kind in ("artist", "album", "playlist"):
            if len(chosen) != 1:
                raise AppError("Elige un solo artista, álbum o playlist.")
            return {"context_uri": first.uri}
        one_list = ":" not in str(numbers)  # "L5:1,L6:2" junta varias
        if listing.source == "playlist" and one_list and (numbers is None or len(chosen) == 1):
            position = models.parse_numbers(numbers, len(listing.entries))[0] - 1 if numbers else 0
            return {"context_uri": f"spotify:playlist:{listing.playlist_id}", "offset": {"position": position}}
        playable = [e.uri for e in chosen if e.restorable and e.kind in ("track", "episode")]
        if not playable:
            raise AppError("No hay nada reproducible en la selección.")
        return {"uris": playable[:100]}


def _with_kinds(listing: Listing) -> str:
    names = {"track": "Canciones", "artist": "Artistas", "album": "Álbumes", "playlist": "Playlists"}
    lines = [f"list_id={listing.list_id} · {listing.title} · {len(listing.entries)} elementos"]
    previous = None
    for n, entry in enumerate(listing.entries, 1):
        if entry.kind != previous:
            lines.append(f"## {names.get(entry.kind, entry.kind)}")
            previous = entry.kind
        lines.append(f"{n}. {entry.line()}")
    return "\n".join(lines)
