"""Cuenta las peticiones a Spotify y dónde se agotó la cuota.

Spotify no publica el límite ni cuánto queda: solo se puede aprender contando.
Solo cuenta lo que hace esta herramienta; otras apps de la cuenta gastan de la misma cuota."""
import json
import os
import time
from datetime import datetime
from pathlib import Path

from . import config

HOUR, DAY = 3600, 86400


def _file(name: str) -> Path:
    return config.backup_dir().parent / name


def _append(name: str, line: str) -> None:
    path = _file(name)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def _lines(name: str) -> list[str]:
    try:
        return _file(name).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


def count() -> None:
    """Una petición enviada. Si no se puede anotar, la petición sigue igual."""
    try:
        _append("peticiones.log", f"{time.time():.0f}")
    except OSError:
        pass


def used() -> tuple[int, int]:
    """(última hora, últimas 24 h)."""
    now = time.time()
    ages = [now - int(t) for t in _lines("peticiones.log") if t.isdigit()]
    return sum(a <= HOUR for a in ages), sum(a <= DAY for a in ages)


def cuts() -> list[dict]:
    """Cortes por cuota anotados; ignora líneas dañadas."""
    found = []
    for line in _lines("cortes.log"):
        try:
            found.append(json.loads(line))
        except ValueError:
            continue
    return found


def duration(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} s"
    hours, minutes = divmod(round(seconds / 60), 60)
    return f"{hours} h {minutes:02d} min" if hours else f"{minutes} min"


def cut(retry_after: int | None) -> str:
    """Anota que se agotó la cuota y devuelve el mensaje para el usuario."""
    hour, day = used()
    try:
        _append("cortes.log", json.dumps({"at": time.time(), "hour": hour, "day": day, "retry_after": retry_after}))
    except OSError:
        pass
    when = "Spotify no dijo cuánto esperar; prueba más tarde."
    if retry_after is not None:
        at = datetime.fromtimestamp(time.time() + retry_after)
        when = f"Spotify pide esperar {duration(retry_after)} (hasta el {at:%d/%m a las %H:%M})."
    return (f"Se agotó la cuota de tu app en Spotify. No reintento. {when}\n"
            f"Se cortó con {hour} peticiones en la última hora y {day} en 24 h.")


def warning(needed: int) -> str:
    """Aviso si lo que falta llegaría a un punto en el que ya se cortó antes."""
    previous = cuts()
    if not previous:
        return ""
    hour, day = used()
    low_hour = min(c["hour"] for c in previous)
    low_day = min(c["day"] for c in previous)
    if hour + needed < low_hour and day + needed < low_day:
        return ""
    return (f"\n⚠ Puede que la cuota no alcance: llevas {hour} peticiones en la última hora y {day} en 24 h, "
            f"esto pide unas {needed} más, y ya se cortó con {low_hour} en una hora y {low_day} en 24 h.")


def report() -> str:
    hour, day = used()
    lines = [f"Peticiones de esta herramienta: {hour} en la última hora, {day} en las últimas 24 h."]
    previous = cuts()
    if not previous:
        lines.append("Todavía no se ha anotado ningún corte por cuota, así que no hay límite estimado.")
    else:
        lines.append("Cortes por cuota:")
        for c in previous[-10:]:
            wait = "sin dato" if c.get("retry_after") is None else duration(c["retry_after"])
            lines.append(f"  - {datetime.fromtimestamp(c['at']):%d/%m %H:%M}: {c['hour']} en 1 h, "
                         f"{c['day']} en 24 h, espera pedida: {wait}")
    return "\n".join(lines)
