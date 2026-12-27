"""Cliente HTTP: reintentos, 429, paginación y lotes."""
import logging
import re
import time

import httpx

from . import usage
from .auth import TokenManager
from .errors import ApiError, AppError

BASE_URL = "https://api.spotify.com/v1"
MAX_WAIT = 60
log = logging.getLogger("mcp-claude-for-spotify")
# saltos de línea, controles y marcas que invierten el texto
_UNSAFE = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]+")
# caracteres que no se ven pero un modelo sí lee: sirven para esconder instrucciones
_INVISIBLE = re.compile("[\u200b\u200e\u200f\u061c\u2060-\u2064\ufeff\U000e0000-\U000e007f]+")


def clean_text(text: str) -> str:
    return _UNSAFE.sub(" ", _INVISIBLE.sub("", text))


def _clean(obj: dict) -> dict:
    """Los nombres los escribe cualquiera: que no puedan fingir líneas nuevas."""
    return {k: clean_text(v) if isinstance(v, str) else v for k, v in obj.items()}


def chunks(seq: list, size: int):
    for start in range(0, len(seq), size):
        yield seq[start:start + size]


class Api:
    """Única puerta a la API de Spotify: todo pasa por `request`."""

    def __init__(self, http: httpx.Client, tokens: TokenManager, sleep=time.sleep):
        self.http = http
        self.tokens = tokens
        self.sleep = sleep

    def request(self, method: str, path: str, *, params=None, json=None):
        """Las lecturas se reintentan. Una escritura solo se repite si Spotify
        garantiza que no la ejecutó (401 o 429 con Retry-After)."""
        is_read = method == "GET"
        token = self.tokens.access_token()
        refreshed = False
        attempts = 0
        while True:
            attempts += 1
            usage.count()
            try:
                response = self.http.request(
                    method, BASE_URL + path, params=params, json=json,
                    headers={"Authorization": f"Bearer {token}"})
            except httpx.HTTPError as exc:
                if is_read and attempts < 3:
                    self.sleep(attempts)
                    continue
                note = "" if is_read else " No sé si el cambio se aplicó: revísalo antes de repetir."
                raise AppError(f"Error de red ({type(exc).__name__}).{note}") from None

            status = response.status_code
            if status == 401 and not refreshed:
                refreshed = True
                token = self.tokens.access_token(rejected=token)
                continue
            if status == 429:
                wait = _retry_after(response)
                _, reason = _error_body(response)
                if reason == "QUOTA_EXCEEDED":
                    raise ApiError(429, usage.cut(wait), reason)
                limit = 4 if is_read else 3
                if wait is not None and wait <= MAX_WAIT and attempts < limit:
                    log.warning("429: espero %s s", wait)
                    self.sleep(wait)
                    continue
                when = f"en {wait} s" if wait is not None else "más tarde"
                raise ApiError(429, f"Spotify pide bajar el ritmo. Vuelve a intentar {when}.", reason)
            if status >= 500 and is_read and attempts < 3:
                self.sleep(attempts)
                continue
            if status >= 400:
                raise _api_error(method, path, response)
            if status == 204 or not response.content:
                return None
            try:
                return response.json(object_hook=_clean)
            except ValueError:
                return None  # algunas respuestas del reproductor no son JSON

    def get(self, path, **params):
        return self.request("GET", path, params=params or None)

    def paginate(self, path: str, limit: int, **params) -> list:
        """Junta todas las páginas. Avanza según lo recibido, no según `limit`."""
        items, offset = [], 0
        while True:
            page = self.get(path, limit=limit, offset=offset, **params)
            batch = page.get("items") or []
            items.extend(batch)
            offset += len(batch)
            if not page.get("next") or not batch:
                return items


def _retry_after(response) -> int | None:
    try:
        return max(0, int(response.headers["Retry-After"]))
    except (KeyError, ValueError):
        return None


def _error_body(response) -> tuple[str, str | None]:
    try:
        error = response.json()["error"]
        return clean_text(str(error.get("message", ""))), error.get("reason")
    except (ValueError, KeyError, TypeError, AttributeError):
        return "", None


def _api_error(method, path, response) -> ApiError:
    """Traduce un error HTTP a un mensaje que diga qué hacer."""
    message, reason = _error_body(response)
    status = response.status_code
    if reason == "NO_ACTIVE_DEVICE":
        text = ("No hay ningún dispositivo activo. Abre Spotify en el computador o el teléfono, "
                "pon a sonar algo un momento y vuelve a pedirlo (o elige uno con la acción `devices`).")
    else:
        hint = {
            403: " Spotify no lo permite para tu cuenta o app (no es tuya la playlist, "
                 "falta Premium o falta un permiso).",
            404: " No existe o Spotify ya no lo ofrece (las playlists editoriales dan 404).",
        }.get(status, "")
        text = f"Spotify respondió {status} en {method} {path}: {message or 'sin detalle'}.{hint}"
    return ApiError(status, text, reason)
