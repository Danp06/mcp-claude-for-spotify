import unittest

from base import PID, Case, track

from mcp_claude_for_spotify import duplicates
from mcp_claude_for_spotify.errors import AppError
from mcp_claude_for_spotify.models import entry_from, parse_numbers
from mcp_claude_for_spotify.playlists import reorder_moves


def entries(*specs):
    return [entry_from(track(n, **kw), at) for n, (at, kw) in enumerate(specs, 1)]


class Duplicates(unittest.TestCase):
    def test_seguras_ignoran_tildes_mayusculas_y_feat(self):
        items = entries(("2026-01-01", {"name": "Canción (feat. Otra)"}),
                        ("2026-03-01", {"name": "CANCION", "ms": 208_000}),
                        ("2026-02-01", {"name": "Canción feat. Otra"}))
        safe, review = duplicates.find(items)
        self.assertEqual([(g.keep, g.drop) for g in safe], [(2, [1, 3])])
        self.assertEqual(review, [])

    def test_van_a_revisar(self):
        for other in ({"name": "Tema - Remix"}, {"name": "Tema (slowed)"}, {"name": "Tema - En Vivo"},
                      {"name": "Tema", "explicit": True}, {"name": "Tema", "artists": ("Otro",)},
                      {"name": "Tema", "ms": 210_000}):
            safe, review = duplicates.find(entries(("2026-01-01", {"name": "Tema"}), ("2026-01-02", other)))
            self.assertEqual((safe, [g.numbers for g in review]), ([], [[1, 2]]), other)

    def test_titulos_iguales_sin_relacion_no_se_agrupan(self):
        safe, review = duplicates.find(entries(("", {"name": "Home", "artists": ("A",)}),
                                               ("", {"name": "Home", "artists": ("B",), "ms": 300_000})))
        self.assertEqual((safe, review), ([], []))

    def test_no_disponibles_sin_datos_no_cuentan(self):
        self.assertEqual(duplicates.find([entry_from(None), entry_from(None)]), ([], []))

    def test_muestra_el_ano_del_album(self):
        song = {"type": "track", "uri": "u", "name": "X", "album": {"release_date": "2004-07-13"}}
        self.assertIn("álbum de 2004", entry_from(song).line())
        self.assertEqual(entry_from({**song, "album": {"release_date": None}}).line(), "X")

    def test_numeros(self):
        self.assertEqual(parse_numbers("3,1,5-7", 10), [3, 1, 5, 6, 7])
        for bad in ("0", "11", "a", "1,1", "5-2", ""):
            with self.assertRaises(AppError):
                parse_numbers(bad, 10)

    def test_movimientos(self):
        import random
        for _ in range(300):
            target = random.sample(range(9), 9)
            order = list(range(9))
            for start, before, length in reorder_moves(order, target):
                block = order[start:start + length]
                del order[start:start + length]
                at = before if before < start else before - length
                order[at:at] = block
            self.assertEqual(order, target)


class Liked(Case):
    def setUp(self):
        super().setUp()
        uris = self.fake.add_tracks(*[track(n) for n in range(90)])
        self.fake.liked = [(u, f"2026-01-01T00:00:{n % 60:02d}Z") for n, u in enumerate(uris)]
        self.svc.list_tracks("liked")

    def remove(self, **kw):
        return self.svc.change_library("remove_liked", "L1", "1-85", "track", False, "Quitar", **kw)

    def test_dry_run_no_escribe_ni_respalda(self):
        self.assertIn("Vista previa", self.remove(dry_run=True))
        self.assertEqual(self.fake.writes(), [])
        self.assertEqual(self.backups(), [])

    def test_quita_en_lotes_de_40_respalda_y_restaura(self):
        before = [u for u, _ in self.fake.liked]
        out = self.remove(dry_run=False)
        self.assertIn("Comprobado", out)
        self.assertEqual([len(c[2]["uris"].split(",")) for c in self.fake.writes()], [40, 40, 5])
        self.assertEqual(len(self.fake.liked), 5)
        backup_id = out.rsplit("Respaldo: ", 1)[1]
        self.svc.restore_backup(backup_id)
        self.assertEqual(len(self.fake.liked), 5)
        self.assertIn("Comprobado", self.svc.restore_backup(backup_id, dry_run=False))
        self.assertEqual({u for u, _ in self.fake.liked}, set(before))


class Playlist(Case):
    def test_lee_item_y_pagina_de_100(self):
        self.playlist(*[track(n) for n in range(250)])
        self.assertEqual(len(self.svc.store.get("L1").entries), 250)
        self.assertEqual(self.svc.store.get("L1").entries[249].name, "Canción 249")

    def test_agregar_avisa_repetidas_y_usa_lotes_de_100(self):
        self.fake.playlist(self.fake.add_tracks(track(1)))
        self.fake.add_tracks(*[track(n) for n in range(2, 232)])
        self.fake.liked = [(u, "2026-01-01") for u in self.fake.catalog]
        self.svc.list_tracks("liked")
        out = self.svc.add_to_playlist(PID, "L1", "1-231", dry_run=False)
        self.assertIn("Ya están", out)
        self.assertEqual([len(c[3]["uris"]) for c in self.fake.writes()], [100, 100, 30])
        self.assertEqual(len(self.uris()), 231)

    def test_quitar_usa_items(self):
        lid = self.playlist(track(1), track(2), track(3))
        self.svc.remove_from_playlist(lid, "2", dry_run=False)
        self.assertEqual(self.fake.writes()[0][3]["items"], [{"uri": track(2)["uri"]}])
        self.assertEqual(len(self.uris()), 2)

    def test_quitar_una_uri_doble_se_rechaza(self):
        lid = self.playlist(track(1), track(1), track(2))
        with self.assertRaisesRegex(AppError, "rewrite_playlist"):
            self.svc.remove_from_playlist(lid, "1", dry_run=False)
        self.assertEqual(self.fake.writes(), [])

    def test_mover_conserva_todo_y_no_reescribe(self):
        lid = self.playlist(*[track(n) for n in range(6)])
        start = list(self.uris())
        out = self.svc.move_tracks(lid, "5,2", 1, dry_run=False)
        self.assertEqual(self.uris(), [start[i] for i in (4, 1, 0, 2, 3, 5)])
        self.assertIn("Comprobado", out)
        self.assertTrue(all("uris" not in c[3] for c in self.fake.writes()))

    def test_releer_sin_cambios_cuesta_una_peticion(self):
        lid = self.playlist(*[track(n) for n in range(250)])
        self.fake.calls.clear()
        self.svc.move_tracks(lid, "250", 1)
        self.assertEqual(len(self.fake.calls), 1)

    def test_mover_una_cancion_es_un_solo_movimiento(self):
        for source, destination in ((0, 249), (249, 0), (100, 30)):
            target = list(range(250))
            target.insert(destination, target.pop(source))
            self.assertEqual(len(reorder_moves(list(range(250)), target)), 1)

    def test_se_detiene_si_cambio(self):
        lid = self.playlist(track(1), track(2))
        self.uris().reverse()
        with self.assertRaisesRegex(AppError, "cambió"):
            self.svc.rewrite_playlist(lid, order="2,1", dry_run=False)
        self.assertEqual(self.fake.writes(), [])

    def test_reescribir_en_lotes_y_restaurar(self):
        lid = self.playlist(*[track(n) for n in range(230)])
        start = list(self.uris())
        out = self.svc.rewrite_playlist(lid, order=",".join(map(str, range(230, 0, -1))), dry_run=False)
        self.assertEqual(self.uris(), start[::-1])
        self.assertEqual([(c[0], len(c[3]["uris"])) for c in self.fake.writes()],
                         [("PUT", 100), ("POST", 100), ("POST", 30)])
        self.svc.restore_backup(out.rsplit("Respaldo: ", 1)[1], dry_run=False)
        self.assertEqual(self.uris(), start)

    def test_reescribir_quita_la_copia_de_una_uri_doble(self):
        lid = self.playlist(track(1), track(1), track(2))
        self.svc.rewrite_playlist(lid, order="1,3", dry_run=False)
        self.assertEqual(len(self.uris()), 2)

    def test_reescribir_no_pierde_canciones_sin_pedirlo(self):
        lid = self.playlist(track(1), track(2), track(3))
        with self.assertRaisesRegex(AppError, "se perderían"):
            self.svc.rewrite_playlist(lid, order="3,1", dry_run=False)
        self.svc.rewrite_playlist(lid, order="3,1", remove="2", dry_run=False)
        self.assertEqual(len(self.uris()), 2)

    def test_reescribir_se_detiene_con_locales_o_no_disponibles(self):
        for bad in (track(9, is_local=True), track(9, is_playable=False), None):
            self.fake.playlist(self.fake.add_tracks(track(1)) + ["spotify:track:roto"])
            self.fake.catalog["spotify:track:roto"] = bad
            self.svc.list_tracks(PID)
            lid = f"L{len(self.svc.store.listings)}"
            with self.assertRaisesRegex(AppError, "No reescribo"):
                self.svc.rewrite_playlist(lid, remove="1", dry_run=False)
        self.assertEqual(self.fake.writes(), [])

    def test_fallo_a_medias_indica_el_respaldo(self):
        import httpx
        lid = self.playlist(*[track(n) for n in range(150)])
        self.fake.fail.append(("POST", "/items", httpx.Response(500)))
        with self.assertRaisesRegex(AppError, "Respaldo: .*playlist_rewrite"):
            self.svc.rewrite_playlist(lid, remove="1", dry_run=False)

    def test_unir_sin_repetidas(self):
        lid = self.playlist(track(1), track(2), track(1))
        spec = [{"name": "Nueva", "sources": [{"list_id": lid}, {"list_id": lid, "numbers": "2"}]}]
        self.svc.copy_or_merge(spec)
        self.assertEqual(self.fake.writes(), [])
        out = self.svc.copy_or_merge(spec, dry_run=False)
        new = next(p for p in self.fake.playlists if p != PID)
        self.assertEqual(len(self.uris(new)), 2)
        self.assertEqual(len(self.uris()), 3)
        self.svc.restore_backup(out.rsplit("Respaldo: ", 1)[1], dry_run=False)
        self.assertNotIn(f"spotify:playlist:{new}", self.fake.library)

    def test_editar_y_dejar_de_seguir(self):
        self.playlist(track(1))
        self.assertIn("Comprobado", self.svc.edit_playlist(PID, name="Otra", dry_run=False))
        out = self.svc.unfollow_playlist(PID, dry_run=False)
        self.assertNotIn(f"spotify:playlist:{PID}", self.fake.library)
        self.svc.restore_backup(out.rsplit("Respaldo: ", 1)[1], dry_run=False)
        self.assertIn(f"spotify:playlist:{PID}", self.fake.library)


class Player(Case):
    def test_sin_dispositivo_activo_lo_explica(self):
        self.fake.devices = [{"id": "d1", "name": "Teléfono", "is_active": False}]
        with self.assertRaisesRegex(AppError, "dispositivo activo"):
            self.svc.playback("pause")
        self.svc.playback("next", device="telé")
        self.assertEqual(self.fake.calls[-1][:3], ("POST", "/me/player/next", {"device_id": "d1"}))


if __name__ == "__main__":
    unittest.main()
