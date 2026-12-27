"""OAuth Authorization Code con PKCE (sin Client Secret) y guardado del token."""
import base64
import contextlib
import hashlib
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from . import config
from .errors import LoginRequired, AppError

AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
LOGIN_HINT = "Ejecuta `mcp-claude-for-spotify login` en una terminal."


def new_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def authorize_url(client_id: str, state: str, challenge: str) -> str:
    return AUTHORIZE_URL + "?" + urlencode({
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": config.REDIRECT_URI,
        "state": state,
        "scope": config.SCOPES,
        "code_challenge_method": "S256",
        "code_challenge": challenge,
    })


def parse_callback(path: str, state: str) -> str:
    """Devuelve el código de autorización o falla. `state` se comprueba primero."""
    query = parse_qs(urlsplit(path).query)
    received = query.get("state", [""])[0]
    if not secrets.compare_digest(received.encode(), state.encode()):
        raise AppError("El `state` no coincide: se ignora esa respuesta.")
    if "error" in query:
        raise LoginRequired(f"Spotify rechazó el acceso: {query['error'][0]}")
    code = query.get("code", [""])[0]
    if not code:
        raise AppError("La respuesta no trae código de autorización.")
    return code


@contextlib.contextmanager
def _file_lock():
    """Evita que dos sesiones refresquen a la vez (Spotify puede rotar el token)."""
    config.config_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        import fcntl
    except ImportError:  # Windows
        yield
        return
    with open(config.config_dir() / "token.lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield


class TokenManager:
    """Entrega un token vigente y lo renueva cuando hace falta."""

    def __init__(self, http: httpx.Client, clock=time.time):
        self.http = http
        self.clock = clock
        self._lock = threading.Lock()

    @property
    def path(self):
        return config.config_dir() / "token.json"

    def load(self) -> dict:
        data = config.read_json(self.path)
        if not data:
            raise LoginRequired(f"Todavía no has iniciado sesión. {LOGIN_HINT}")
        return data

    def store(self, response: dict, previous: dict | None = None) -> dict:
        """Guarda la respuesta de Spotify. Si no trae refresh_token, conserva el anterior."""
        previous = previous or {}
        data = {
            "access_token": response["access_token"],
            "refresh_token": response.get("refresh_token") or previous.get("refresh_token"),
            "expires_at": self.clock() + int(response.get("expires_in", 3600)),
            "scope": response.get("scope") or previous.get("scope", ""),
            "authorized_at": previous.get("authorized_at") or self.clock(),
        }
        config.write_private(self.path, data)
        return data

    def access_token(self, rejected: str | None = None) -> str:
        """Token vigente. `rejected` es uno que la API acaba de rechazar con 401."""
        with self._lock:
            data = self.load()
            if data["access_token"] != rejected and data["expires_at"] - 60 > self.clock():
                return data["access_token"]
            with _file_lock():
                data = self.load()  # otra sesión pudo haberlo refrescado
                if data["access_token"] != rejected and data["expires_at"] - 60 > self.clock():
                    return data["access_token"]
                return self._refresh(data)["access_token"]

    def _refresh(self, data: dict) -> dict:
        """Renueva la sesión. Solo borra el token si Spotify dice que ya no sirve, no si falla la red."""
        client_id = config.client_id()
        if not client_id or not data.get("refresh_token"):
            raise LoginRequired(f"Falta información de sesión. {LOGIN_HINT}")
        try:
            response = self.http.post(TOKEN_URL, data={
                "grant_type": "refresh_token",
                "refresh_token": data["refresh_token"],
                "client_id": client_id,
            })
        except httpx.HTTPError as exc:
            raise AppError(f"No pude renovar la sesión (red): {type(exc).__name__}.") from None
        if response.status_code != 200:
            error = _oauth_error(response)
            if error == "invalid_grant":
                self.path.unlink(missing_ok=True)
                raise LoginRequired(f"La sesión venció o fue revocada. {LOGIN_HINT}")
            raise AppError(f"No pude renovar la sesión (HTTP {response.status_code}, {error}).")
        return self.store(response.json(), previous=data)


def _oauth_error(response: httpx.Response) -> str:
    try:
        return str(response.json().get("error", "desconocido"))
    except ValueError:
        return "desconocido"


def open_browser(url: str) -> bool:
    """En WSL abre el navegador de Windows; en el resto, el del sistema."""
    if os.environ.get("WSL_DISTRO_NAME") and shutil.which("powershell.exe"):
        quoted = url.replace("'", "''")
        done = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", f"Start-Process '{quoted}'"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        return done.returncode == 0
    return webbrowser.open(url)


def login(timeout: float = 300) -> None:
    """Autoriza la cuenta: abre el navegador y espera la respuesta en 127.0.0.1:8888."""
    client_id = config.client_id()
    if not client_id:
        raise AppError("Falta el Client ID: `mcp-claude-for-spotify login --client-id TU_CLIENT_ID`.")
    verifier, challenge = new_pkce()
    state = secrets.token_urlsafe(24)
    result: dict = {}

    class Handler(BaseHTTPRequestHandler):
        timeout = 5  # una conexión abierta y muda no puede bloquear el login

        def do_GET(self):
            if urlsplit(self.path).path != "/callback":
                self.send_error(404)
                return
            try:
                result["code"] = parse_callback(self.path, state)
                status, text = 200, "Listo. Ya puedes cerrar esta pestaña."
            except LoginRequired as exc:
                result["error"] = str(exc)
                status, text = 400, str(exc)
            except AppError as exc:
                status, text = 400, str(exc)
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(text.encode("utf-8"))

        def log_message(self, *args):  # no registrar la URL: lleva el código
            pass

    try:
        server = HTTPServer(("127.0.0.1", 8888), Handler)
    except OSError:
        raise AppError("El puerto 8888 está ocupado. Ciérralo y vuelve a intentar.") from None
    server.timeout = 1
    url = authorize_url(client_id, state, challenge)
    print(f"Abriendo el navegador. Si no abre, entra a:\n{url}\n", file=sys.stderr)
    open_browser(url)
    deadline = time.monotonic() + timeout
    with server:
        while not result and time.monotonic() < deadline:
            server.handle_request()
    if "error" in result:
        raise LoginRequired(result["error"])
    if "code" not in result:
        raise AppError("Se acabó el tiempo sin respuesta del navegador.")

    with httpx.Client(timeout=30) as http:
        try:
            response = http.post(TOKEN_URL, data={
                "grant_type": "authorization_code",
                "code": result["code"],
                "redirect_uri": config.REDIRECT_URI,
                "client_id": client_id,
                "code_verifier": verifier,
            })
        except httpx.HTTPError as exc:
            raise AppError(f"No pude pedir el token (red): {type(exc).__name__}.") from None
        if response.status_code != 200:
            raise AppError(
                f"Spotify no entregó el token (HTTP {response.status_code}, {_oauth_error(response)}).")
        with _file_lock():
            TokenManager(http).store(response.json())
