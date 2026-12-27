<p align="center"><img src="assets/portada.svg" alt="Tu Spotify, desde Claude Code: buscar, limpiar, organizar y reproducir. Incluye una skill de DJ." width="100%"></p>

# mcp-claude-for-spotify

**Servidor MCP que conecta Claude Code con tu cuenta de Spotify.** Busca música, limpia tus Me gusta,
organiza tus playlists y controla lo que suena, escribiéndolo con tus palabras. Incluye una skill de DJ
para ordenar playlists.

[**Instalarlo**](#instalación) · [Qué puedes hacer](#qué-puedes-hacer) · [Skill de DJ](#skill-de-dj) · [Léelo antes de usarlo](#-léelo-antes-de-usarlo)

![Python 3.11 o superior](https://img.shields.io/badge/Python-3.11%2B-2456e6)
![Licencia MIT](https://img.shields.io/badge/licencia-MIT-e5402b)
[![Pruebas](https://github.com/Danp06/mcp-claude-for-spotify/actions/workflows/pruebas.yml/badge.svg)](https://github.com/Danp06/mcp-claude-for-spotify/actions/workflows/pruebas.yml)

> *English: a local MCP server that connects Claude Code to your Spotify account to search, clean up,
> organize and play your music. Includes a DJ skill for sequencing playlists. Docs are in Spanish.*

## Qué puedes hacer

| | Con el servidor puedes | Por ejemplo |
|---|---|---|
| **Buscar** | Encontrar canciones, artistas, álbumes y playlists, y ver lo que más escuchas | «¿Cuáles son mis artistas más escuchados este mes?» |
| **Limpiar** | Detectar repetidas y quitar o guardar canciones en Me gusta | «Busca canciones repetidas en mis Me gusta» |
| **Organizar** | Crear, copiar, unir, reordenar y editar playlists | «Une estas dos playlists en una nueva, sin repetidas» |
| **Reproducir** | Poner, pausar, saltar y agregar canciones a la cola | «Pon esta playlist en el computador» |
| **Deshacer** | Volver atrás con el respaldo de cada cambio | «Deshaz el último cambio de esa playlist» |

Antes de cambiar tu biblioteca, te muestra qué va a hacer y espera tu confirmación.

## Skill de DJ

El extra de este proyecto. El servidor da las herramientas; la skill `/dj` le enseña a Claude a ordenar
con criterio: por dónde empezar, cuándo subir la energía, cuándo dar un respiro y cómo cambiar de género.

| Sirve para | Por ejemplo |
|---|---|
| Ordenar una playlist | «/dj ordena mi playlist Viernes para una fiesta» |
| Crear una playlist | «/dj crea una playlist de salsa para un viaje, de unas dos horas» |
| Recomendar canciones | «/dj recomienda canciones que encajen en esta playlist» |
| Dividir una lista grande | «/dj separa mis Me gusta en playlists por género» |

Es opcional: el servidor funciona igual sin ella. No mezcla audio, y la energía y el tempo son
estimaciones de Claude, porque la API de Spotify no entrega esos datos. Las reglas y sus fuentes están en
[criterios.md](.claude/skills/dj/criterios.md); tus gustos se guardan en tu equipo y mandan sobre ellas.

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

Proyecto independiente: no está afiliado a Spotify ni a Anthropic, ni respaldado por ellos.

## Instalación

Necesitas Spotify Premium, [Claude Code](https://claude.com/claude-code) y [uv](https://docs.astral.sh/uv/),
que instala Python si te hace falta.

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

Empieza por algo que no cambia nada: «lee mis Me gusta y muéstrame las repetidas».

La sesión dura 180 días; para renovarla, vuelve a ejecutar `bash instalar.sh`. Para ver su estado o
cerrarla: `uv run mcp-claude-for-spotify status` y `logout`.

## Tu música, bajo tu control

- **Vista previa obligatoria.** El servidor rechaza cualquier cambio en tu biblioteca que no se haya
  mostrado antes. Quien confirma eres tú: no des permiso permanente a las herramientas que cambian algo.
- **Respaldo antes de cada cambio.** `restore_backup` lo deshace. Algunas restauraciones pierden la fecha
  en que agregaste las canciones; la vista previa te lo dice.
- **Ordenar conserva las fechas** y no toca archivos locales ni canciones no disponibles.
- **Sin servidores propios ni telemetría.** El token y los respaldos quedan en tu carpeta de usuario. Lo que
  Claude lee de tu biblioteca sí pasa por Anthropic.
- **Protección contra nombres tramposos.** Quita saltos de línea y texto invisible de los nombres de
  canciones y playlists, donde alguien podría esconder instrucciones para Claude.
- **Inicio de sesión con PKCE.** Nunca pide tu Client Secret ni tu contraseña.

El reproductor (reproducir, pausar, cola) responde al instante, sin vista previa.

## Detalles técnicos

<details>
<summary><b>Las 20 herramientas</b></summary>

| Grupo | Herramientas |
|---|---|
| Leer y buscar | `list_playlists`, `list_tracks`, `search`, `top_and_recent` |
| Limpiar | `find_duplicates`, `remove_liked`, `save_liked` |
| Playlists | `create_playlist`, `add_to_playlist`, `remove_from_playlist`, `move_tracks`, `rewrite_playlist`, `copy_or_merge_playlists`, `edit_playlist`, `unfollow_playlist` |
| Otros | `follow_artist`, `unfollow_artist`, `playback`, `restore_backup`, `quota_status` |

</details>

<details>
<summary><b>Límites de la API (diciembre de 2026)</b></summary>

Sin `audio-features` ni recomendaciones; búsqueda de 10 en 10. El orden por género o energía es una
estimación de Claude, no un dato de Spotify. Las playlists editoriales de Spotify no se pueden leer.

</details>

<details>
<summary><b>Cuota: cómo gasta pocas peticiones</b></summary>

Spotify limita las peticiones de tu app. Antes de cambiar una playlist se comprueba su
`snapshot_id` (1 petición) y solo se vuelve a leer entera si cambió. `move_tracks` mueve
únicamente lo que está fuera de orden, una petición por bloque, y la vista previa dice cuántas.

Spotify no publica el límite. La herramienta cuenta sus peticiones y, cuando la cuota se agota,
anota cuántas llevaba y cuánto hay que esperar; `quota_status` lo muestra y `move_tracks` avisa
si puede que no alcance. Los registros (`peticiones.log`, `cortes.log`) quedan junto a los respaldos.

</details>

<details>
<summary><b>Dónde quedan tus archivos</b></summary>

- Linux y macOS: `~/.config/mcp-claude-for-spotify` y `~/.local/share/mcp-claude-for-spotify`.
- Windows: `%APPDATA%` y `%LOCALAPPDATA%`.

</details>

## Desarrollo

Empieza por [cómo funciona por dentro](docs/como-funciona.md): el recorrido de un cambio, las decisiones
de diseño y cómo agregar una herramienta.

```bash
uv run python -m unittest discover -s tests
```

| Carpeta | Qué hay |
|---|---|
| `src/mcp_claude_for_spotify/` | El servidor: `server.py` declara las herramientas; `library.py` y `playlists.py` hacen el trabajo |
| `.claude/skills/dj/` | La skill DJ, sus criterios y el verificador de orden |
| `docs/` | Cómo funciona por dentro |
| `tests/` | Pruebas con un Spotify simulado; no tocan ninguna cuenta |

Dependencias fijadas en `uv.lock`. Las pruebas corren en Linux y macOS. El uso real se ha
probado en Linux (WSL); en Windows, todavía no.

Licencia [MIT](LICENSE).
