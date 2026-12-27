#!/usr/bin/env bash
# Instala, inicia sesión y registra el servidor en Claude Code. Se puede repetir sin problema
# (también sirve para renovar la sesión cuando venza).
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
NAME=mcp-claude-for-spotify

command -v uv >/dev/null || { echo "Falta uv: https://docs.astral.sh/uv/"; exit 1; }
command -v claude >/dev/null || { echo "Falta Claude Code."; exit 1; }

echo "Aviso: las condiciones de Spotify restringen usar su contenido con IA (ver README.md)."
echo "Preparando…"
uv sync --frozen --quiet

config="${MCP_SPOTIFY_HOME:-${XDG_CONFIG_HOME:-$HOME/.config}/$NAME}/config.json"
args=()
if [[ ! -f "$config" && -z "${MCP_SPOTIFY_CLIENT_ID:-}" ]]; then
  echo
  echo "En https://developer.spotify.com/dashboard tu app debe tener este Redirect URI:"
  echo "    http://127.0.0.1:8888/callback"
  read -rp "Pega aquí tu Client ID y pulsa Enter: " client_id
  [[ -n "$client_id" ]] || { echo "No escribiste nada; no hice cambios."; exit 1; }
  args=(--client-id "$client_id")
fi

uv run --frozen "$NAME" login ${args[@]+"${args[@]}"}  # así también sirve en el bash viejo de macOS

# se registra de nuevo por si moviste la carpeta
claude mcp remove --scope user "$NAME" >/dev/null 2>&1 || true
claude mcp add --scope user "$NAME" -- uv run --directory "$PWD" --frozen "$NAME"

# la skill DJ, disponible desde cualquier carpeta (no pisa una que ya tengas)
skills="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills"
mkdir -p "$skills"
[[ -e "$skills/dj" || -L "$skills/dj" ]] || ln -s "$PWD/.claude/skills/dj" "$skills/dj"

echo
echo "Listo. Cierra Claude Code, ábrelo de nuevo y escribe:"
echo "    Lee mis Me gusta, muéstrame las repetidas y no borres nada hasta que yo diga que sí."
