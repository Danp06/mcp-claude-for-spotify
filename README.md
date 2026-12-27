<p align="center"><img src="assets/portada.svg" alt="Curva de energía de una playlist: abrir, subir, pico, respiro, pico y cerrar" width="100%"></p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%2B-5e5ce6" alt="Python 3.11 o superior">
  <img src="https://img.shields.io/badge/licencia-MIT-ff7a59" alt="Licencia MIT">
</p>

Servidor MCP local para buscar, limpiar, crear y ordenar tus playlists hablando con Claude Code, con una
skill que las arma con criterio de DJ. **Nada cambia sin mostrarte antes una vista previa.**

> *English: a local MCP server and DJ skill that let Claude Code clean up, build and sequence your Spotify
> playlists. Every change is previewed and backed up first. Docs and messages are in Spanish.*

Proyecto independiente: no está afiliado a Spotify ni a Anthropic, ni respaldado por ellos.

## Qué le puedes pedir

| Tú dices | Lo que pasa |
|---|---|
| «Muéstrame las repetidas de mis Me gusta» | Separa las copias seguras de los remix y versiones que decides tú |
| «/dj ordena esta playlist para una fiesta» | La lleva por una curva: calentar, subir, pico, respiro, pico y bajar |
| «/dj créame dos horas para el carro» | Escoge entre lo tuyo, propone algo nuevo y la arma en olas suaves |
| «/dj organiza mis Me gusta en listas» | Propone grupos y crea las playlists; la original no se toca |
| «Deshaz lo último» | Lo restaura desde el respaldo que guardó antes de cambiar |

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
2. Descarga el repositorio y ejecuta el instalador:

   ```bash
   git clone https://github.com/Danp06/mcp-claude-for-spotify.git
   cd mcp-claude-for-spotify
   bash instalar.sh
   ```

   Pide el Client ID, abre el navegador para autorizar y registra el servidor. Después reinicia Claude Code.

La sesión dura 180 días; después vuelve a ejecutar `bash instalar.sh`. Otros comandos:
`uv run mcp-claude-for-spotify status` y `logout`.

## Modo DJ

`/dj` crea, ordena, complementa y divide playlists. `instalar.sh` lo enlaza en tus skills.

1. **Estima** energía, tempo y género de cada canción. La API no da esos datos, así que son
   estimaciones de Claude, no mediciones.
2. **Ordena** según la ocasión: previa, fiesta, gym, carro, tranquilo o para todo.
3. **Comprueba** el resultado con un script: que no falte ni sobre ninguna, que no suene el mismo
   artista dos veces seguidas y que no haya saltos bruscos.
4. **Te lo muestra** y solo lo aplica cuando dices que sí.

Las reglas y sus fuentes están en [criterios.md](.claude/skills/dj/criterios.md), que distingue lo que
dice una fuente de lo que es criterio propio. No mezcla audio. Tus gustos quedan en
`~/.config/mcp-claude-for-spotify/dj.md`, fuera del repositorio, y mandan sobre los criterios.

## Herramientas

| Grupo | Herramientas |
|---|---|
| Leer y buscar | `list_playlists`, `list_tracks`, `search`, `top_and_recent` |
| Limpiar | `find_duplicates`, `remove_liked`, `save_liked` |
| Playlists | `create_playlist`, `add_to_playlist`, `remove_from_playlist`, `move_tracks`, `rewrite_playlist`, `copy_or_merge_playlists`, `edit_playlist`, `unfollow_playlist` |
| Otros | `follow_artist`, `unfollow_artist`, `playback`, `restore_backup`, `quota_status` |

## Seguridad

- Todo cambio es primero una vista previa (`dry_run=true`); el servidor rechaza aplicar uno que no se
  haya previsualizado. Antes de aplicarlo guarda un respaldo.
  Ese paso evita errores, pero quien confirma eres tú: no des permiso permanente a las herramientas que
  cambian algo. Las de solo lectura van marcadas como tales.
- A los nombres de canciones y playlists se les quitan saltos de línea y texto invisible, para que nadie
  esconda ahí instrucciones para Claude.
- Inicio de sesión con PKCE, sin Client Secret; el token solo viaja a Spotify, por HTTPS.
- No usa telemetría ni servidores propios. Lo que Claude lee de tu biblioteca sí pasa por Anthropic.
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

| Carpeta | Qué hay |
|---|---|
| `src/mcp_claude_for_spotify/` | El servidor: `server.py` declara las herramientas; `library.py` y `playlists.py` hacen el trabajo |
| `.claude/skills/dj/` | La skill DJ, sus criterios y el verificador de orden |
| `tests/` | Pruebas con un Spotify simulado; no tocan ninguna cuenta |

Dependencias fijadas en `uv.lock`. Probado en Linux (WSL); en macOS y Windows todavía no.

Licencia [MIT](LICENSE).
