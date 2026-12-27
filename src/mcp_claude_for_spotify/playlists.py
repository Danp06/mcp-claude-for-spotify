"""Cambios en playlists y restauración de respaldos."""
from bisect import bisect_left
from collections import Counter, defaultdict, deque

from . import backups, duplicates, usage
from .api import chunks
from .errors import ApiError, AppError
from .library import PREVIEW, Library, bullet
from .models import Entry, parse_numbers


def snapshot_data(pid: str, meta: dict, entries: list[Entry]) -> dict:
    """Lo que se guarda en el respaldo para poder rehacer la playlist."""
    return {
        "playlist_id": pid,
        "name": meta.get("name"),
        "description": meta.get("description"),
        "public": meta.get("public"),
        "collaborative": meta.get("collaborative"),
        "snapshot_id": meta.get("snapshot_id"),
        "tracks": [{"uri": e.uri, "name": e.label(), "added_at": e.added_at,
                    "restorable": e.restorable} for e in entries],
    }


def uris_of(entries) -> list:
    return [e.uri for e in entries]


def _already_ordered(positions: list[int]) -> set[int]:
    """La subsecuencia creciente más larga: esas no hace falta moverlas."""
    tails, ends, previous = [], [], []
    for index, value in enumerate(positions):
        at = bisect_left(tails, value)
        previous.append(ends[at - 1] if at else None)
        tails[at:at + 1] = [value]
        ends[at:at + 1] = [index]
    keep, index = set(), ends[-1] if ends else None
    while index is not None:
        keep.add(positions[index])
        index = previous[index]
    return keep


def reorder_moves(current: list, target: list[int]) -> list[tuple[int, int, int]]:
    """Movimientos (range_start, insert_before, range_length) para llevar las
    posiciones `current` al orden `target` (ambas son índices originales).
    Cada movimiento es una petición: solo se mueve lo que está fuera de orden,
    y las seguidas van juntas."""
    order, moves, i = list(current), [], 0
    where = {item: n for n, item in enumerate(order)}
    keep = _already_ordered([where[item] for item in target])
    keep = {order[n] for n in keep}
    while i < len(target):
        if target[i] in keep:
            i += 1
            continue
        start = order.index(target[i])
        length = 1
        while (start + length < len(order) and i + length < len(target)
               and target[i + length] not in keep and order[start + length] == target[i + length]):
            length += 1
        before = order.index(target[i - 1]) + 1 if i else 0
        if before != start:
            moves.append((start, before, length))
            block = order[start:start + length]
            del order[start:start + length]
            at = before if before < start else before - length
            order[at:at] = block
        i += length
    return moves


class Playlists(Library):
    """Cambios en playlists. Todos siguen los mismos pasos: comprobar, vista previa, respaldo,
    aplicar y releer."""

    def fresh(self, list_id: str, force: bool = False):
        """Relee la playlist de una lista y se detiene si cambió desde entonces."""
        listing = self.store.get(list_id)
        if listing.source != "playlist":
            raise AppError(f"{list_id} no es la lista de una playlist. Usa list_tracks con la playlist.")
        meta, entries = self.read_playlist(listing.playlist_id, force)
        if uris_of(entries) != uris_of(listing.entries):
            raise AppError("La playlist cambió desde que la leí. No toco nada: vuelve a usar list_tracks.")
        return listing, meta, entries

    def confirm(self, pid: str, expected: list, backup_id: str, summary: str) -> str:
        """Relee desde Spotify y dice si quedó como se esperaba; no se fía de que no hubo error."""
        meta, entries = self.read_playlist(pid, force=True)
        fresh = self.store.add("playlist", f"Playlist «{meta.get('name')}»", entries,
                               playlist_id=pid, snapshot_id=meta.get("snapshot_id"))
        check = (f"Comprobado: quedó como se esperaba ({len(entries)} canciones)."
                 if uris_of(entries) == expected else
                 f"⚠ Al releer no coincide: esperaba {len(expected)} y hay {len(entries)}. Revísala.")
        return f"{summary}\n\n{check} Nueva lista: {fresh.list_id}.\nRespaldo: {backup_id}"

    def guarded(self, backup_id: str, action):
        """Si algo falla a mitad de un cambio, el error dice con qué respaldo deshacerlo."""
        try:
            return action()
        except AppError as exc:
            raise AppError(
                f"{exc}\nEl cambio pudo quedar a medias. Respaldo: {backup_id} (usa restore_backup).") from None

    # ---------- crear, agregar, quitar, mover ----------

    def create_remote(self, name: str, description: str = "", public: bool = False) -> str:
        created = self.api.request("POST", "/me/playlists", json={
            "name": name, "description": description, "public": public})
        return created["id"]

    def add_uris(self, pid: str, uris: list[str]) -> None:
        for batch in chunks(uris, 100):
            self.api.request("POST", f"/playlists/{pid}/items", json={"uris": batch})

    def create_playlist(self, name: str, description: str = "", public: bool = False, dry_run: bool = True) -> str:
        summary = f"Crear la playlist {'pública' if public else 'privada'} «{name}»."
        if dry_run:
            return f"{summary}\n\n{PREVIEW}"
        backup_id = backups.save("create", {"created": [], "name": name})
        pid = self.create_remote(name, description, public)
        backups.update(backup_id, {"operation": "create", "created": [pid], "name": name})
        meta = self.api.get(f"/playlists/{pid}")
        listing = self.store.add("playlist", f"Playlist «{meta.get('name')}»", [],
                                 playlist_id=pid, snapshot_id=meta.get("snapshot_id"))
        return (f"{summary}\n\nComprobado: existe. ID {pid}, lista {listing.list_id}."
                f"\nRespaldo: {backup_id}")

    def add_to_playlist(self, playlist: str, list_id: str, numbers: str, dry_run: bool = True,
                        allow_repeated: bool = False) -> str:
        chosen = self.store.select(list_id, numbers)
        bad = [e for e in chosen if e.kind not in ("track", "episode") or not e.uri or e.is_local]
        if bad:
            raise AppError(f"Spotify no permite agregar esto:\n{bullet(bad)}")
        pid = self.playlist_id(playlist)
        meta, current = self.read_playlist(pid)
        adding, repeated = [], []
        for entry in chosen:
            if any(duplicates.same_song(entry, other) for other in current + adding):
                repeated.append(entry)
                if not allow_repeated:
                    continue
            adding.append(entry)
        warning = ""
        if repeated:
            fate = "se agregan otra vez" if allow_repeated else "las omito (allow_repeated=true para agregarlas igual)"
            warning = f"\n⚠ Ya están ({fate}):\n{bullet(repeated)}"
        if not adding:
            return "No hay nada nuevo que agregar." + warning
        summary = f"Agregar {len(adding)} a «{meta.get('name')}»:\n{bullet(adding)}{warning}"
        if dry_run:
            return f"{summary}\n\n{PREVIEW}"
        backup_id = backups.save("playlist_add", snapshot_data(pid, meta, current))
        self.guarded(backup_id, lambda: self.add_uris(pid, uris_of(adding)))
        return self.confirm(pid, uris_of(current) + uris_of(adding), backup_id, summary)

    def remove_from_playlist(self, list_id: str, numbers: str, dry_run: bool = True) -> str:
        """Quita por URI. Rechaza las que están dos veces, porque Spotify borraría ambas."""
        listing, meta, entries = self.fresh(list_id)
        chosen = [entries[n - 1] for n in parse_numbers(numbers, len(entries))]
        impossible = [e for e in chosen if not e.uri or e.is_local]
        if impossible:
            raise AppError("No puedo quitar archivos locales ni elementos sin URI (no se podrían restaurar):\n"
                                  + bullet(impossible))
        all_uris = uris_of(entries)
        repeated = [e for e in chosen if all_uris.count(e.uri) > 1]
        if repeated:
            raise AppError("Estas están más de una vez y quitar por URI borraría todas las apariciones. "
                                  "Usa rewrite_playlist:\n" + bullet(repeated))
        summary = f"Quitar {len(chosen)} de «{meta.get('name')}»:\n{bullet(chosen)}"
        if any(not e.available for e in chosen):
            summary += "\n⚠ Alguna no está disponible: puede que no se pueda volver a agregar."
        if dry_run:
            return f"{summary}\n\n{PREVIEW}"
        pid = listing.playlist_id
        backup_id = backups.save("playlist_remove", snapshot_data(pid, meta, entries))
        gone = set(uris_of(chosen))

        def apply():
            snapshot = meta.get("snapshot_id")
            for batch in chunks(uris_of(chosen), 100):
                body = {"items": [{"uri": u} for u in batch], "snapshot_id": snapshot}
                result = self.api.request("DELETE", f"/playlists/{pid}/items", json=body)
                snapshot = (result or {}).get("snapshot_id", snapshot)

        self.guarded(backup_id, apply)
        return self.confirm(pid, [u for u in all_uris if u not in gone], backup_id, summary)

    def move_tracks(self, list_id: str, numbers: str, before: int, dry_run: bool = True) -> str:
        """Reordena moviendo, que conserva la fecha en que se agregó cada canción."""
        listing, meta, entries = self.fresh(list_id)
        total = len(entries)
        chosen = parse_numbers(numbers, total)
        if not 1 <= before <= total + 1:
            raise AppError(f"before va de 1 a {total + 1} ({total + 1} = al final).")
        moving = [n - 1 for n in chosen]
        rest = [i for i in range(total) if i not in set(moving)]
        at = sum(1 for i in rest if i < before - 1)
        target = rest[:at] + moving + rest[at:]
        moves = reorder_moves(list(range(total)), target)
        where = "al final" if before == total + 1 else f"antes de «{entries[before - 1].label()}»"
        summary = (f"Mover {len(chosen)} {where} en «{meta.get('name')}» (se conservan las fechas):\n"
                   + bullet([entries[i] for i in moving]))
        if not moves:
            return "Ya están en ese orden."
        summary += f"\nSon {len(moves)} movimiento(s), una petición a Spotify cada uno."
        summary += usage.warning(len(moves) + 2 + total // 100)
        if dry_run:
            return f"{summary}\n\n{PREVIEW}"
        pid = listing.playlist_id
        backup_id = backups.save("playlist_move", snapshot_data(pid, meta, entries))

        self.guarded(backup_id, lambda: self.apply_moves(pid, meta, moves))
        return self.confirm(pid, [entries[i].uri for i in target], backup_id, summary)

    # ---------- reescribir ----------

    def replace_all(self, pid: str, uris: list[str]) -> None:
        self.api.request("PUT", f"/playlists/{pid}/items", json={"uris": uris[:100]})
        self.add_uris(pid, uris[100:])

    @staticmethod
    def check_rewritable(entries: list[Entry]) -> None:
        """Reescribir borra y vuelve a agregar: se niega si algo no se podría volver a agregar."""
        blocked = [e for e in entries if not e.restorable]
        if blocked:
            raise AppError(
                "No reescribo: hay archivos locales o canciones no disponibles que no se podrían restaurar:\n"
                + bullet(blocked) + "\nUsa move_tracks o remove_from_playlist, que no tocan el resto.")

    def rewrite_playlist(self, list_id: str, order: str | None = None, remove: str | None = None,
                         dry_run: bool = True) -> str:
        """Reemplaza el contenido completo. Se detiene si se perdería una canción sin pedirlo."""
        listing, meta, entries = self.fresh(list_id, force=True)
        total = len(entries)
        self.check_rewritable(entries)
        removed = set(parse_numbers(remove, total)) if remove else set()
        if order:
            kept = parse_numbers(order, total)
        else:
            kept = [n for n in range(1, total + 1) if n not in removed]
        if removed & set(kept):
            raise AppError("Hay números a la vez en order y en remove.")
        missing = [n for n in range(1, total + 1) if n not in removed and n not in set(kept)]
        lost = [entries[n - 1] for n in missing
                if not any(duplicates.same_song(entries[n - 1], entries[k - 1]) for k in kept)]
        if lost:
            raise AppError("Me detengo: se perderían canciones que no son repetidas y no pediste quitar:\n"
                                  + bullet(lost))
        final = [entries[n - 1] for n in kept]
        if uris_of(final) == uris_of(entries):
            return "No hay nada que cambiar."
        out = [entries[n - 1] for n in sorted(removed | set(missing))]
        summary = (f"Reescribir «{meta.get('name')}»: {total} → {len(final)} canciones.\n"
                   "⚠ Se pierde la fecha en que se agregó cada canción.")
        if out:
            summary += f"\nSe quitan {len(out)}:\n{bullet(out)}"
        if order:
            summary += "\nNuevo orden:\n" + "\n".join(f"  {i}. {e.label()}" for i, e in enumerate(final, 1))
        if dry_run:
            return f"{summary}\n\n{PREVIEW}"
        pid = listing.playlist_id
        backup_id = backups.save("playlist_rewrite", snapshot_data(pid, meta, entries))
        self.guarded(backup_id, lambda: self.replace_all(pid, uris_of(final)))
        return self.confirm(pid, uris_of(final), backup_id, summary)

    # ---------- copiar, editar, quitar de la biblioteca ----------

    def copy_or_merge(self, playlists: list[dict], dry_run: bool = True) -> str:
        """Crea playlists nuevas a partir de listas leídas; las originales no se tocan."""
        if not playlists:
            raise AppError("Indica al menos una playlist nueva.")
        plans, lines = [], []
        for spec in playlists:
            name = str(spec.get("name", "")).strip()
            sources = spec.get("sources") or []
            if not name or not sources or not all(isinstance(x, dict) and x.get("list_id") for x in sources):
                raise AppError('Cada playlist necesita "name" y "sources": [{"list_id", "numbers"?}].')
            tracks, repeated, skipped = [], 0, []
            for source in sources:
                for entry in self.store.select(source["list_id"], source.get("numbers")):
                    if entry.kind not in ("track", "episode") or not entry.uri or entry.is_local:
                        skipped.append(entry)
                    elif any(duplicates.same_song(entry, t) for t in tracks):
                        repeated += 1
                    else:
                        tracks.append(entry)
            plans.append((name, tracks))
            line = f"- «{name}» (privada): {len(tracks)} canciones"
            if repeated:
                line += f", {repeated} repetidas omitidas"
            if skipped:
                line += f"\n  Omito {len(skipped)} que no se pueden agregar:\n{bullet(skipped)}"
            lines.append(line + "\n" + bullet(tracks, 15))
        summary = "Crear playlists nuevas (las originales no se tocan):\n" + "\n".join(lines)
        if dry_run:
            return f"{summary}\n\n{PREVIEW}"
        record = {"operation": "create", "created": [],
                  "planned": [{"name": n, "uris": uris_of(t)} for n, t in plans]}
        backup_id = backups.save("create", record)
        results = []
        for name, tracks in plans:
            def apply(name=name, tracks=tracks):
                pid = self.create_remote(name)
                record["created"].append(pid)
                backups.update(backup_id, record)
                self.add_uris(pid, uris_of(tracks))
                return pid
            pid = self.guarded(backup_id, apply)
            _, entries = self.read_playlist(pid)
            ok = "comprobada" if uris_of(entries) == uris_of(tracks) else "⚠ no coincide al releer"
            listing = self.store.add("playlist", f"Playlist «{name}»", entries, playlist_id=pid)
            results.append(f"«{name}»: {len(entries)} canciones, {ok} ({listing.list_id})")
        return f"{summary}\n\n" + "\n".join(results) + f"\nRespaldo: {backup_id}"

    def edit_playlist(self, playlist: str, name: str | None = None, description: str | None = None,
                      public: bool | None = None, dry_run: bool = True) -> str:
        changes = {k: v for k, v in
                   (("name", name), ("description", description), ("public", public)) if v is not None}
        if not changes:
            raise AppError("Indica qué cambiar: name, description o public.")
        pid = self.playlist_id(playlist)
        meta = self.api.get(f"/playlists/{pid}")
        summary = f"Editar «{meta.get('name')}»:\n" + "\n".join(
            f"  {k}: {meta.get(k)!r} → {v!r}" for k, v in changes.items())
        if dry_run:
            return f"{summary}\n\n{PREVIEW}"
        backup_id = backups.save("playlist_edit", {
            "playlist_id": pid, "before": {k: meta.get(k) for k in changes}})
        self.api.request("PUT", f"/playlists/{pid}", json=changes)
        after = self.api.get(f"/playlists/{pid}")
        off = [k for k, v in changes.items() if after.get(k) != v]
        check = "Comprobado." if not off else \
            f"⚠ Al releer no coincide: {', '.join(off)} (Spotify a veces tarda o ignora el cambio)."
        return f"{summary}\n\n{check}\nRespaldo: {backup_id}"

    def unfollow_playlist(self, playlist: str, dry_run: bool = True) -> str:
        """La quita de la biblioteca. Spotify no borra playlists: se puede volver a seguir."""
        pid = self.playlist_id(playlist)
        uri = f"spotify:playlist:{pid}"
        meta = self.api.get(f"/playlists/{pid}")
        try:
            entries = self.read_playlist(pid)[1]
        except ApiError as exc:
            if exc.status not in (403, 404):
                raise
            entries = []  # ajena y sin acceso a las canciones: se puede quitar igual
        if not self.contains([uri])[0]:
            return "Esa playlist ya no está en tu biblioteca."
        summary = f"Quitar de tu biblioteca la playlist «{meta.get('name')}» ({(meta.get('items') or {}).get('total', len(entries))} canciones)."
        if dry_run:
            return f"{summary}\n\n{PREVIEW}"
        backup_id = backups.save("playlist_unfollow", snapshot_data(pid, meta, entries))
        self.set_library([uri], saved=False)
        check = "Comprobado." if not self.contains([uri])[0] else "⚠ Al releer sigue en tu biblioteca."
        return f"{summary}\n\n{check}\nRespaldo: {backup_id}"

    # ---------- restaurar ----------

    def restore_backup(self, backup_id: str | None = None, dry_run: bool = True) -> str:
        """Deshace un cambio según el tipo de respaldo."""
        if not backup_id:
            found = backups.recent()
            return "Respaldos (el más reciente primero):\n" + "\n".join(found) if found else "No hay respaldos."
        data = backups.load(backup_id)
        operation = data["operation"]
        if "changed" in data:
            return self._restore_library(data, dry_run)
        if operation == "create":
            return self._restore_created(data, dry_run)
        pid = data["playlist_id"]
        if operation == "playlist_edit":
            before = {k: v for k, v in data["before"].items() if v is not None}
            return self.edit_playlist(pid, dry_run=dry_run, **before)
        if operation == "playlist_unfollow":
            uri = f"spotify:playlist:{pid}"
            summary = f"Volver a tu biblioteca la playlist «{data['name']}»."
            if dry_run:
                return f"{summary}\n\n{PREVIEW}"
            self.set_library([uri], saved=True)
            check = "Comprobado." if self.contains([uri])[0] else "⚠ Al releer no aparece."
            return f"{summary}\n\n{check}"
        return self._restore_tracks(data, dry_run)

    def _restore_tracks(self, data: dict, dry_run: bool) -> str:
        """Prueba primero lo menos invasivo: mover, luego agregar lo que falta y, al final, reescribir."""
        pid = data["playlist_id"]
        meta, current = self.read_playlist(pid, force=True)
        saved = data["tracks"]
        target = [t["uri"] for t in saved]
        if uris_of(current) == target:
            return "La playlist ya está como en el respaldo."
        now = uris_of(current)
        if Counter(now) == Counter(target):
            return self._restore_order(pid, meta, current, target, dry_run)
        missing = Counter(target) - Counter(now)
        if not Counter(now) - Counter(target) and all(t["restorable"] for t in saved if t["uri"] in missing):
            return self._restore_missing(pid, meta, current, saved, list(missing.elements()), dry_run)
        self.check_rewritable(current)
        if not all(t["restorable"] for t in saved):
            raise AppError("El respaldo tiene archivos locales o canciones no disponibles; "
                                  "no se puede restaurar reescribiendo. El detalle está en el archivo JSON.")
        extra = [e for e in current if e.uri not in set(target)]
        summary = (f"Restaurar «{meta.get('name')}» a como estaba: {len(current)} → {len(target)} canciones.\n"
                   "⚠ Se pierde la fecha en que se agregó cada canción.")
        if extra:
            summary += f"\nSaldrían (no estaban en el respaldo):\n{bullet(extra)}"
        if dry_run:
            return f"{summary}\n\n{PREVIEW}"
        backup_id = backups.save("playlist_rewrite", snapshot_data(pid, meta, current))
        self.guarded(backup_id, lambda: self.replace_all(pid, target))
        return self.confirm(pid, target, backup_id, summary)

    def _restore_order(self, pid, meta, current, target, dry_run: bool) -> str:
        """Mismas canciones en otro orden: se mueven, sin perder fechas."""
        free = defaultdict(deque)
        for index, entry in enumerate(current):
            free[entry.uri].append(index)
        moves = reorder_moves(list(range(len(current))), [free[uri].popleft() for uri in target])
        summary = f"Devolver «{meta.get('name')}» al orden del respaldo (se conservan las fechas)."
        if dry_run:
            return f"{summary}\n\n{PREVIEW}"
        backup_id = backups.save("playlist_move", snapshot_data(pid, meta, current))
        self.guarded(backup_id, lambda: self.apply_moves(pid, meta, moves))
        return self.confirm(pid, target, backup_id, summary)

    def _restore_missing(self, pid, meta, current, saved, missing: list, dry_run: bool) -> str:
        """Solo faltan canciones: se agregan y se mueven a su sitio, sin tocar el resto
        (sirve aunque haya canciones no disponibles)."""
        names = {t["uri"]: t["name"] for t in saved}
        summary = (f"Devolver {len(missing)} a «{meta.get('name')}», cada una a su sitio:\n"
                   + "\n".join(f"  - {names[u]}" for u in missing[:100])
                   + "\n⚠ Las que vuelven quedan con la fecha de hoy.")
        if dry_run:
            return f"{summary}\n\n{PREVIEW}"
        backup_id = backups.save("playlist_add", snapshot_data(pid, meta, current))
        target = [t["uri"] for t in saved]

        def apply():
            self.add_uris(pid, missing)
            free = defaultdict(deque)
            for index, uri in enumerate(uris_of(current) + missing):
                free[uri].append(index)
            order = [free[uri].popleft() for uri in target]
            fresh = self.api.get(f"/playlists/{pid}")
            self.apply_moves(pid, fresh, reorder_moves(list(range(len(target))), order))

        self.guarded(backup_id, apply)
        return self.confirm(pid, target, backup_id, summary)

    def apply_moves(self, pid: str, meta: dict, moves) -> None:
        """Cada movimiento usa el snapshot del anterior, para fallar si alguien más la cambia."""
        snapshot = meta.get("snapshot_id")
        for start, insert_before, length in moves:
            result = self.api.request("PUT", f"/playlists/{pid}/items", json={
                "range_start": start, "insert_before": insert_before,
                "range_length": length, "snapshot_id": snapshot})
            snapshot = (result or {}).get("snapshot_id", snapshot)

    def _restore_library(self, data: dict, dry_run: bool) -> str:
        undo_saved = not data["saved"]
        changed = sorted(data["changed"], key=lambda t: t.get("added_at") or "")
        state = self.contains([t["uri"] for t in changed])
        pending = [t for t, has in zip(changed, state) if has != undo_saved]
        if not pending:
            return "No hay nada que restaurar."
        verb = "Volver a guardar" if undo_saved else "Quitar"
        summary = f"{verb} {len(pending)}:\n" + "\n".join(f"  - {t['name']}" for t in pending[:100])
        if undo_saved:
            summary += "\n⚠ La fecha de guardado será la de hoy."
        if dry_run:
            return f"{summary}\n\n{PREVIEW}"
        backup_id = backups.save("library_restore", {"changed": pending, "saved": undo_saved})
        uris = [t["uri"] for t in pending]
        if undo_saved and len(uris) <= 100:
            for uri in uris:  # de una en una para conservar el orden relativo
                self.set_library([uri], saved=True)
        else:
            self.set_library(uris, saved=undo_saved)
        ok = all(has == undo_saved for has in self.contains(uris))
        check = "Comprobado." if ok else "⚠ Al releer no coincide."
        return f"{summary}\n\n{check}\nRespaldo: {backup_id}"

    def _restore_created(self, data: dict, dry_run: bool) -> str:
        uris = [f"spotify:playlist:{p}" for p in data["created"]]
        present = [u for u, has in zip(uris, self.contains(uris)) if has] if uris else []
        if not present:
            return "Las playlists creadas ya no están en tu biblioteca."
        summary = f"Quitar de tu biblioteca {len(present)} playlist(s) creada(s) por ese cambio."
        if dry_run:
            return f"{summary}\n\n{PREVIEW}"
        self.set_library(present, saved=False)
        check = "Comprobado." if not any(self.contains(present)) else "⚠ Alguna sigue ahí."
        return f"{summary}\n\n{check}"
