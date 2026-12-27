"""Rutas y archivos privados. Todo vive en la carpeta del usuario, nunca en el repo."""
import json
import os
import re
from pathlib import Path

from .errors import AppError

REDIRECT_URI = "http://127.0.0.1:8888/callback"
SCOPES = (
    "user-library-read user-library-modify playlist-read-private "
    "playlist-read-collaborative playlist-modify-private playlist-modify-public "
    "user-top-read user-read-recently-played user-read-playback-state "
    "user-modify-playback-state user-follow-read "
    "user-follow-modify"
)


def _base(env_var: str, windows_var: str, fallback: str) -> Path:
    """Carpeta del usuario según el sistema. MCP_SPOTIFY_HOME la reemplaza (lo usan las pruebas)."""
    if os.environ.get("MCP_SPOTIFY_HOME"):
        return Path(os.environ["MCP_SPOTIFY_HOME"])
    if os.name == "nt":
        return Path(os.environ.get(windows_var) or Path.home()) / "mcp-claude-for-spotify"
    return Path(os.environ.get(env_var) or Path.home() / fallback) / "mcp-claude-for-spotify"


def config_dir() -> Path:
    return _base("XDG_CONFIG_HOME", "APPDATA", ".config")


def backup_dir() -> Path:
    return _base("XDG_DATA_HOME", "LOCALAPPDATA", ".local/share") / "respaldos"


def write_private(path: Path, data: dict) -> None:
    """Escritura atómica; en Linux y macOS queda legible solo para el dueño."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except ValueError:
        raise AppError(f"El archivo {path} está dañado. Bórralo y vuelve a intentarlo.") from None


def client_id() -> str | None:
    """La variable de entorno gana sobre el archivo guardado."""
    env = os.environ.get("MCP_SPOTIFY_CLIENT_ID")
    if env:
        return env.strip()
    data = read_json(config_dir() / "config.json")
    return data.get("client_id") if data else None


def save_client_id(value: str) -> None:
    value = value.strip()
    if not re.fullmatch(r"[0-9a-fA-F]{32}", value):
        raise ValueError("El Client ID debe tener 32 caracteres (0-9 y a-f).")
    write_private(config_dir() / "config.json", {"client_id": value})
