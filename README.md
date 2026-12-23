# mcp-claude-for-spotify

Servidor MCP local (stdio) para buscar, ordenar y controlar tu biblioteca desde Claude Code.
Proyecto independiente: no está afiliado a Spotify ni a Anthropic, ni respaldado por ellos.

## ⚠ Léelo antes de usarlo

Las condiciones de Spotify para desarrolladores restringen justo este uso:

- [Developer Terms](https://developer.spotify.com/personal/documentation/terms), IV.2.1.a
  (8 de diciembre de 2026): no permiten introducir contenido de Spotify en un modelo de IA.
  Al usar este servidor, Claude recibe nombres de canciones, artistas y playlists.
- [Developer Policy](https://developer.spotify.com/personal/documentation/policy), III.3 y III.13
  (vigente desde el 7 de enero de 2027): no permite crear agentes o asistentes de IA ni analizar
  contenido de Spotify.

Spotify puede revocar tu Client ID o tu acceso. Lee las condiciones y decide bajo tu responsabilidad.
Si buscas una vía autorizada, usa el conector oficial de Spotify para Claude.

## Qué necesitas

- Spotify Premium y un Client ID propio.
- [uv](https://docs.astral.sh/uv/) (instala Python 3.11+ si hace falta) y Claude Code.

## Instalación

1. En <https://developer.spotify.com/dashboard> crea una app, marca **Web API** y agrega este
   Redirect URI exacto: `http://127.0.0.1:8888/callback`. Copia el **Client ID**.
   No uses el Client Secret ni publiques tu Client ID.
2. Descarga el repositorio, entra a su carpeta y ejecuta:

   ```bash
   bash instalar.sh
   ```

   Pide el Client ID, abre el navegador para autorizar y registra el servidor. Después reinicia Claude Code.

La sesión dura 180 días; después vuelve a ejecutar `bash instalar.sh`. Otros comandos:
`uv run mcp-claude-for-spotify status` y `logout`.

## Herramientas

| Grupo | Herramientas |
|---|---|
| Leer y buscar | `list_playlists`, `list_tracks`, `search`, `top_and_recent` |
| Limpiar | `find_duplicates`, `remove_liked`, `save_liked` |
| Playlists | `create_playlist`, `add_to_playlist`, `remove_from_playlist`, `move_tracks`, `rewrite_playlist`, `copy_or_merge_playlists`, `edit_playlist`, `unfollow_playlist` |
| Otros | `follow_artist`, `unfollow_artist`, `playback`, `restore_backup`, `quota_status` |

Ejemplos: «muéstrame las repetidas de mis Me gusta», «une estas dos playlists en una nueva».

## Skill DJ

Con `/dj` Claude ordena una playlist según la ocasión (previa, fiesta, gym, carro). `instalar.sh` la
enlaza en tus skills. También recomienda canciones para
complementarla y comprueba que existan. No mezcla audio: la energía y el ritmo son estimaciones. Tus gustos quedan en
`~/.config/mcp-claude-for-spotify/dj.md`, fuera del repositorio.

## Seguridad

- Todo cambio es primero una vista previa (`dry_run=true`); el servidor rechaza aplicar uno que no se
  haya previsualizado. Antes de aplicarlo guarda un respaldo.
- Los nombres de canciones y playlists se limpian de saltos de línea para que no finjan instrucciones.
- Reescribir una playlist pierde la fecha en que se agregó cada canción; `move_tracks` la conserva.
- No reescribe si hay archivos locales o canciones no disponibles.
- El token y los respaldos quedan en tu carpeta de usuario, fuera del repositorio:
  `~/.config/mcp-claude-for-spotify` y `~/.local/share/mcp-claude-for-spotify`
  (en Windows, `%APPDATA%` y `%LOCALAPPDATA%`).

## Límites de la API (diciembre de 2026)

Sin `audio-features` ni recomendaciones; búsqueda de 10 en 10. El orden por género o energía es una
estimación de Claude, no un dato de Spotify. Las playlists editoriales de Spotify no se pueden leer.

## Cuota

Spotify limita las peticiones de tu app. Antes de cambiar una playlist se comprueba su
`snapshot_id` (1 petición) y solo se vuelve a leer entera si cambió. `move_tracks` mueve
únicamente lo que está fuera de orden, una petición por bloque, y la vista previa dice cuántas.

Spotify no publica el límite. La herramienta cuenta sus peticiones y, cuando la cuota se agota,
anota cuántas llevaba y cuánto hay que esperar; `quota_status` lo muestra y `move_tracks` avisa
si puede que no alcance. Los registros (`peticiones.log`, `cortes.log`) quedan junto a los respaldos.

## Desarrollo

```bash
uv run python -m unittest discover -s tests
```

Las pruebas usan un Spotify simulado y no tocan ninguna cuenta. Dependencias fijadas en `uv.lock`.
Probado en Linux (WSL); en macOS y Windows todavía no.

Licencia MIT.
